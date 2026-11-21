"""行情监控 LLM 解读的输入/输出契约与 API 响应模型。

与 ``app.ai.intelligence_schemas`` 保持同一套范式（内嵌 JSON Schema、结构化输出、
确定性软降级），但**刻意不复用**情报契约：情报讲事件与政策，行情讲读数形态与
采购传导，两者混用会让提示词口径互相污染。

三条取舍：

1. **输入快照只含后端算好的数值**：不把 thresholds / tripped / normal 等判定
   语义交给模型，避免「只做记录」的行情口径从后门被解读成风险结论。
2. **``suggestions`` 的字段上不设 ``max_length``**：Pydantic 的列表长度约束在
   after-validator 之前执行，带约束会先报 ``too_long`` 而不是走「去空去重截断」
   的确定性降级。这里只在校验器里做 1–3 条收敛。
3. **``report_zh`` 超长直接截断**：与建议条数同理，字数瑕疵不应让一份可用报告
   作废；空串则视为无效输出。
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

#: 提示词与落库口径版本；调整提示词或快照字段时递增，便于回溯。
#: v2：快照里的百分数统一保留两位小数（避免模型把浮点原样写进报告），
#:     并把版本纳入指纹——版本递增即让历史缓存全部失效、下次打开重新生成。
#: v3：读数按量级收敛小数位（汇率三位、其余两位），去掉浮点尾巴。
MARKET_INSIGHT_PROMPT_VERSION = "market-insight-v3"

#: 报告正文字数上限（产品约定 1–400 字）。
REPORT_MAX_CHARS = 400

#: 建议条数上下限（产品约定 1–3 条）。
MIN_SUGGESTIONS = 1
MAX_SUGGESTIONS = 3

#: 指标类别：由信源代码确定性映射，模型只读取不推断。
MarketInsightCategory = Literal["大宗商品", "汇率", "半导体", "其他"]

#: 落库状态；``pending`` 只出现在响应里（尚无解读行），不落库。
InsightStatus = Literal["ready", "failed"]
InsightItemStatus = Literal["ready", "failed", "pending"]


class InsightLatest(BaseModel):
    """最近一个观察点；无读数时三项全空（不用 0 冒充现值）。"""

    model_config = ConfigDict(extra="forbid")

    value: float | None = None
    observed_at: datetime | None = None
    change_pct: float | None = None


class InsightWindow(BaseModel):
    """窗口统计与极值区间。

    ``start_*`` 对应累计变动的基准观察点，``end_at`` 为最新观察点；
    ``min_*`` / ``max_*`` 是最近 ``cum_window`` 个观察点内的极值（不足则整条
    序列）。不可计算的字段一律为 ``null``，绝不补造数值。
    """

    model_config = ConfigDict(extra="forbid")

    observations: int
    start_at: datetime | None = None
    end_at: datetime | None = None
    start_value: float | None = None
    cum_pct: float | None = None
    cum_window: int = 0
    max_day_pct: float | None = None
    min_value: float | None = None
    max_value: float | None = None
    min_at: datetime | None = None
    max_at: datetime | None = None


class InsightContext(BaseModel):
    """指标自带的采购上下文（受影响行业 / 结算币种），取自注册表。"""

    model_config = ConfigDict(extra="forbid")

    industries: list[str] = Field(default_factory=list)
    currencies: list[str] = Field(default_factory=list)


class MarketInsightInputItem(BaseModel):
    """交给模型的一条指标快照；所有数值均由后端算好。"""

    model_config = ConfigDict(extra="forbid")

    code: str
    label: str
    category: MarketInsightCategory
    unit: str
    direction: str
    latest: InsightLatest
    window: InsightWindow
    context: InsightContext


class MarketInsightInput(BaseModel):
    """一次调用覆盖全部 stale 指标。"""

    model_config = ConfigDict(extra="forbid")

    items: list[MarketInsightInputItem]


class MarketInsightOutputItem(BaseModel):
    """模型的单条输出：中文解读 + 1–3 条采购动作建议。"""

    model_config = ConfigDict(extra="forbid")

    code: str
    report_zh: str
    suggestions: list[str]

    @field_validator("report_zh")
    @classmethod
    def _normalize_report(cls, value: str) -> str:
        """去空白并截断；空报告没有展示价值，直接判定该条无效。"""
        text = value.strip()
        if not text:
            raise ValueError("行情解读正文不能为空")
        return text[:REPORT_MAX_CHARS]

    @field_validator("suggestions")
    @classmethod
    def _normalize_suggestions(cls, value: list[str]) -> list[str]:
        """去空、去重并截断到上限；清洗后为空视为该条输出无效。

        ``suggestions`` 字段本身不设长度约束：超 3 条属于可确定性修正的瑕疵，
        先截断再落库比让整条报告作废更符合产品预期。
        """
        cleaned: list[str] = []
        for item in value:
            text = item.strip()
            if text and text not in cleaned:
                cleaned.append(text)
        if not cleaned:
            raise ValueError("采购动作建议不能为空")
        return cleaned[:MAX_SUGGESTIONS]


class MarketInsightOutput(BaseModel):
    """模型输出的完整结构；``items`` 按输入 code 对齐（多余 code 由服务端丢弃）。"""

    model_config = ConfigDict(extra="forbid")

    items: list[MarketInsightOutputItem]


class MarketInsightItemRead(BaseModel):
    """响应里的单指标解读条目；``pending`` 表示尚无解读行。"""

    model_config = ConfigDict(extra="forbid")

    code: str
    label: str
    status: InsightItemStatus
    report_zh: str | None = None
    suggestions: list[str] = Field(default_factory=list)
    generated_at: datetime | None = None
    error: str | None = None


class MarketInsightListResponse(BaseModel):
    """``GET /insights`` 与 ``POST /insights/generate`` 共用的响应结构。"""

    model_config = ConfigDict(extra="forbid")

    enabled: bool
    provider: str
    model: str
    prompt_version: str
    generated_at: datetime | None = None
    #: 无解读行或指纹与当前快照不一致的指标（按注册表顺序）。
    stale_codes: list[str]
    items: list[MarketInsightItemRead]
