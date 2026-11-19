"""可配置风险评分引擎。

D7 将 D5/D6 的固定评分替换为可通过环境变量调整的评分引擎，
支持强制规则、可配置分级阈值和提醒自动失效。
"""

import json
import os
from dataclasses import dataclass, field
from typing import cast


@dataclass(frozen=True)
class ForcedRule:
    """强制规则：满足条件时直接产生指定等级，绕过常规评分。"""

    name: str
    description: str
    event_types: tuple[str, ...]  # 空元组表示匹配所有事件类型
    match_types: tuple[str, ...]  # 空元组表示匹配所有匹配类型
    forced_level: str
    reason: str
    event_subtypes: tuple[str, ...] = ()


# 显式等级序：数值越小等级越严。合并 LLM 建议与 base 时只允许取更严者，
# 严禁用字符串比较或隐式排序。
LEVEL_RANK: dict[str, int] = {"P1": 1, "P2": 2, "P3": 3, "P4": 4}


@dataclass(frozen=True)
class LlmSuggestion:
    """LLM 建议等级输入（可空等级 + 置信度 + 证据理由）。"""

    suggested_level: str | None = None
    confidence: float = 0.0
    rationale: str | None = None


def coerce_llm_adopt_threshold(value: object) -> float | None:
    """解析 LLM 采纳阈值：仅接受 [0, 1] 的数值（拒绝 bool），非法返回 None。"""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    threshold = float(value)
    if not 0.0 <= threshold <= 1.0:
        return None
    return threshold


@dataclass(frozen=True)
class ScoringSettings:
    """评分配置。所有维度分值、分级阈值和强制规则均可通过配置调整。"""

    rule_version: str = "risk-score-v1"
    severity_scores: dict[str, int] = field(
        default_factory=lambda: {"critical": 35, "high": 28, "medium": 20, "low": 10}
    )
    association_scores: dict[str, int] = field(
        default_factory=lambda: {
            "registry_no": 30,
            "legal_name": 25,
            "alias": 25,
            "site_distance": 20,
            "site_text": 20,
            # 省/市级弱匹配：天气与地质公告只给到省、市时的低分关联。
            "site_region": 10,
            "product": 12,
        }
    )
    credibility_weight: float = 0.2
    timeliness_with_date: int = 10
    timeliness_without_date: int = 5
    product_relevance_score: int = 5
    p1_min: int = 85
    p2_min: int = 65
    p3_min: int = 40
    # LLM 建议等级的独立采纳阈值：confidence >= θ 才考虑建议（与 AI review 的
    # 0.65 复核阈值解耦）。建议只能确认或提升 base 等级，不参与降级。
    llm_adopt_threshold: float = 0.75
    strong_match_types: frozenset[str] = field(
        default_factory=lambda: frozenset({"registry_no", "legal_name", "alias"})
    )
    alert_expiry_days: int = 90
    # ── v2 双轴评分 ──────────────────────────────────────────────
    # impact 四档代表分；分数只用于排序，不表示连续精度。
    impact_scores: dict[str, int] = field(
        default_factory=lambda: {
            "critical": 90,
            "high": 70,
            "medium": 50,
            "low": 25,
        }
    )
    # certainty 各档的等级上限；未知档按 P4 处理（fail-closed）。
    certainty_ceilings: dict[str, str] = field(
        default_factory=lambda: {
            "entity_exact": "P1",
            "site_district": "P2",
            "site_region": "P3",
            "product_industry": "P3",
            "macro": "P4",
        }
    )
    forced_rules: tuple[ForcedRule, ...] = (
        ForcedRule(
            name="sanctions_entity_hit",
            description="供应商主体直接命中制裁事件",
            event_types=("compliance", "judicial"),
            match_types=("registry_no", "legal_name", "alias"),
            forced_level="P1",
            reason="供应商主体直接命中制裁事件，强制提升为 P1",
            # 只认明确制裁子类型：普通 judicial_case / compliance_violation 是常规
            # 司法与合规事项，走评分链的等级上限，不得粗放升级为 P1。
            event_subtypes=("sanctions",),
        ),
    )


_DEFAULT = ScoringSettings()


def load_scoring_settings() -> ScoringSettings:
    """从环境变量加载评分配置，未设置的项使用默认值。

    环境变量 RISK_SCORING_CONFIG 接受 JSON 对象，键与 ScoringSettings
    字段同名。例如：
        {"p1_min": 90, "severity_scores": {"critical": 40}}
    """
    raw = os.getenv("RISK_SCORING_CONFIG", "").strip()
    if not raw:
        return _DEFAULT
    try:
        overrides: dict[str, object] = json.loads(raw)
    except json.JSONDecodeError:
        return _DEFAULT
    if not isinstance(overrides, dict):
        return _DEFAULT

    valid_keys = {
        "rule_version",
        "severity_scores",
        "association_scores",
        "credibility_weight",
        "timeliness_with_date",
        "timeliness_without_date",
        "product_relevance_score",
        "p1_min",
        "p2_min",
        "p3_min",
        "alert_expiry_days",
        "impact_scores",
        "certainty_ceilings",
    }
    kwargs: dict[str, object] = {}
    for key in valid_keys:
        if key in overrides:
            kwargs[key] = overrides[key]

    # llm_adopt_threshold 单独解析：仅接受 [0, 1] 数值，非法值忽略并回退默认。
    threshold = coerce_llm_adopt_threshold(overrides.get("llm_adopt_threshold"))
    if threshold is not None:
        kwargs["llm_adopt_threshold"] = threshold

    # 合并 dict 类型字段（未提供的键保留默认值）
    for dict_key in ("severity_scores", "association_scores"):
        if dict_key in kwargs and isinstance(kwargs[dict_key], dict):
            override_dict = cast(dict[str, int], kwargs[dict_key])
            merged: dict[str, int] = dict(getattr(_DEFAULT, dict_key))
            merged.update(override_dict)
            kwargs[dict_key] = merged

    # v2 双轴字段同为 dict 键级合并（值类型为 int / str，不做类型转换）。
    for v2_key in ("impact_scores", "certainty_ceilings"):
        if v2_key in kwargs and isinstance(kwargs[v2_key], dict):
            overrides_dict = cast(dict[str, object], kwargs[v2_key])
            merged_v2: dict[str, object] = dict(getattr(_DEFAULT, v2_key))
            merged_v2.update(overrides_dict)
            kwargs[v2_key] = merged_v2

    # strong_match_types 特殊处理
    if "strong_match_types" in overrides and isinstance(
        overrides["strong_match_types"], list
    ):
        strong_types = cast(list[str], overrides["strong_match_types"])
        kwargs["strong_match_types"] = frozenset(strong_types)

    # forced_rules 特殊处理
    if "forced_rules" in overrides and isinstance(overrides["forced_rules"], list):
        raw_rules = cast(list[object], overrides["forced_rules"])
        rules: list[ForcedRule] = []
        for item in raw_rules:
            if isinstance(item, dict):
                rules.append(
                    ForcedRule(
                        name=str(item.get("name", "")),
                        description=str(item.get("description", "")),
                        event_types=tuple(item.get("event_types", [])),
                        match_types=tuple(item.get("match_types", [])),
                        forced_level=str(item.get("forced_level", "P1")),
                        reason=str(item.get("reason", "")),
                        event_subtypes=tuple(item.get("event_subtypes", [])),
                    )
                )
        kwargs["forced_rules"] = tuple(rules)

    return ScoringSettings(**kwargs)  # type: ignore[arg-type]


def compute_score(
    settings: ScoringSettings,
    severity: str,
    match_score: int,
    credibility: int,
    has_published_at: bool,
    product_relevant: bool,
) -> tuple[int, dict[str, object]]:
    """计算风险总分和各维度明细。"""
    severity_score = settings.severity_scores.get(severity, 0)
    credibility_score = round(credibility * settings.credibility_weight)
    timeliness = (
        settings.timeliness_with_date
        if has_published_at
        else settings.timeliness_without_date
    )
    product_score = settings.product_relevance_score if product_relevant else 0

    detail: dict[str, object] = {
        "rule_version": settings.rule_version,
        "severity": severity_score,
        "association": match_score,
        "source_credibility": credibility_score,
        "timeliness": timeliness,
        "product_relevance": product_score,
    }
    total = severity_score + match_score + credibility_score + timeliness + product_score
    return min(total, 100), detail


def compute_level(settings: ScoringSettings, score: int) -> str:
    """根据总分计算 P1 至 P4 等级。"""
    if score >= settings.p1_min:
        return "P1"
    if score >= settings.p2_min:
        return "P2"
    if score >= settings.p3_min:
        return "P3"
    return "P4"


def apply_level_cap(
    settings: ScoringSettings,
    level: str,
    match_type: str,
    detail: dict[str, object],
) -> str:
    """对弱关联（无主体精确匹配）设置等级上限。"""
    types = set(match_type.split("+"))
    if types == {"country"} and level != "P4":
        detail["level_cap"] = "country_only_max_p4"
        return "P4"
    # 省/市级弱匹配（中央气象台公告等只给到省、市的事件）：即便 AI 建议更高等级，
    # 也不得超过 P3。区县精确匹配（site_text）或主体/产品命中不受此限制。
    if types == {"site_region"} and level in {"P1", "P2"}:
        detail["level_cap"] = "site_region_only_max_p3"
        return "P3"
    if level == "P1" and types.isdisjoint(settings.strong_match_types):
        detail["level_cap"] = "weak_association_max_p2"
        return "P2"
    return level


def apply_forced_rules(
    settings: ScoringSettings,
    event_type: str,
    match_type: str,
    level: str,
    score: int,
    detail: dict[str, object],
    event_subtype: str | None = None,
) -> tuple[str, int]:
    """检查强制规则，命中时直接返回指定等级和满分。"""
    match_types = set(match_type.split("+"))
    for rule in settings.forced_rules:
        if rule.event_types and event_type not in rule.event_types:
            continue
        if rule.event_subtypes and event_subtype not in rule.event_subtypes:
            continue
        if rule.match_types and match_types.isdisjoint(set(rule.match_types)):
            continue
        detail["forced_rule"] = {
            "name": rule.name,
            "description": rule.description,
            "reason": rule.reason,
            "original_level": level,
            "original_score": score,
        }
        return rule.forced_level, 100
    return level, score


def _stricter_level(base: str, suggested: str | None) -> str:
    """取更严（rank 更小）的等级；建议为空或未知时保持 base。"""
    if suggested is None or suggested not in LEVEL_RANK:
        return base
    return base if LEVEL_RANK[base] <= LEVEL_RANK[suggested] else suggested


def _level_score_floor(settings: ScoringSettings, level: str) -> int:
    """等级对应的运行时分数下限；P4 与未知等级为 0。"""
    match level:
        case "P1":
            return settings.p1_min
        case "P2":
            return settings.p2_min
        case "P3":
            return settings.p3_min
        case _:
            return 0


def resolve_level(
    settings: ScoringSettings,
    suggestion: LlmSuggestion,
    event_type: str,
    match_type: str,
    score: int,
    detail: dict[str, object],
    event_subtype: str | None = None,
) -> tuple[str, int]:
    """确定性评分链唯一实现：base → LLM 采纳 → 上限 → 强制规则。

    - base = compute_level(score)；
    - 仅当建议等级合法且 confidence >= settings.llm_adopt_threshold 时采纳：
      取 base 与建议中更严（rank 更小）者——LLM 只能确认或提升，绝不降级 base；
    - 弱关联上限在采纳之后、强制规则在最后，二者均不可被 LLM 绕过；
    - 采纳且最终等级比 base 更严时，score 提升到该等级的运行时阈值
      （p1_min/p2_min/p3_min，不写死常量），保证等级与分数一致。

    detail 恒写入审计键：deterministic_level/llm_level/llm_confidence/llm_adopted/
    llm_theta/llm_rationale/capped_level/final_level。
    """
    base = compute_level(settings, score)
    suggested = suggestion.suggested_level
    adopted = (
        suggested is not None
        and suggested in LEVEL_RANK
        and suggestion.confidence >= settings.llm_adopt_threshold
    )
    merged = _stricter_level(base, suggested) if adopted else base
    detail["deterministic_level"] = base
    detail["llm_level"] = suggested
    detail["llm_confidence"] = suggestion.confidence
    detail["llm_adopted"] = adopted
    detail["llm_theta"] = settings.llm_adopt_threshold
    detail["llm_rationale"] = suggestion.rationale
    capped = apply_level_cap(settings, merged, match_type, detail)
    detail["capped_level"] = capped
    final, final_score = apply_forced_rules(
        settings,
        event_type,
        match_type,
        capped,
        score,
        detail,
        event_subtype=event_subtype,
    )
    if adopted and LEVEL_RANK[final] < LEVEL_RANK[base]:
        final_score = max(final_score, _level_score_floor(settings, final))
    detail["final_level"] = final
    return final, final_score


# ── v2 双轴评分（impact × certainty）─────────────────────────────

# impact 档位到等级的固定映射；与 compute_level 的分数线解耦。
IMPACT_LEVEL: dict[str, str] = {
    "critical": "P1",
    "high": "P2",
    "medium": "P3",
    "low": "P4",
}

CERTAINTY_LABELS: dict[str, str] = {
    "entity_exact": "主体精确",
    "site_district": "区县精确",
    "site_region": "省市",
    "product_industry": "产品/行业",
    "macro": "国家/币种",
}


def certainty_for_match_types(match_types: set[str]) -> str:
    """把命中的匹配柱映射为关联确定性档位（多柱取最高确定性）。"""
    if match_types & {"registry_no", "legal_name", "alias"}:
        return "entity_exact"
    if "site_text" in match_types:
        return "site_district"
    if "site_region" in match_types:
        return "site_region"
    if match_types & {"product", "industry"}:
        return "product_industry"
    return "macro"


def _looser_level(first: str, second: str) -> str:
    """按 LEVEL_RANK 取更宽松（rank 更大）的等级。"""
    return first if LEVEL_RANK[first] >= LEVEL_RANK[second] else second


def resolve_level_v2(
    settings: ScoringSettings,
    *,
    impact_band: str,
    impact_score: int,
    impact_source: str,
    impact_mechanism: str,
    impact_facts: list[str],
    certainty: str,
    match_type: str,
    event_type: str,
    detail: dict[str, object],
    event_subtype: str | None = None,
    llm_severity: str | None = None,
    needs_review: bool = False,
    review_reason: str | None = None,
) -> tuple[str, int]:
    """v2 唯一评分链：impact → certainty 上限 → 强制规则。

    - ``impact_band`` 由信源结构化事实推导，LLM 不参与；
    - ``certainty`` 是枚举，不是分数；其上限对等级形成硬约束；
    - 等级取 ``impact_level`` 与 ``certainty_ceiling`` 中更宽松者；
    - 强制规则是 certainty 上限的唯一例外通道，命中时 impact 记 100。

    detail 恒写入审计键：engine/impact/impact_level/impact_source/
    impact_mechanism/impact_facts/certainty/certainty_basis/
    certainty_ceiling/base_level/final_level/llm_severity/needs_review。
    """
    band = impact_band if impact_band in IMPACT_LEVEL else "medium"
    impact_level = IMPACT_LEVEL[band]
    base_score = (
        impact_score if band == impact_band else settings.impact_scores.get(band, 50)
    )
    ceiling = settings.certainty_ceilings.get(certainty, "P4")
    if ceiling not in LEVEL_RANK:
        ceiling = "P4"
    level = _looser_level(impact_level, ceiling)

    detail.update(
        {
            "rule_version": settings.rule_version,
            "engine": "v2",
            "impact": base_score,
            "impact_level": band,
            "impact_source": impact_source,
            "impact_mechanism": impact_mechanism,
            "impact_facts": list(impact_facts),
            "certainty": certainty,
            "certainty_basis": match_type,
            "certainty_ceiling": ceiling,
            "base_level": level,
            "llm_severity": llm_severity,
            "needs_review": needs_review,
            "review_reason": review_reason,
        }
    )

    final, final_score = apply_forced_rules(
        settings,
        event_type,
        match_type,
        level,
        base_score,
        detail,
        event_subtype=event_subtype,
    )
    if detail.get("forced_rule"):
        # 强制规则是例外通道：分数记为 100，与"算出来的等级"区分。
        detail["impact"] = 100
        final_score = 100
    detail["final_level"] = final
    return final, final_score
