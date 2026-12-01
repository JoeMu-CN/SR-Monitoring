"""六维影响规则目录：规则表、事实抽取与统一评估入口。

每个维度只有一份规则表：``impact_for`` 用 ``when`` 判定，工作台用同一份
``when`` 渲染「条件」列。公开的 ``weather_impact`` / ``policy_impact`` /
``tyc_impact`` / ``subtype_impact`` / ``market_impact`` 只是这份规则表的
薄包装，保留给既有调用方与测试。
"""

from __future__ import annotations

from typing import cast

from app.risks.engine.config import ImpactMechanism
from app.risks.engine.impact.rules import (
    All,
    ContainsAny,
    Empty,
    Eq,
    Hit,
    HitAny,
    ImpactProfile,
    ImpactRule,
    In,
    Truthy,
    first_match,
)
from app.risks.engine.impact.rules import (
    display_rows as render_display_rows,
)
from app.risks.engine.impact.types import ImpactEvidence

# 只有风险相关维度参与 impact；行政许可、抽查、信用评价等不是风险信号。
RISK_DIMENSIONS = frozenset(
    {
        "get_risk_overview",
        "get_judicial_case",
        "get_default_event_info",
        "get_hearing_notice",
        "get_court_notice",
        "get_change_records",
    }
)

ALERT_COLORS: tuple[tuple[str, str, int], ...] = (
    ("红色", "critical", 90),
    ("橙色", "high", 70),
    ("黄色", "medium", 50),
    ("蓝色", "low", 25),
)

SEVERE_KEYWORDS = (
    "特大暴雨",
    "大暴雨",
    "暴雪",
    "台风",
    "地震",
    "山洪",
    "泥石流",
    "滑坡",
)

GOVERNANCE_KEYWORDS = (
    "法定代表人",
    "负责人",
    "董事长",
    "实际控制人",
    "股东",
    "注册地址",
    "注册资本",
)

DISTRESS_KEYWORDS = ("停业", "吊销", "破产", "清算", "注销")

MARKET_EVENT_TYPES = ("market", "exchange_rate")
MARKET_EVENT_LABELS = ("市场行情", "汇率波动")


def _rule(
    rule_id: str,
    priority: int,
    when: object,
    mechanism: str,
    band: str,
    score: int,
    source: str,
    *,
    factors: tuple[str, ...] = (),
    needs_review: bool = False,
    review_reason: str | None = None,
) -> ImpactRule:
    return ImpactRule(
        id=rule_id,
        priority=priority,
        when=when,
        mechanism=mechanism,
        band=band,
        score=score,
        source=source,
        factors=factors,
        needs_review=needs_review,
        review_reason=review_reason,
    )


def _with_priority(rule: ImpactRule, priority: int) -> ImpactRule:
    return ImpactRule(
        id=rule.id,
        priority=priority,
        when=rule.when,
        mechanism=rule.mechanism,
        band=rule.band,
        score=rule.score,
        source=rule.source,
        factors=rule.factors,
        needs_review=rule.needs_review,
        review_reason=rule.review_reason,
    )


# —— 自然环境 ——

NATURAL_PROFILE = ImpactProfile(
    key="natural",
    label="自然环境",
    labels={"alert_color": "预警颜色", "text": "正文"},
    rules=tuple(
        _rule(
            f"weather.color.{color}",
            priority,
            Eq("alert_color", color, display=color),
            "灾害性天气",
            band,
            score,
            "weather:{alert_color}",
            factors=("{alert_color}预警",),
        )
        for priority, (color, band, score) in enumerate(ALERT_COLORS, start=10)
    )
    + (
        _rule(
            "weather.severe",
            50,
            ContainsAny("text", SEVERE_KEYWORDS),
            "灾害性天气",
            "high",
            70,
            "weather:severe",
            factors=("{text}",),
        ),
    ),
    fallback=_rule(
        "weather.default",
        100,
        Truthy("text"),
        "一般天气",
        "medium",
        50,
        "weather:default",
    ),
)


# —— 地缘 / 经济 / 政策 / 产业：关键词规则 ——


def _keyword_profile(
    key: str,
    label: str,
    rules: tuple[tuple[tuple[str, ...], str, str, int], ...],
    fallback_mechanism: str,
) -> ImpactProfile:
    built = tuple(
        _rule(
            f"{key}.{index}",
            index * 10,
            ContainsAny("text", keywords),
            mechanism,
            band,
            score,
            f"{key}:{{text}}",
            factors=("{text}",),
        )
        for index, (keywords, mechanism, band, score) in enumerate(rules, start=1)
    )
    return ImpactProfile(
        key=key,
        label=label,
        labels={"text": "正文"},
        rules=built,
        fallback=_rule(
            f"{key}.default",
            100,
            Truthy("text"),
            fallback_mechanism,
            "medium",
            50,
            f"{key}:default",
        ),
    )


DEFAULT_POLICY_PROFILE = _keyword_profile(
    "default",
    "通用政策",
    (
        (("全面制裁", "禁运", "封锁"), "政策与合规", "critical", 90),
        (("出口管制", "关税", "禁用", "断供", "反倾销"), "政策与合规", "high", 70),
        (("监管新规", "合规"), "政策与合规", "medium", 50),
    ),
    "政策与合规",
)

GEOPOLITICAL_PROFILE = _keyword_profile(
    "geopolitical",
    "地缘政治与安全",
    (
        (("全面制裁", "禁运", "封锁"), "准入限制", "critical", 90),
        (("出口管制", "实体清单"), "准入限制", "high", 70),
        (("关税", "反倾销", "断供"), "政策与合规", "high", 70),
        (("双边关系", "政局", "冲突", "战争", "公共安全"), "政策与合规", "medium", 50),
    ),
    "政策与合规",
)

ECONOMIC_PROFILE = _keyword_profile(
    "economic",
    "经济与金融",
    (
        (("全面制裁", "禁运", "封锁"), "贸易摩擦", "critical", 90),
        (("出口管制", "关税", "反倾销", "断供", "禁用"), "贸易摩擦", "high", 70),
        (("汇率", "外汇"), "汇率波动", "medium", 50),
        (("监管新规", "合规", "货币政策"), "政策与合规", "medium", 50),
    ),
    "政策与合规",
)

POLICY_PROFILE = _keyword_profile(
    "policy",
    "政策与法规",
    (
        (("全面禁售", "禁用", "禁令"), "监管合规", "critical", 90),
        (("出口管制", "断供", "反倾销"), "监管合规", "high", 70),
        (("监管新规", "合规", "CSDDD", "CBAM", "UFLPA"), "监管合规", "medium", 50),
        (("劳动", "税收"), "政策与合规", "medium", 50),
    ),
    "政策与合规",
)

_INDUSTRY_KEYWORDS = _keyword_profile(
    "industry-keywords",
    "产业与供应市场",
    (
        (("断供", "禁售", "短缺", "停产"), "供应链中断", "high", 70),
        (("物流", "运价", "港口", "拥堵", "运力", "劳动力"), "供应链中断", "medium", 50),
    ),
    "供应链中断",
)

# —— 行情 ——

MARKET_BANDS: tuple[str, ...] = ("critical", "high", "medium", "low")
MARKET_SCORES: dict[str, int] = {"critical": 90, "high": 70, "medium": 50, "low": 25}

MARKET_PROFILE = ImpactProfile(
    key="market",
    label="市场行情",
    labels={
        "event_type": "事件类型",
        "suggested_severity": "行情档位",
    },
    rules=tuple(
        _rule(
            f"market.{band}",
            priority,
            All(
                (
                    In("event_type", MARKET_EVENT_TYPES, display_values=MARKET_EVENT_LABELS),
                    In("suggested_severity", (band,), display_values=(band,)),
                ),
                display=f"行情档位 = {band}",
            ),
            "市场行情",
            band,
            MARKET_SCORES[band],
            "market:band",
            factors=("band={suggested_severity}",),
        )
        for priority, band in enumerate(MARKET_BANDS, start=10)
    ),
    fallback=_rule(
        "market.default",
        90,
        In("event_type", MARKET_EVENT_TYPES, display_values=MARKET_EVENT_LABELS),
        "市场行情",
        "medium",
        50,
        "market:band",
    ),
)

INDUSTRY_PROFILE = ImpactProfile(
    key="industry",
    label="产业与供应市场",
    labels={
        "text": "正文",
        "event_type": "事件类型",
        "suggested_severity": "行情档位",
    },
    rules=(
        MARKET_PROFILE.rules
        # 行情事件走 band 规则；band 缺失时由行情兜底接管，不再落入关键词规则。
        + (_with_priority(MARKET_PROFILE.fallback, 19),)
        + tuple(
            _with_priority(rule, index * 10)
            for index, rule in enumerate(_INDUSTRY_KEYWORDS.rules, start=2)
        )
    ),
    fallback=_rule(
        "industry.default",
        100,
        Truthy("text"),
        "供应链中断",
        "medium",
        50,
        "industry:default",
    ),
)


# —— 天眼查 ——

TYC_PROFILE = ImpactProfile(
    key="tyc",
    label="供应商主体",
    labels={
        "hits": "天眼查维度",
        "change_summary": "变更记录",
        "risk_level": "风险总览",
        "has_dimensions": "天眼查维度",
    },
    rules=(
        _rule(
            "tyc.executed",
            10,
            Hit("hits", "get_default_event_info", "失信 / 被执行"),
            "履约能力",
            "critical",
            90,
            "tyc:executed",
            factors=("{hits}",),
        ),
        _rule(
            "tyc.litigation",
            20,
            HitAny("hits", ("get_hearing_notice", "get_court_notice"), "开庭 / 法院公告"),
            "法律争议",
            "high",
            70,
            "tyc:litigation",
            factors=("{hits}",),
        ),
        _rule(
            "tyc.judicial",
            30,
            Hit("hits", "get_judicial_case", "司法解析"),
            "法律争议",
            "high",
            70,
            "tyc:judicial",
            factors=("{hits}",),
        ),
        _rule(
            "tyc.change.governance",
            40,
            All(
                (
                    Hit("hits", "get_change_records", "变更记录"),
                    ContainsAny("change_summary", GOVERNANCE_KEYWORDS),
                )
            ),
            "治理变动",
            "medium",
            50,
            "tyc:change_records:governance",
            factors=("{change_summary}",),
        ),
        _rule(
            "tyc.change.other",
            41,
            Hit("hits", "get_change_records", "变更记录"),
            "一般变更",
            "low",
            25,
            "tyc:change_records",
            factors=("其他变更记录",),
        ),
        _rule(
            "tyc.overview.high",
            50,
            All(
                (
                    Hit("hits", "get_risk_overview", "风险总览"),
                    In("risk_level", ("高风险",)),
                )
            ),
            "综合风险",
            "critical",
            90,
            "tyc:overview:high",
            factors=("风险总览={risk_level}",),
        ),
        _rule(
            "tyc.overview.medium",
            51,
            All(
                (
                    Hit("hits", "get_risk_overview", "风险总览"),
                    In("risk_level", ("警示", "中风险")),
                )
            ),
            "综合风险",
            "medium",
            50,
            "tyc:overview:medium",
            factors=("风险总览={risk_level}",),
        ),
        _rule(
            "tyc.overview.low",
            52,
            Hit("hits", "get_risk_overview", "风险总览"),
            "综合风险",
            "low",
            25,
            "tyc:overview:low",
            factors=("风险总览={risk_level}",),
        ),
        _rule(
            "tyc.no_risk_hit",
            60,
            All(
                (Truthy("has_dimensions"), Empty("hits")),
                display="有命中但无风险维度",
            ),
            "未知机制",
            "medium",
            50,
            "tyc:no_risk_hit",
            needs_review=True,
            review_reason="天眼查命中但未识别到风险维度",
        ),
    ),
    fallback=_rule(
        "tyc.default",
        100,
        Truthy("has_dimensions"),
        "未知机制",
        "medium",
        50,
        "tyc:no_risk_hit",
        needs_review=True,
        review_reason="天眼查命中但未识别到风险维度",
    ),
)


# —— 事件细类 ——

_SUBTYPE_RULES = (
    _rule(
        "subtype.corporate_distress.critical",
        10,
        All(
            (
                Eq("subtype", "corporate_distress", display="企业经営异常"),
                ContainsAny("text", DISTRESS_KEYWORDS),
            )
        ),
        "履约能力",
        "critical",
        90,
        "subtype:corporate_distress:critical",
        factors=("{text}",),
    ),
    _rule(
        "subtype.corporate_distress",
        11,
        Eq("subtype", "corporate_distress", display="企业经営异常"),
        "经营异常",
        "high",
        70,
        "subtype:corporate_distress",
        factors=("企业经营异常",),
    ),
    _rule(
        "subtype.sanctions",
        12,
        Eq("subtype", "sanctions", display="制裁"),
        "准入限制",
        "critical",
        90,
        "subtype:sanctions",
        factors=("{subtype}",),
    ),
    _rule(
        "subtype.export_control",
        13,
        Eq("subtype", "export_control", display="出口管制"),
        "准入限制",
        "high",
        70,
        "subtype:export_control",
        factors=("{subtype}",),
    ),
    _rule(
        "subtype.judicial_case",
        14,
        Eq("subtype", "judicial_case", display="司法案件"),
        "法律争议",
        "high",
        70,
        "subtype:judicial_case",
        factors=("{subtype}",),
    ),
    _rule(
        "subtype.compliance_violation",
        15,
        Eq("subtype", "compliance_violation", display="合规违规"),
        "监管处罚",
        "medium",
        50,
        "subtype:compliance_violation",
        factors=("{subtype}",),
    ),
)

SUBTYPE_PROFILE = ImpactProfile(
    key="subtype",
    label="事件细类",
    labels={"subtype": "事件细类", "text": "正文"},
    rules=_SUBTYPE_RULES,
    fallback=_rule(
        "subtype.default",
        100,
        Truthy("subtype"),
        "未知机制",
        "medium",
        50,
        "subtype:{subtype}",
        factors=("{subtype}",),
    ),
)


# —— 供应商主体：细类 + 天眼查合并成一份规则表 ——


_SUBTYPE_BY_ID = {rule.id: rule for rule in _SUBTYPE_RULES}

CORPORATE_PROFILE = ImpactProfile(
    key="corporate",
    label="供应商主体",
    labels={
        "subtype": "事件细类",
        "text": "正文",
        "hits": "天眼查维度",
        "change_summary": "变更记录",
        "risk_level": "风险总览",
        "has_dimensions": "天眼查维度",
    },
    rules=(
        # 制裁细类优先于天眼查画像；其余细类在天眼查规则之后。
        _with_priority(_SUBTYPE_BY_ID["subtype.sanctions"], 1),
    )
    + TYC_PROFILE.rules
    + tuple(
        _with_priority(_SUBTYPE_BY_ID[rule_id], priority)
        for rule_id, priority in (
            ("subtype.export_control", 70),
            ("subtype.judicial_case", 71),
            ("subtype.compliance_violation", 72),
            ("subtype.corporate_distress.critical", 73),
            ("subtype.corporate_distress", 74),
        )
    ),
    fallback=_rule(
        "corporate.default",
        100,
        Truthy("subtype"),
        "未知机制",
        "medium",
        50,
        "fallback:{event_type}",
    ),
)

FALLBACK_PROFILE = ImpactProfile(
    key="fallback",
    label="兜底",
    labels={"event_type": "事件类型"},
    rules=(),
    fallback=_rule(
        "fallback.default",
        100,
        Truthy("event_type"),
        "未知机制",
        "medium",
        50,
        "fallback:{event_type}",
    ),
)

PROFILES: dict[str, ImpactProfile] = {
    profile.key: profile
    for profile in (
        NATURAL_PROFILE,
        GEOPOLITICAL_PROFILE,
        ECONOMIC_PROFILE,
        POLICY_PROFILE,
        INDUSTRY_PROFILE,
        CORPORATE_PROFILE,
        SUBTYPE_PROFILE,
        TYC_PROFILE,
        MARKET_PROFILE,
        DEFAULT_POLICY_PROFILE,
        FALLBACK_PROFILE,
    )
}

DIMENSION_PROFILES: dict[str, ImpactProfile] = {
    "natural": NATURAL_PROFILE,
    "geopolitical": GEOPOLITICAL_PROFILE,
    "economic": ECONOMIC_PROFILE,
    "policy": POLICY_PROFILE,
    "industry": INDUSTRY_PROFILE,
    "corporate": CORPORATE_PROFILE,
}


def _evidence(profile: ImpactProfile, facts: dict[str, object]) -> ImpactEvidence:
    matched = first_match(profile, facts)
    if matched is not None:
        rule, bindings = matched
        return ImpactEvidence(
            mechanism=rule.mechanism,
            band=rule.band,
            score=rule.score,
            factors=tuple(template.format(**bindings) for template in rule.factors),
            source=rule.source.format(**bindings),
            needs_review=rule.needs_review,
            review_reason=rule.review_reason,
        )
    fallback = profile.fallback
    string_facts = {key: str(value) for key, value in facts.items() if isinstance(value, str)}
    return ImpactEvidence(
        mechanism=fallback.mechanism,
        band=fallback.band,
        score=fallback.score,
        factors=tuple(template.format(**string_facts) for template in fallback.factors),
        source=fallback.source.format(**string_facts),
        needs_review=fallback.needs_review,
        review_reason=fallback.review_reason,
    )


def _extract_dimensions(raw_data: dict[str, object] | None) -> list[dict[str, object]]:
    if not isinstance(raw_data, dict):
        return []
    raw = raw_data.get("dimensions")
    if not isinstance(raw, list):
        return []
    return [cast(dict[str, object], item) for item in raw if isinstance(item, dict)]


def tyc_facts(raw_data: dict[str, object] | None) -> dict[str, object]:
    dimensions = _extract_dimensions(raw_data)
    hits = {
        str(item.get("key"))
        for item in dimensions
        if item.get("hit") is True and str(item.get("key")) in RISK_DIMENSIONS
    }
    change = next(
        (item for item in dimensions if item.get("key") == "get_change_records"),
        {},
    )
    overview = next(
        (item for item in dimensions if item.get("key") == "get_risk_overview"),
        {},
    )
    level = overview.get("risk_level")
    return {
        "hits": hits,
        "has_dimensions": bool(dimensions),
        "change_summary": str(change.get("summary") or ""),
        "risk_level": str(level) if level else "未知",
    }


def _alert_color(text: str) -> str:
    return next(
        (color for color, _, _ in ALERT_COLORS if f"{color}预警" in text),
        "",
    )


def evaluate(profile: ImpactProfile, facts: dict[str, object]) -> ImpactEvidence:
    return _evidence(profile, facts)


def impact_for(
    dimension_key: str,
    *,
    event_type: str,
    event_subtype: str | None,
    raw_data: dict[str, object] | None,
    title: str,
    content: str,
    suggested_severity: str | None = None,
) -> ImpactEvidence:
    profile = DIMENSION_PROFILES.get(dimension_key, FALLBACK_PROFILE)
    text = f"{title}\n{content}"
    facts: dict[str, object] = {
        "event_type": event_type or "",
        "subtype": event_subtype or "",
        "text": text,
        "alert_color": _alert_color(text),
        "suggested_severity": suggested_severity or "",
    }
    facts.update(tyc_facts(raw_data))
    return _evidence(profile, facts)


def weather_impact(title: str, content: str) -> ImpactEvidence:
    text = f"{title}\n{content}"
    return _evidence(
        NATURAL_PROFILE,
        {"text": text, "alert_color": _alert_color(text)},
    )


def policy_impact(
    title: str, content: str, dimension_key: str = "default"
) -> ImpactEvidence:
    profile = PROFILES.get(dimension_key, DEFAULT_POLICY_PROFILE)
    return _evidence(profile, {"text": f"{title}\n{content}"})


def tyc_impact(raw_data: dict[str, object] | None) -> ImpactEvidence:
    return _evidence(TYC_PROFILE, tyc_facts(raw_data))


def subtype_impact(
    event_subtype: str | None,
    title: str = "",
    content: str = "",
) -> ImpactEvidence:
    return _evidence(
        SUBTYPE_PROFILE,
        {"subtype": event_subtype or "", "text": f"{title}\n{content}"},
    )


def market_impact(suggested_severity: str | None) -> ImpactEvidence:
    return _evidence(
        MARKET_PROFILE,
        {
            "event_type": "market",
            "suggested_severity": suggested_severity or "",
        },
    )


def fallback_impact(*, event_type: str, title: str, content: str) -> ImpactEvidence:
    return _evidence(
        FALLBACK_PROFILE,
        {"event_type": event_type or "", "text": f"{title}\n{content}"},
    )


def impact_policy_rows(dimension_key: str) -> tuple[ImpactMechanism, ...]:
    """维度声明的影响机制表：与引擎规则同源，条件由 ``when`` 渲染。"""
    profile = DIMENSION_PROFILES[dimension_key]
    return tuple(
        ImpactMechanism(mechanism=mechanism, band=band, condition=condition)
        for mechanism, band, condition in render_display_rows(profile)
    )


__all__ = [
    "CORPORATE_PROFILE",
    "DIMENSION_PROFILES",
    "MARKET_PROFILE",
    "NATURAL_PROFILE",
    "PROFILES",
    "impact_for",
    "impact_policy_rows",
    "market_impact",
    "policy_impact",
    "subtype_impact",
    "tyc_impact",
    "weather_impact",
]
