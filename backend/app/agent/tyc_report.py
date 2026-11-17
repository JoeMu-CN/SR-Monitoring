"""天眼查多维度风险报告（计划 Todo 6）：结构化模型与确定性构造器。

输入合同（与 Todo 5 ``fetch_dimensions`` 对齐，不依赖其具体类）::

    {"status": "success|empty|error|quota_exhausted|busy|not_configured",
     # 顶层锚定结果，不写入报告；锚定失败时附带 "message"（真实失败原因），
     # 锚定成功时无此键
     "company_name": str, "credit_code": str | None, "reg_status": str | None,
     "dimensions": {"<tool>": {"status": ..., "raw": str | None, "message": str | None}}}

只抽取风险相关字段：报告不含完整原始 Markdown，``raw_ref`` 仅为定位引用；摘要与
证据引用长度受限并对电话/证件号脱敏；未知状态或类型校验失败；未知工具名不进入
报告（数据最小化）；``supplier_code`` 非空、``generated_at`` 必须 timezone-aware；
``period_key`` 按北京时间 ISO 周生成，跨年边界与同一瞬时不同时区表达一致。
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone
from enum import StrEnum
from typing import Annotated, Literal, NamedTuple

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints

_BEIJING = timezone(timedelta(hours=8))
_MAX_SUMMARY_CHARS = 200
# 维度级摘要上限：风险总览是汇总维度，既要保留核心风险项，也要保留周边风险提示与
# 关联主体信息；通用 200 字上限会把靠后的关联主体截掉，故放宽到 600。其余维度仍
# 沿用通用上限，避免摘要整体膨胀。
_SUMMARY_LIMIT_BY_KEY: dict[str, int] = {"get_risk_overview": 600}
_MAX_EVIDENCE_ITEMS = 5
_MAX_ITEM_CHARS = 40
# 并列人员/股东变更做集合差时最多比较的条目数；超出时只记「项目+日期」。
_MAX_CHANGE_DIFF_ITEMS = 5
_SHELL_TOOL = "get_shell_company_check"
# 变更记录维度：摘要要给出具体变更事实而不是「共有 N 条」，故单列工具名做专门处理。
_CHANGE_TOOL = "get_change_records"
# 基础工商维度：`| 字段 | 值 |` 两列表需要专门抽取「参保人数」「人员规模」等关键字段。
_REGISTRATION_TOOL = "get_company_registration_info"
# 分节式变更记录标题：「#### 第 1 条 · 2026-07-14 · 负责人变更（…）」。
_CHANGE_SECTION_RE = re.compile(r"^#{2,6}\s*第\s*\d+\s*条\s*[·・]\s*(?P<rest>.+)$")
_CHANGE_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
# 人员相关变更标记：摘要与证据优先展示关键人员变化，其余变更（章程、地址等）排在其后。
_PERSON_CHANGE_MARKERS: tuple[str, ...] = (
    "负责人",
    "法定代表人",
    "高级管理人员",
    "董事",
    "监事",
    "经理",
    "人员",
)
# 基础工商摘要只取关键字段（按优先级），不罗列统一社会信用代码、经营范围等全部字段。
_REGISTRATION_FIELDS: tuple[str, ...] = (
    "参保人数",
    "人员规模",
    "法定代表人",
    "注册资本",
    "登记状态",
    "注册地址",
)

# 展示脱敏：手机号 / 座机 / 证件号（18 位或 15 位）；前后数字边界避免误伤长编号。
_SENSITIVE_PATTERNS = (
    re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)"),
    re.compile(r"(?<!\d)0\d{2,3}-\d{7,8}(?!\d)"),
    re.compile(r"(?<!\d)(?:\d{17}[\dXx]|\d{15})(?!\d)"),
)
_EMPTY_MARKERS = re.compile("空结果|未发现")
_SHELL_TAG_RE = re.compile(r"(?:hasShellTags|shellTagsCount)\s*\|\s*(\d+)")
_WHITESPACE_RE = re.compile(r"\s+")
_BULLET_SPLIT_RE = re.compile(r"\s*·\s*|：")
_NUMERIC_RE = re.compile(r"[\d\-./]+")
# 上游「标识明细」类表：表头出现这些词就整表跳过。
# 这类表按 JSON 路径逐键回放原值（如 items[0].uuid），不是业务事实。
_TECHNICAL_TABLE_MARKERS: tuple[str, ...] = ("来源路径", "原键", "原值（JSON）")
# 上游 JSON 路径：标识符 + 可选 [数字] 段，以「.」连接，且整串匹配。
# 只认整串，避免误伤「宁波人社业务协同平台1」这类真实名称。
_TECHNICAL_PATH_RE = re.compile(
    r"^_?[A-Za-z_][A-Za-z0-9_]*(?:\[\d+\])?"
    r"(?:\.[A-Za-z_][A-Za-z0-9_]*(?:\[\d+\])?)+$"
)
# 纯技术标识词：整串且小写后完全相等才过滤，不会误伤含这些片段的业务名称。
_TECHNICAL_TOKENS: frozenset[str] = frozenset(
    {"gid", "hid", "hpid", "uuid", "id", "businessid", "announce_id", "riskid"}
)
# 「共有 N 条」只作为条数补充，不再单独充当摘要。
_ABSTRACT_COUNT_RE = re.compile(r"共有\s*(\d+)\s*条")


class DimensionStatus(StrEnum):
    SUCCESS = "success"
    EMPTY = "empty"
    ERROR = "error"
    QUOTA_EXHAUSTED = "quota_exhausted"
    BUSY = "busy"
    NOT_CONFIGURED = "not_configured"


class RiskLevel(StrEnum):
    HIGH = "高风险"
    ALERT = "警示"
    MEDIUM = "中风险"
    LOW = "低风险"


@dataclass(frozen=True, slots=True)
class _DimensionSpec:
    name: str
    risk_relevant: bool


# Todo 1 final_dimension_set（严格按序）在前，其后为候选池备用工具（对齐 Todo 5 候选池）。
_DIMENSION_SPECS: dict[str, _DimensionSpec] = {
    "get_risk_overview": _DimensionSpec("风险总览", True),
    "get_judicial_case": _DimensionSpec("司法解析", True),
    "get_default_event_info": _DimensionSpec("失信/被执行", True),
    "get_hearing_notice": _DimensionSpec("开庭公告", True),
    "get_court_notice": _DimensionSpec("法院公告", True),
    "get_administrative_license": _DimensionSpec("行政许可", False),
    "get_random_check": _DimensionSpec("双随机抽查", False),
    "get_spot_check_info": _DimensionSpec("抽查检查", False),
    "get_credit_evaluation": _DimensionSpec("信用评价（税务）", False),
    _SHELL_TOOL: _DimensionSpec("空壳公司识别", False),
    # 历史变更记录是风险画像的关键事实（法定代表人/负责人、股东、注册资本、地址等），
    # 标为风险相关后才能进入重点摘要与前端「命中风险」分组。
    _CHANGE_TOOL: _DimensionSpec("历史变更记录", True),
    "get_actual_controller": _DimensionSpec("实际控制人", False),
    "get_beneficial_owners": _DimensionSpec("受益所有人", False),
    "get_external_investments": _DimensionSpec("对外投资", False),
    "get_shareholder_info": _DimensionSpec("股东信息", False),
    "get_company_registration_info": _DimensionSpec("基础工商登记", False),
    "get_equity_ratio": _DimensionSpec("股权控制结构", False),
}

_NonBlankText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class DimensionFinding(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: _NonBlankText
    name: _NonBlankText
    status: DimensionStatus
    risk_level: RiskLevel | None = None
    hit: bool
    summary: str
    evidence_refs: list[str] = Field(default_factory=list)
    raw_ref: _NonBlankText | None = None


class TycRiskReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    report_kind: Literal["supplier_profile"] = "supplier_profile"
    company_name: _NonBlankText
    supplier_code: _NonBlankText
    credit_code: str | None = None
    reg_status: str | None = None
    generated_at: AwareDatetime
    period_key: str = Field(pattern=r"^tyc:.+:\d{4}-W\d{2}$")
    dimensions: list[DimensionFinding]


def build_risk_report(
    results: Mapping[str, object],
    *,
    supplier_code: str,
    generated_at: datetime | None = None,
) -> TycRiskReport:
    """从 Todo 5 的 ``results`` 构造报告；确定性抽取，无外部副作用。"""
    raw_dimensions = results.get("dimensions")
    if not isinstance(raw_dimensions, Mapping):
        raise ValueError("results.dimensions 必须是工具名到结果的映射")
    findings: list[DimensionFinding] = []
    for key, spec in _DIMENSION_SPECS.items():
        entry = raw_dimensions.get(key)
        if entry is None:
            continue
        if not isinstance(entry, Mapping):
            raise ValueError(f"维度 {key} 的结果必须是映射")
        findings.append(_build_finding(key, spec, entry))
    moment = generated_at if generated_at is not None else datetime.now(UTC)
    code = supplier_code.strip()
    return TycRiskReport(
        company_name=_require_text(results.get("company_name"), "company_name"),
        supplier_code=code,
        credit_code=_coerce_text(results.get("credit_code"), "credit_code"),
        reg_status=_coerce_text(results.get("reg_status"), "reg_status"),
        generated_at=moment,
        period_key=_period_key(code, moment),
        dimensions=findings,
    )


# 命中维度展示顺序：风险等级高的在前，无等级的最后。
_RISK_LEVEL_ORDER: dict[RiskLevel | None, int] = {
    RiskLevel.HIGH: 0,
    RiskLevel.ALERT: 1,
    RiskLevel.MEDIUM: 2,
    RiskLevel.LOW: 3,
}
# 案号（含全角/半角圆括号与方括号）：摘要里只保留案件性质与状态，不堆案号。
_CASE_NO_RE = re.compile(r"[（(〔]\s*\d{4}\s*[）)〕][\u4e00-\u9fa5A-Za-z0-9]{0,24}号")
_SEPARATOR_RUN_RE = re.compile(r"[、；，,]{2,}")
# 风险总览是汇总维度：固定排在具体维度之后，避免其等级较高时抢占具体风险事实。
_OVERVIEW_TOOL_KEY = "get_risk_overview"
# 风险总览真正承载核心风险项的两类分组标题；其余分组（周边风险提示、以风险类型为
# 标题的关联主体分节）同样保留信息，摘要里按风险类型聚合关联主体。
_OVERVIEW_CORE_GROUP_MARKERS: tuple[str, ...] = (
    "可用专项工具获取详情",
    "需通过风险 ID 获取详情",
)
# 上游对同一事实的复述标题：标题里去掉该后缀，条目里统一改写为「关联主体」。
_OVERVIEW_SUBJECT_PHRASE = "关联主体与原始风险示例"
_OVERVIEW_SUBJECT_LABEL = "关联主体"
# 条目内的关联主体结构：「…；关联主体：宁波…」/「关联主体：宁波…」。
_OVERVIEW_SUBJECT_TOKEN = rf"(?:{_OVERVIEW_SUBJECT_PHRASE}|{_OVERVIEW_SUBJECT_LABEL})"
_OVERVIEW_SUBJECT_SPLIT_RE = re.compile(rf"[；;]\s*{_OVERVIEW_SUBJECT_TOKEN}\s*[：:]")
_OVERVIEW_SUBJECT_PREFIX_RE = re.compile(rf"^{_OVERVIEW_SUBJECT_TOKEN}\s*[：:]\s*")
# 周边风险与关联主体在摘要里的统一标题（上游「周边风险提示」及各风险类型分节）。
_OVERVIEW_RELATED_LABEL = "周边风险"
# 上游项目符号分隔（「开庭公告 · 警示 · 3 条」）：摘要里压成空格，避免分隔符堆砌。
_OVERVIEW_DOT_RE = re.compile(r"\s*·\s*")
# 风险项前缀与明细的分界：「历史欠税公告（警示）：…」→ 只取「类型（等级）」。
_OVERVIEW_ITEM_SPLIT_RE = re.compile(r"[：:]")
# 命中维度剥离过程性说明后没有事实时的如实提示：不谎称无风险，也不静默丢弃维度。
_NO_FACT_HINT = "有风险记录，具体信息未披露"
# 已取得结论（成功或确认为空）的状态；其余状态一律视为「未取得结果」。
_SETTLED_STATUSES: frozenset[DimensionStatus] = frozenset(
    {DimensionStatus.SUCCESS, DimensionStatus.EMPTY}
)
# 分句边界：摘要内的分句即过程性说明与真实事实的分界。
_CLAUSE_SPLIT_RE = re.compile(r"[；;。]+")
# 分组标题里的条数（如「明细（4 条）」）：已有条数就不再加「共 N 条」前缀。
_GROUP_COUNT_RE = re.compile(r"[（(]\s*\d+\s*条\s*[）)]")
# 过程性说明与口径提示的标记词。
_PROCESS_MARKER_RE = re.compile(
    r"已(?:返回|获取|生成|同步|完成|抓取|输出)|详见|见上|如下|以上|口径|为准|请以"
)
# 真实事实标记：数量/金额单位，或欠税、失信、处罚、制裁、诉讼、开庭等具体风险事实词。
_FACT_MARKER_RE = re.compile(
    r"\d+(?:\.\d+)?\s*(?:条|起|项|笔|万|亿|元|次|家|人|户|年|月|日|号)"
    r"|欠税|被执行|失信|处罚|制裁|禁入|冻结|违法|诉讼|开庭|法院|公告|纠纷"
)


def render_key_summary(report: TycRiskReport) -> str:
    """生成列表与正文用的中文重点摘要（确定性、可重复）。

    命中维度按风险等级排序并在名称后标注等级；风险总览作为汇总维度固定排在具体
    维度之后，使「司法解析/开庭公告」等具体事实不被总览的过程性文字抢占；历史变更
    记录是主体身份与经营要素变化的底账，再固定排到具体风险维度之前，使其在摘要里
    最先被读到。摘要去除案号堆砌、压缩重复分隔符，并剥离「已返回…」
    等过程性说明；必要口径提示保留在维度事实之后，同句里的真实事实
    原样保留。命中维度剥离后没有事实时给如实提示，不谎称无风险；无命中时单列未取得
    结果的维度数量，空/失败维度不算作已排除风险。

    ``content`` 在入库时固定，故只对新采集的信号生效；采集记录列表由
    ``signals.tyc_report_views.derive_summary`` 从历史 ``raw_data`` 实时派生，因此本
    规则同样立即作用于既有报告的列表摘要（不改写已落库的 ``content``/``raw_data``）。
    """
    hits = [finding for finding in report.dimensions if finding.hit]
    if not hits:
        return _no_hit_summary(report)
    concrete = sorted(
        (finding for finding in hits if finding.key != _OVERVIEW_TOOL_KEY),
        key=lambda item: (
            0 if item.key == _CHANGE_TOOL else 1,
            _RISK_LEVEL_ORDER.get(item.risk_level, 4),
        ),
    )
    overviews = [finding for finding in hits if finding.key == _OVERVIEW_TOOL_KEY]
    parts = [_dimension_part(finding) for finding in concrete + overviews]
    return _clip("重点命中：" + "；".join(parts), 600)


def _dimension_part(finding: DimensionFinding) -> str:
    """单个维度的摘要片段：``名称（等级）`` 加剥离过程性说明后的事实。"""
    label = (
        f"{finding.name}（{finding.risk_level.value}）"
        if finding.risk_level is not None
        else finding.name
    )
    facts = _drop_procedural(_strip_case_numbers(finding.summary))
    return f"{label}：{facts or _NO_FACT_HINT}"


def _no_hit_summary(report: TycRiskReport) -> str:
    """无命中时的如实措辞：未取得结果的维度单列，不并入「未发现风险」的覆盖面。"""
    incomplete = sum(
        1 for finding in report.dimensions if finding.status not in _SETTLED_STATUSES
    )
    tail = f"，另有 {incomplete} 个维度未取得结果" if incomplete else ""
    return f"未发现重点风险命中（共核查 {len(report.dimensions)} 个维度{tail}）"


def _drop_procedural(summary: str) -> str:
    """剥离纯过程性说明，事实在前、去重后的口径提示在后。"""
    clauses = [clause.strip(" 、；，,:：") for clause in _CLAUSE_SPLIT_RE.split(summary)]
    kept = [
        clause for clause in clauses if "口径" not in clause and _states_fact(clause)
    ]
    kept.extend(dict.fromkeys(clause for clause in clauses if "口径" in clause))
    return "；".join(kept)


def _states_fact(clause: str) -> bool:
    """分句是否陈述事实：无过程性标记，或同时带有数量/金额/风险事实标记。"""
    text = clause.strip()
    if not text:
        return False
    return not _PROCESS_MARKER_RE.search(text) or bool(_FACT_MARKER_RE.search(text))


def _has_real_fact(text: str) -> bool:
    """摘要里是否还有真实事实：只有过程性文案或口径提示时视为没有事实。"""
    return any(
        "口径" not in clause and _states_fact(clause)
        for clause in _CLAUSE_SPLIT_RE.split(text)
        if clause.strip()
    )


def _strip_case_numbers(summary: str) -> str:
    """去除摘要中的案号并压缩重复分隔符，留下案件性质、金额、状态等要点。"""
    text = _CASE_NO_RE.sub("", summary)
    text = _SEPARATOR_RUN_RE.sub("、", text)
    text = _WHITESPACE_RE.sub(" ", text)
    return text.strip(" 、；，,:：。")


def _build_finding(
    key: str, spec: _DimensionSpec, entry: Mapping[object, object]
) -> DimensionFinding:
    status = DimensionStatus(_require_text(entry.get("status"), f"{key}.status"))
    raw = _coerce_text(entry.get("raw"), f"{key}.raw")
    message = _coerce_text(entry.get("message"), f"{key}.message")
    if status is DimensionStatus.SUCCESS and raw is not None:
        facts = _parse_facts(raw, keep_bullet_detail=key == _OVERVIEW_TOOL_KEY)
        change_items = (
            _change_record_items(_parse_change_records(raw))
            if key == _CHANGE_TOOL
            else []
        )
        registration_items = (
            _registration_items(facts) if key == _REGISTRATION_TOOL else []
        )
        if (
            facts.abstract
            or facts.groups
            or change_items
            or registration_items
            or not _EMPTY_MARKERS.search(raw)
        ):
            hit = spec.risk_relevant
            limit = _SUMMARY_LIMIT_BY_KEY.get(key, _MAX_SUMMARY_CHARS)
            summary = _summarize(facts, limit) or "有记录"
            if key == _SHELL_TOOL:
                counts = [int(match) for match in _SHELL_TAG_RE.findall(raw)]
                tag_count = max(counts) if counts else None
                hit = tag_count is not None and tag_count > 0
                if tag_count is not None:
                    summary = f"空壳识别标签 {tag_count} 项"
            elif key == _OVERVIEW_TOOL_KEY:
                # 风险总览：核心风险项保留「类型 等级 数量」，周边风险与各类型关联主体
                # 聚合成「类型（主体）」；专用提取为空时回退通用摘要，保证信息不丢失。
                summary = _risk_overview_summary(facts, limit) or summary
            elif key == _CHANGE_TOOL:
                # 「共有 N 条变更记录」只说条数，不说变了什么；分节式原文优先，
                # 旧版表格回退既有解析，二者都取不到时保留原始摘要。
                summary = _join_change_items(change_items) or _change_summary(facts) or summary
            elif key == _REGISTRATION_TOOL:
                # 基础工商登记只报关键字段（参保人数/人员规模/法定代表人等），
                # 不罗列全部工商字段。
                summary = _join_registration_items(registration_items) or summary
            if change_items:
                evidence = change_items
            elif registration_items:
                evidence = registration_items
            else:
                evidence = [item for _, items in facts.groups for item in items]
            return DimensionFinding(
                key=key,
                name=spec.name,
                status=status,
                risk_level=_risk_level(raw),
                hit=hit,
                summary=summary,
                evidence_refs=evidence[:_MAX_EVIDENCE_ITEMS],
                raw_ref=f"dimensions.{key}.raw",
            )
        status = DimensionStatus.EMPTY
    elif status is DimensionStatus.SUCCESS:
        status = DimensionStatus.EMPTY
    if status is DimensionStatus.EMPTY:
        summary = f"未发现{spec.name}记录"
    elif status is DimensionStatus.ERROR:
        detail = _clip(mask_sensitive(message), 80) if message else ""
        summary = f"查询失败：{detail}" if detail else "查询失败"
    elif status is DimensionStatus.QUOTA_EXHAUSTED:
        summary = "额度耗尽，未执行查询"
    elif status is DimensionStatus.NOT_CONFIGURED:
        summary = "未启用，未执行查询"
    else:
        summary = "查询繁忙，未执行查询"
    return DimensionFinding(key=key, name=spec.name, status=status, hit=False, summary=summary)


class _Facts(NamedTuple):
    abstract: str | None
    groups: tuple[tuple[str, tuple[str, ...]], ...]
    # 「| 字段 | 值 |」两列表的键值对（原样顺序、去重）；其他维度不使用，保持既有行为。
    fields: tuple[tuple[str, str], ...] = ()


def _is_technical_path(text: str) -> bool:
    """是否为上游 JSON 路径（如 ``items[0].uuid``）或纯技术标识词；不误伤业务名称。"""
    value = text.strip()
    if value.lower() in _TECHNICAL_TOKENS:
        return True
    return bool(_TECHNICAL_PATH_RE.fullmatch(value))


def _is_technical_table(header: list[str]) -> bool:
    """表头出现「来源路径/原键/原值（JSON）」时，整张标识明细表不产出事实。"""
    return any(
        marker in cell for cell in header for marker in _TECHNICAL_TABLE_MARKERS
    )


def _parse_facts(raw: str, *, keep_bullet_detail: bool = False) -> _Facts:
    """原始 Markdown → 摘要事实。

    ``keep_bullet_detail`` 仅供风险总览使用：列表项默认只取首个分隔段（避免其他
    维度把过程说明拼进摘要），而总览的「周边风险提示」「关联主体」类列表项，主体
    名称就在分隔符之后，必须整条保留。
    """
    abstract: str | None = None
    groups: list[tuple[str, tuple[str, ...]]] = []
    fields: list[tuple[str, str]] = []
    title = ""
    items: list[str] = []
    header: list[str] = []
    in_table = False
    skip_table = False
    for line in raw[:20_000].splitlines():  # 扫描窗口有界，超长 raw 不放大报告
        stripped = line.strip()
        if stripped.startswith("|"):
            cells = [cell.strip() for cell in stripped.strip("|").split("|")]
            if not in_table:
                in_table, header = True, cells
                # 标识明细表整表跳过：JSON 路径与内部 ID 不是业务事实。
                skip_table = _is_technical_table(cells)
            elif skip_table:
                continue
            elif all(re.fullmatch(r":?-{2,}:?", cell) for cell in cells):
                continue  # 表格分隔行
            elif header and header[0] == "字段":
                # 「| 字段 | 值 |」两列表（概览字段、基础工商登记）：收集键值对供专用摘要使用。
                pair = _field_pair(cells)
                if pair is not None and pair not in fields:
                    fields.append(pair)
            else:
                # 变更记录表先按列名组合「项目：前值 → 后值（日期）」；表头未命中变更列
                # 时返回 None，回退通用列选取，不影响其他维度的表格解析。
                change = _change_record_cell(header, cells)
                if change:
                    _append_fact(items, change)
                    continue
                overview = _risk_overview_cell(header, cells)
                if overview:
                    _append_fact(items, overview)
                    continue
                value = _fact_cell(header, cells)
                if value:
                    _append_fact(items, value)
            continue
        in_table = False
        skip_table = False
        if stripped.startswith("#"):
            if items:
                groups.append((title, tuple(items)))
            title, items = stripped.lstrip("#").strip(), []
        elif stripped.startswith("> 摘要："):
            abstract = abstract or stripped[len("> 摘要：") :].strip()
        elif stripped.startswith("- ") and not stripped.startswith("- tool:"):
            bullet = stripped[2:].strip()
            if keep_bullet_detail:
                # 风险总览：整条保留（关联主体名称在「：」之后），并统一复述标题措辞。
                value = mask_sensitive(_WHITESPACE_RE.sub(" ", bullet)).replace(
                    _OVERVIEW_SUBJECT_PHRASE, _OVERVIEW_SUBJECT_LABEL
                )
                value = _clip(value, _MAX_ITEM_CHARS + 1)
            else:
                value = mask_sensitive(_BULLET_SPLIT_RE.split(bullet)[0].strip())
                value = _clip(value, _MAX_ITEM_CHARS + 1)
            if value:
                _append_unique(items, value)
    if items:
        groups.append((title, tuple(items)))
    return _Facts(abstract, tuple(groups), tuple(fields))


def _field_pair(cells: list[str]) -> tuple[str, str] | None:
    """``| 字段 | 值 |`` 行 →（字段名，值）；空值、``-`` 与分隔行不进入字段表。"""
    if len(cells) < 2:
        return None
    name = mask_sensitive(_WHITESPACE_RE.sub(" ", cells[0]).strip())
    value = mask_sensitive(_WHITESPACE_RE.sub(" ", cells[1]).strip())
    if not name or not value or name == "-" or value == "-":
        return None
    if _is_technical_path(name) or _is_technical_path(value):
        return None
    if _NUMERIC_RE.fullmatch(name) or set(name) <= {"-", ":"}:
        return None
    return _bounded_item(name), _bounded_item(value)


def _summarize(facts: _Facts, limit: int = _MAX_SUMMARY_CHARS) -> str:
    """摘要优先用真实明细组合，abstract 只补充条数；没有事实时如实提示。"""
    if facts.groups:
        parts = [
            f"{title}：{'、'.join(items)}" if title else "、".join(items)
            for title, items in facts.groups
        ]
        text = "；".join(parts)
        count = _abstract_count(facts.abstract)
        # 分组标题已带「明细（N 条）」时不再重复前缀条数。
        if count and not _GROUP_COUNT_RE.search(text):
            text = f"共{count}条：{text}"
    elif facts.abstract:
        text = facts.abstract
    else:
        return ""
    if not _has_real_fact(text):
        return _NO_FACT_HINT
    return _clip(mask_sensitive(text), limit)


def _risk_overview_summary(facts: _Facts, limit: int) -> str:
    """风险总览专用摘要：核心风险项保留「类型 等级 数量」，周边信息按风险类型聚合主体。

    上游真实分组（与 ``_parse_facts(raw, keep_bullet_detail=True)`` 一致）有三类：

    - ``### 可用专项工具获取详情`` / ``### 需通过风险 ID 获取详情``：核心风险项表；
    - ``### 周边风险提示``：``开庭公告 · 警示 · 3 条：…`` 形式的周边风险；
    - ``### <风险类型>：关联主体与原始风险示例``：条目多为关联主体名称，也可能是
      ``行政处罚 · 警示 · 1 条：行政处罚；关联主体：<主体>`` 这种组合条目。

    因此标题只用于判定核心分组与兜底风险类型，不再原样进入摘要：

    - 核心分组保留「类型 等级 数量」，同一风险类型只出现一次；
    - 其余分组把条目拆成「风险类型 + 关联主体」，聚合成 ``类型（主体1、主体2）``，
      主体去重且保持出现顺序；与类型同义的重复明细（如「：开庭公告」）丢弃，其余
      明细作为补充信息接在主体之后；
    - 只有标题没有信息的空分组（如「预警提醒」）整组跳过；
    - 专用提取为空时返回空串，由调用方回退通用摘要。
    """
    parts: list[str] = []
    seen_core_types: set[str] = set()
    related_order: list[str] = []
    related_subjects: dict[str, list[str]] = {}
    related_details: dict[str, list[str]] = {}
    related_heads: dict[str, str] = {}

    for title, group_items in facts.groups:
        heading = _WHITESPACE_RE.sub(" ", title).strip()
        heading_type, heading_label = _overview_heading(heading)
        if any(marker in heading for marker in _OVERVIEW_CORE_GROUP_MARKERS):
            values: list[str] = []
            for item in group_items:
                risk_type = _overview_risk_type(item)
                if not risk_type or risk_type in seen_core_types:
                    continue
                seen_core_types.add(risk_type)
                values.append(_overview_item_text(item))
            if values:
                parts.append(f"{heading}：{'、'.join(values)}")
            continue

        for item in group_items:
            risk_type, head_text, subjects, detail = _overview_item_parts(item)
            risk_type = risk_type or heading_type or heading_label
            if not risk_type:
                continue
            if risk_type not in related_subjects:
                related_subjects[risk_type] = []
                related_order.append(risk_type)
            for subject in subjects:
                if subject in (risk_type, heading_type, heading_label):
                    continue
                bucket = related_subjects[risk_type]
                if subject not in bucket:
                    bucket.append(subject)
            if detail and detail not in (risk_type, heading_type, heading_label):
                details = related_details.setdefault(risk_type, [])
                if detail not in details:
                    details.append(detail)
            if head_text:
                related_heads.setdefault(risk_type, head_text)

    if related_order:
        related_values: list[str] = []
        for risk_type in related_order:
            subjects = related_subjects[risk_type]
            details = related_details.get(risk_type, [])
            head_text = related_heads.get(risk_type, "")
            if subjects:
                text = f"{risk_type}（{'、'.join(subjects)}）"
                if details:
                    text += f"：{'；'.join(details)}"
                related_values.append(text)
            elif details:
                related_values.append(f"{head_text or risk_type}：{'；'.join(details)}")
            elif head_text:
                related_values.append(head_text)
        if related_values:
            parts.append(f"{_OVERVIEW_RELATED_LABEL}：{'、'.join(related_values)}")
    if not parts:
        return ""
    return _clip(mask_sensitive("；".join(parts)), limit)


def _overview_heading(title: str) -> tuple[str, str]:
    """分组标题 →（风险类型，展示标签）：去掉「关联主体与原始风险示例」后缀与「提示」。

    ``开庭公告：关联主体与原始风险示例`` → ``("开庭公告", "开庭公告")``；
    ``周边风险提示`` → ``("周边风险", "周边风险")``。标题不是事实，故不原样输出。
    """
    label = title
    for marker in (_OVERVIEW_SUBJECT_PHRASE, _OVERVIEW_SUBJECT_LABEL):
        if marker in label:
            label = label.split(marker, 1)[0]
    label = label.strip(" 　：:·-—")
    if label.endswith("提示") and len(label) > len("提示"):
        label = label[: -len("提示")].strip()
    risk_type = label
    for separator in ("：", ":", "·", "（"):
        risk_type = risk_type.split(separator, 1)[0]
    return risk_type.strip(), label


def _overview_item_parts(item: str) -> tuple[str, str, list[str], str]:
    """风险总览条目 →（风险类型，类型头文本，关联主体列表，补充明细）。

    - 纯主体名条目（如「宁波市翼腾精密制造有限公司」）只给出主体，类型由分组标题补；
    - ``行政处罚 · 警示 · 1 条：行政处罚；关联主体：<主体>``：类型取「行政处罚」，
      关联主体取其后的名称，与类型同义的明细由调用方丢弃，避免重复片段；
    - 无「：」也无「·」的条目即主体名条目：公司/个人名称不会包含这两个分隔符。
    """
    text = _WHITESPACE_RE.sub(" ", mask_sensitive(item)).strip()
    segments = _OVERVIEW_SUBJECT_SPLIT_RE.split(text)
    body = _OVERVIEW_SUBJECT_PREFIX_RE.sub("", segments[0]).strip()
    subjects = [segment.strip(" 、；;，,") for segment in segments[1:]]
    subjects = [subject for subject in subjects if subject]
    if not body:
        return "", "", subjects, ""
    pieces = _OVERVIEW_ITEM_SPLIT_RE.split(body, maxsplit=1)
    head = pieces[0].strip()
    detail = pieces[1].strip() if len(pieces) > 1 else ""
    if len(pieces) == 1 and "·" not in head:
        return "", "", [body, *subjects], ""
    risk_type = head.split("·")[0].split("（")[0].strip()
    head_text = _OVERVIEW_DOT_RE.sub(" ", head).strip()
    return risk_type, head_text, subjects, detail


def _overview_risk_type(item: str) -> str:
    """风险项 → 去重用的风险类型：``开庭公告 警示 1`` / ``历史欠税公告（警示）：…``。"""
    head = _OVERVIEW_ITEM_SPLIT_RE.split(item, maxsplit=1)[0].strip()
    return head.split(" ")[0].split("（")[0].strip()


def _overview_item_text(item: str) -> str:
    """核心风险项文本：带明细的项只保留「类型（等级）」，明细由证据引用承载。"""
    head = _OVERVIEW_ITEM_SPLIT_RE.split(item, maxsplit=1)[0].strip()
    return head or item.strip()


def _abstract_count(abstract: str | None) -> int | None:
    """从「该查询实体共有 N 条…」提取条数；没有该措辞时返回 None。"""
    if not abstract:
        return None
    match = _ABSTRACT_COUNT_RE.search(abstract)
    return int(match.group(1)) if match else None


def _change_summary(facts: _Facts) -> str:
    """变更记录摘要：用具体变更事实，不使用「共有 N 条变更记录」这类条数摘要。

    条数只说明查到了多少记录，不说明主体发生了什么变化；AI 与运营需要的是
    「项目：变更前 → 变更后（变更日期）」这样的可直接引用的事实。
    """
    items = [item for _, group in facts.groups for item in group]
    if not items:
        return ""
    return _clip(mask_sensitive("；".join(items)), _MAX_SUMMARY_CHARS)


def _join_change_items(items: list[str]) -> str:
    if not items:
        return ""
    return _clip(mask_sensitive("；".join(items)), _MAX_SUMMARY_CHARS)


@dataclass(frozen=True, slots=True)
class _ChangeRecord:
    """分节式变更记录的一条：变更日期、事项与变更前/后原文。"""

    date: str
    project: str
    before: str | None
    after: str | None


def _parse_change_records(raw: str) -> list[_ChangeRecord]:
    """解析真实分节式变更记录，返回按原文顺序（最新在前）的结构化记录。

    上游真实形态：每条记录一个「#### 第 N 条 · 日期 · 项目」标题，节内以
    ``##### 变更前原文`` / ``##### 变更后原文`` 下的 ```text 代码块给出前/后值；
    人员类记录还可能有 ``##### 变更前人员`` / ``##### 变更后人员`` 下的
    「未解析片段」代码块。原文缺失时回退到人员片段，避免关键人员变更整条丢失。
    """
    records: list[_ChangeRecord] = []
    values: dict[str, str] = {}
    date = ""
    project = ""
    field: str | None = None
    fence: list[str] | None = None

    def flush() -> None:
        if not project:
            return
        records.append(
            _ChangeRecord(
                date=date,
                project=project,
                before=values.get("before_raw") or values.get("before_person"),
                after=values.get("after_raw") or values.get("after_person"),
            )
        )
        values.clear()

    for line in raw.splitlines():
        stripped = line.strip()
        heading = _CHANGE_SECTION_RE.match(stripped)
        if heading:
            flush()
            date, project = _split_change_heading(heading.group("rest"))
            field = None
            fence = None
            continue
        if not project:
            continue
        if stripped.startswith("#"):
            field = _change_field_of(stripped)
            continue
        if stripped.startswith("```"):
            if fence is None:
                fence = []
            else:
                # 多行人员原文用空格压缩成单行，避免换行进入摘要与证据。
                value = _WHITESPACE_RE.sub(" ", " ".join(fence)).strip()
                if field is not None and value and field not in values:
                    values[field] = value
                fence = None
                field = None
            continue
        if fence is not None:
            fence.append(stripped)
    flush()
    return records


def _change_field_of(heading: str) -> str | None:
    """小标题 → 代码块归属：原文优先，人员片段作为回退。"""
    if "变更前原文" in heading:
        return "before_raw"
    if "变更后原文" in heading:
        return "after_raw"
    if "变更前人员" in heading:
        return "before_person"
    if "变更后人员" in heading:
        return "after_person"
    return None


def _change_record_items(records: list[_ChangeRecord]) -> list[str]:
    """结构化记录 → 事实条目；关键人员变更排在前面，其余按原文顺序跟随。"""
    ordered = sorted(
        records, key=lambda record: 0 if _is_person_change(record.project) else 1
    )
    items: list[str] = []
    for record in ordered:
        _append_fact(items, _change_record_text(record))
    return items


def _is_person_change(project: str) -> bool:
    return any(marker in project for marker in _PERSON_CHANGE_MARKERS)


def _change_record_text(record: _ChangeRecord) -> str:
    """单条记录 → ``日期 项目：前值 → 后值``；项目说明括号不进入摘要标签。"""
    project = _change_project_label(record.project)
    pair = _change_pair_text(record.before, record.after)
    text = f"{project}：{pair}" if pair else project
    return f"{record.date} {text}" if record.date else text


def _change_project_label(project: str) -> str:
    """去掉事项末尾的括号说明（如「负责人变更（法定代表人…）」），保留事项本身。"""
    label = re.sub(r"（[^（）]*）\s*$", "", project).strip()
    return label or project.strip()


def _registration_items(facts: _Facts) -> list[str]:
    """基础工商关键字段 → 事实条目（按优先级，不罗列全部工商字段）。"""
    lookup = dict(facts.fields)
    items: list[str] = []
    for name in _REGISTRATION_FIELDS:
        value = lookup.get(name)
        if value:
            items.append(mask_sensitive(f"{name} {value}"))
    return items


def _join_registration_items(items: list[str]) -> str:
    if not items:
        return ""
    return _clip("；".join(items), _MAX_SUMMARY_CHARS)


def _split_change_heading(rest: str) -> tuple[str, str]:
    """标题载荷 → （日期，项目）；缺失日期时保持未知，不拿记录创建日期补齐。"""
    parts = [part.strip() for part in re.split(r"[·・]", rest, maxsplit=1)]
    if len(parts) == 2 and _CHANGE_DATE_RE.fullmatch(parts[0]):
        return parts[0], parts[1]
    return "", rest.strip()


def _change_pair_text(before: str | None, after: str | None) -> str:
    """变更前/后原文 → 可读对照；只做确定性的等值比较，不推断先后含义。"""
    if not before or not after or before == after:
        return ""
    if _single_change_value(before) and _single_change_value(after):
        return f"{before} → {after}"
    before_items = before.split()
    after_items = after.split()
    if len(before_items) > _MAX_CHANGE_DIFF_ITEMS or len(after_items) > _MAX_CHANGE_DIFF_ITEMS:
        return ""
    added = [item for item in after_items if item not in before_items]
    removed = [item for item in before_items if item not in after_items]
    parts = []
    if added:
        parts.append("新增 " + "、".join(added))
    if removed:
        parts.append("退出 " + "、".join(removed))
    return "；".join(parts)


def _single_change_value(text: str) -> bool:
    """单值变更：单个姓名/机构名，不含并列值，长度可控。"""
    return len(text) <= 16 and not any(char.isspace() for char in text)


def _risk_level(raw: str) -> RiskLevel | None:
    return next((level for level in RiskLevel if level.value in raw), None)


# 表格证据优先取这些列（按优先级），使摘要与证据突出案由/身份/金额/状态而非案号。
_PREFERRED_COLUMNS = ("案由", "案件身份", "金额", "标的", "状态")

# 普通事实表的主值列（按优先级）：案由/公告内容/标题比「序号」「案号」更能说明事实。
# 英文列名按小写包含匹配（licenceName/checkPlanName 等上游原键）。
_FACT_MAIN_COLUMNS = (
    "内容",
    "案由",
    "标题",
    "部门",
    "机关",
    "许可名称",
    "项目名称",
    "名称",
    "实际控制人",
    "姓名",
    "name",
    "title",
)
# 「内容」类列常是整段公告正文：超过该长度时不作主值，改用案由/标题。
_FACT_CONTENT_MAX_CHARS = 24
# 主值之外按此顺序追加 2 个左右的关键列，缺失列自动省略。
_FACT_COURT_COLUMNS = ("法院",)
_FACT_DATE_COLUMNS = ("日期", "时间", "年份", "date")
_FACT_AMOUNT_COLUMNS = ("金额", "标的")
_FACT_ROLE_COLUMNS = ("案件身份", "身份", "状态", "结果", "result")
_FACT_RATIO_COLUMNS = ("比例",)

# 变更记录表按**列名包含关系**识别，不依赖固定列序：真实返回既可能是
# 「序号|变更日期|变更项目|变更前|变更后」，也可能是「#|变更事项|变更日期」。
_CHANGE_ITEM_COLUMNS = ("变更项目", "变更事项", "变更内容", "变更类型")
_CHANGE_BEFORE_COLUMNS = ("变更前",)
_CHANGE_AFTER_COLUMNS = ("变更后",)
_CHANGE_DATE_COLUMNS = ("变更日期", "变更时间", "日期")


def _match_column(header: list[str], wanted: tuple[str, ...]) -> int | None:
    """按列名包含关系取首个命中列的位置；``wanted`` 按优先级排列，忽略大小写。"""
    lowered = [column.lower() for column in header]
    for name in wanted:
        needle = name.lower()
        position = next(
            (index for index, column in enumerate(lowered) if needle in column), None
        )
        if position is not None:
            return position
    return None


def _risk_overview_cell(header: list[str], cells: list[str]) -> str | None:
    """风险总览两类表 → 真实风险事实。

    - 「风险类型 / 风险等级 / 风险数量」→ ``开庭公告 警示 1``；
    - 「类型名称 / 等级 / title」→ ``历史欠税公告（警示）：该公司曾因拖欠税款…``。
    其他表格返回 None，交由通用事实组合处理。
    """
    type_index = _match_column(header, ("风险类型",))
    count_index = _match_column(header, ("风险数量",))
    if type_index is not None and count_index is not None:
        risk_type = _cell_text(cells, type_index)
        if not risk_type:
            return None
        level = _cell_text(cells, _match_column(header, ("风险等级",)))
        count = _cell_text(cells, count_index)
        parts = [part for part in (risk_type, level, count) if part]
        return " ".join(parts)
    name_index = _match_column(header, ("类型名称",))
    title_index = _match_column(header, ("title", "标题"))
    if name_index is not None:
        name = _cell_text(cells, name_index)
        if not name:
            return None
        level = _cell_text(cells, _match_column(header, ("等级",)))
        title = _cell_text(cells, title_index)
        head = f"{name}（{level}）" if level else name
        return f"{head}：{title}" if title else head
    return None


def _fact_cell(header: list[str], cells: list[str]) -> str | None:
    """普通事实表行 → ``主值（法院，日期，金额…）``，缺失列自动省略。

    只按列名包含关系取 2–3 个关键列，不臆造原文没有的内容。没有命中任何关键
    列时回退 ``_label_cell``，保留联系方式等旧表格的抽取行为。
    """
    main_index: int | None = None
    main: str | None = None
    for name in _FACT_MAIN_COLUMNS:
        index = _match_column(header, (name,))
        if index is not None and name == "内容" and index < len(cells):
            # 公告正文整段太长时不作主值，避免摘要变成一段文书。
            if len(cells[index].strip()) > _FACT_CONTENT_MAX_CHARS:
                continue
        value = _cell_text(cells, index)
        # 案由为空时继续尝试案件标题/名称等后续主值列，避免整行只剩日期。
        if value and not _is_technical_path(value):
            main_index, main = index, value
            break
    extras: list[str] = []
    extra_indexes: list[int | None] = [
        _match_column(header, _FACT_COURT_COLUMNS),
        _match_column(header, _FACT_DATE_COLUMNS),
        _match_column(header, _FACT_AMOUNT_COLUMNS),
        _match_column(header, _FACT_ROLE_COLUMNS),
    ]
    for index in extra_indexes:
        if index is None or index == main_index:
            continue
        value = _cell_text(cells, index)
        if value and value != main and value not in extras:
            extras.append(value)
    ratio_index = _match_column(header, _FACT_RATIO_COLUMNS)
    if ratio_index is not None and ratio_index != main_index:
        ratio = _cell_text(cells, ratio_index)
        if ratio:
            ratio_text = _ratio_text(ratio)
            if ratio_text not in extras:
                extras.append(ratio_text)
    if not main and not extras:
        return _label_cell(header, cells)
    if not main:
        # 只有日期/身份等碎片、没有主值时，不把碎片当事实（如无案由的诉讼行）。
        return None
    if main and extras:
        # 只保留前两个附加列，避免单行证据过长。
        return _clip(f"{main}（{'，'.join(extras[:2])}）", 80)
    return _clip(main or "，".join(extras[:3]), 80)


def _ratio_text(value: str) -> str:
    """比例数值 → 百分比展示：上游 ``0.559136`` 表示为 55.91%，不改写原意。"""
    if "%" in value:
        return value
    try:
        number = float(value)
    except ValueError:
        return value
    if 0 <= number <= 1:
        return f"{number * 100:.2f}%".rstrip("0").rstrip(".")
    return f"{number:g}%"


def _change_record_cell(header: list[str], cells: list[str]) -> str | None:
    """变更记录行 → ``项目：变更前 → 变更后（变更日期）``。

    表头未命中变更项目列时返回 None，调用方回退通用列选取，因此只影响变更记录类
    表格；缺少前值/后值/日期列时自动省略对应片段，不臆造内容。``项目`` 里的括号
    说明文字（如「负责人变更（法定代表人、负责人等变更）」）原样保留。
    """
    item_index = _match_column(header, _CHANGE_ITEM_COLUMNS)
    if item_index is None:
        return None
    item = _cell_text(cells, item_index)
    before = _cell_text(cells, _match_column(header, _CHANGE_BEFORE_COLUMNS))
    after = _cell_text(cells, _match_column(header, _CHANGE_AFTER_COLUMNS))
    date = _cell_text(cells, _match_column(header, _CHANGE_DATE_COLUMNS))
    changed = f"{before} → {after}" if before and after else (before or after)
    text = f"{item}：{changed}" if item and changed else (changed or item or "")
    if not text:
        return None
    return f"{text}（{date}）" if date else text


def _cell_text(cells: list[str], index: int | None) -> str | None:
    """取单元格文本：保留日期与数值形态（``2026-07-14`` 不是纯数字序号），只剔除空值与 ``-``。"""
    if index is None or index >= len(cells):
        return None
    value = mask_sensitive(_WHITESPACE_RE.sub(" ", cells[index]).strip())
    if not value or value == "-" or _is_technical_path(value):
        return None
    return _bounded_item(value)


def _label_cell(header: list[str], cells: list[str]) -> str | None:
    for wanted in _PREFERRED_COLUMNS:
        index = next(
            (position for position, name in enumerate(header) if wanted in name),
            None,
        )
        if index is None:
            continue
        # 命中优先级列：该列取值即证据；空值/-/纯数字表示本行没有可用要点。
        return _clean_cell(cells[index]) if index < len(cells) else None
    index = 1 if header and header[0] == "#" else 0
    return _clean_cell(cells[index]) if index < len(cells) else None


def _clean_cell(text: str) -> str | None:
    value = _bounded_item(mask_sensitive(_WHITESPACE_RE.sub(" ", text).strip()))
    if not value or value == "-" or _NUMERIC_RE.fullmatch(value):
        return None
    if _is_technical_path(value):
        return None
    return value


def _append_unique(items: list[str], value: str) -> None:
    if _is_technical_path(value):
        return
    clean = _bounded_item(mask_sensitive(value))
    if clean and clean not in items and len(items) < _MAX_EVIDENCE_ITEMS:
        items.append(clean)


def _append_fact(items: list[str], value: str) -> None:
    """追加已组合的事实：沿用去重与条目数上限，但不再按单元格上限二次截断。

    各片段已由 ``_cell_text`` 按 ``_MAX_ITEM_CHARS`` 有界；组合串若再按 40 字截断，
    会把「法院」与日期整段切掉，恰好丢掉最有价值的部分。技术路径在这里统一拦截，
    确保所有证据入湖路径都不会漏出上游 JSON 键。
    """
    if _is_technical_path(value):
        return
    clean = mask_sensitive(value)
    if clean and clean not in items and len(items) < _MAX_EVIDENCE_ITEMS:
        items.append(clean)


def _bounded_item(text: str) -> str:
    """证据条目统一上限：超长截断，避免原始长文本放大报告体积。"""
    return text if len(text) <= _MAX_ITEM_CHARS else text[: _MAX_ITEM_CHARS] + "…"


def mask_sensitive(text: str) -> str:
    """电话/证件号脱敏；报告构造与分析上下文共用同一实现，避免两套屏蔽口径。"""
    for pattern in _SENSITIVE_PATTERNS:
        text = pattern.sub("[已脱敏]", text)
    return text


def _clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _coerce_text(value: object, field: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"{field} 必须是字符串或 None")
    text = value.strip()
    return text or None


def _require_text(value: object, field: str) -> str:
    text = _coerce_text(value, field)
    if text is None:
        raise ValueError(f"{field} 不能为空")
    return text


def _period_key(supplier_code: str, generated_at: datetime) -> str:
    iso = generated_at.astimezone(_BEIJING).isocalendar()
    return f"tyc:{supplier_code}:{iso.year}-W{iso.week:02d}"
