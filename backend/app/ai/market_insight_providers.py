"""行情监控 LLM 解读的 Provider（Fake + OpenAI 兼容）。

为什么复用 ``OpenAICompatibleIntelligenceProvider`` 而不另写一套 HTTP 逻辑：
该类的 ``_call`` 已经固化了本通道需要的全部行为——``temperature=0``、
``json_object`` 结构化输出、可重试错误（网络/429/5xx）指数退避、
「确定性校验失败不重试」、``strip_code_fence`` 解析、统一的
``AIProviderError`` / ``AIConfigurationError`` 分类。复制一份只会让两套重试
策略在后续改动中漂移，因此这里只继承并新增一个方法。

Fake Provider 必须能在离线模式与测试里稳定通过服务端的百分数护栏，因此报告
只引用输入快照里的 ``cum_pct`` / ``max_day_pct``（保留两位小数），不出现任何
自算或估算的数值；建议是固定模板，保证本地演示可复现。
"""

from typing import Protocol

from app.ai.intelligence_providers import OpenAICompatibleIntelligenceProvider
from app.ai.providers import AIConfigurationError
from app.config import AISettings
from app.market.insight_prompt import market_insight_system_prompt
from app.market.insight_schemas import (
    MarketInsightInput,
    MarketInsightInputItem,
    MarketInsightOutput,
    MarketInsightOutputItem,
)

#: Fake Provider 的固定标识；GET /insights 在离线模式下回显这两个值。
FAKE_PROVIDER_NAME = "fake"
FAKE_MODEL = "fake-deterministic-v1"

#: 数据充分时的固定建议模板（顺序固定、无随机，便于测试与演示）。
_FAKE_SUGGESTIONS: tuple[str, ...] = (
    "核对相关采购合同的成本敞口与调价条款。",
    "评估对主要物料锁价或分批采购的可行性。",
    "继续观察后续读数，暂不调整供应计划。",
)

#: 数据不足时的保守建议：只提醒继续观察，不给任何趋势判断。
_FAKE_ACCUMULATING_SUGGESTION = "持续观察后续读数，待数据积累后再评估采购影响。"


class MarketInsightProvider(Protocol):
    """行情解读 Provider 契约；``provider_name`` / ``model`` 会在落库与响应中回显。"""

    provider_name: str
    model: str

    async def generate_market_insights(
        self, value: MarketInsightInput
    ) -> MarketInsightOutput: ...


class FakeMarketInsightProvider:
    """离线确定性 Provider：只引用输入数值拼报告，不访问网络。"""

    provider_name = FAKE_PROVIDER_NAME
    model = FAKE_MODEL

    async def generate_market_insights(
        self, value: MarketInsightInput
    ) -> MarketInsightOutput:
        return MarketInsightOutput(
            items=[_fake_item(item) for item in value.items]
        )


def _fake_item(item: MarketInsightInputItem) -> MarketInsightOutputItem:
    window = item.window
    insufficient = window.observations < 2 or window.cum_pct is None
    return MarketInsightOutputItem(
        code=item.code,
        report_zh=_fake_report(item, insufficient=insufficient),
        suggestions=(
            [_FAKE_ACCUMULATING_SUGGESTION]
            if insufficient
            else list(_FAKE_SUGGESTIONS)
        ),
    )


def _fake_report(item: MarketInsightInputItem, *, insufficient: bool) -> str:
    """用输入快照拼两句话；百分数只来自 ``cum_pct`` / ``max_day_pct``。"""
    if insufficient:
        return f"{item.label}：数据积累中，暂无法判断趋势。"
    window = item.window
    latest = item.latest.value
    sentences = [
        f"{item.label}最近读数 {_value_text(latest)}{item.unit}，"
        f"近 {window.cum_window} 个观察点由 {_value_text(window.start_value)} "
        f"变为 {_value_text(latest)}，累计变动 {_pct_text(window.cum_pct)}。"
    ]
    extremes = (
        f"区间内最低 {_value_text(window.min_value)}、"
        f"最高 {_value_text(window.max_value)}"
    )
    if window.max_day_pct is not None:
        # 只给幅度：max_day_pct 本身无方向，加号会把下跌读成上涨。
        extremes += f"，单日最大波动 {window.max_day_pct:.2f}%"
    sentences.append(extremes + "。")
    return "".join(sentences)


def _value_text(value: float | None) -> str:
    return "不可计算" if value is None else f"{value:g}"


def _pct_text(value: float | None) -> str:
    """百分数文本；``None`` 不参与拼句（调用方只在有值时使用）。"""
    return "不可计算" if value is None else f"{value:+.2f}%"


class OpenAICompatibleMarketInsightProvider(OpenAICompatibleIntelligenceProvider):
    """OpenAI Chat Completions 兼容 Provider；重试与错误分级继承父类。"""

    async def generate_market_insights(
        self, value: MarketInsightInput
    ) -> MarketInsightOutput:
        return await self._call(
            kind="行情解读",
            system_prompt=market_insight_system_prompt(),
            value=value,
            output_model=MarketInsightOutput,
        )


def build_market_insight_provider(settings: AISettings) -> MarketInsightProvider:
    """按 ``AI_PROVIDER`` 构建行情解读 Provider。"""
    if settings.provider == "fake":
        return FakeMarketInsightProvider()
    if settings.provider == "openai-compatible":
        return OpenAICompatibleMarketInsightProvider(settings)
    raise AIConfigurationError(f"不支持的 AI_PROVIDER：{settings.provider}")


def market_insight_provider_meta(settings: AISettings) -> tuple[str, str]:
    """只读的 provider/model 元信息，供 GET 回显。

    与 :func:`build_market_insight_provider` 分开的原因：GET 只读，绝不能因为
    模型配置不完整而 500；未知 provider 如实回显配置值，真正调用时再由
    ``build_market_insight_provider`` 抛 ``AIConfigurationError``。
    """
    if settings.provider == "fake":
        return FAKE_PROVIDER_NAME, FAKE_MODEL
    return settings.provider or "unknown", settings.model
