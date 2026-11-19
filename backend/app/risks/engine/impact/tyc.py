"""天眼查影响策略：按命中的风险维度 key 与风险总览等级定档。

输入是 ``raw_signals.raw_data["dimensions"]``，由 ``tyc_report.py`` 确定性解析，
不是模型输出。第一版只做维度级；金额、角色等更细因子作为后续独立开关。
"""

from __future__ import annotations

from typing import cast

from app.risks.engine.impact.types import ImpactEvidence

# 只有风险相关维度参与 impact；行政许可、抽查、信用评价等不是风险信号。
_RISK_DIMENSIONS = frozenset(
    {
        "get_risk_overview",
        "get_judicial_case",
        "get_default_event_info",
        "get_hearing_notice",
        "get_court_notice",
        "get_change_records",
    }
)

# 治理层关键变更才升到 medium；其他变更记录按 low 处理。
_GOVERNANCE_KEYWORDS = (
    "法定代表人",
    "负责人",
    "董事长",
    "实际控制人",
    "股东",
    "注册地址",
    "注册资本",
)

_HIGH_RISK_LEVELS = frozenset({"高风险"})
_MEDIUM_RISK_LEVELS = frozenset({"警示", "中风险"})


def _extract_dimensions(raw_data: dict[str, object] | None) -> list[dict[str, object]]:
    if not isinstance(raw_data, dict):
        return []
    raw = raw_data.get("dimensions")
    if not isinstance(raw, list):
        return []
    return [cast(dict[str, object], item) for item in raw if isinstance(item, dict)]


def tyc_impact(raw_data: dict[str, object] | None) -> ImpactEvidence:
    """天眼查维度 → impact；只认风险相关且 hit=true 的维度。"""
    dimensions = _extract_dimensions(raw_data)
    hits = {
        str(item.get("key")): item
        for item in dimensions
        if item.get("hit") is True and str(item.get("key")) in _RISK_DIMENSIONS
    }
    if not hits:
        return ImpactEvidence(
            mechanism="未知机制",
            band="medium",
            score=50,
            factors=(),
            source="tyc:no_risk_hit",
            needs_review=True,
            review_reason="天眼查命中但未识别到风险维度",
        )

    if "get_default_event_info" in hits:
        return ImpactEvidence(
            mechanism="履约能力",
            band="critical",
            score=90,
            factors=("失信/被执行",),
            source="tyc:executed",
        )
    if "get_hearing_notice" in hits or "get_court_notice" in hits:
        return ImpactEvidence(
            mechanism="法律争议",
            band="high",
            score=70,
            factors=("开庭/法院公告",),
            source="tyc:litigation",
        )
    if "get_judicial_case" in hits:
        return ImpactEvidence(
            mechanism="法律争议",
            band="high",
            score=70,
            factors=("司法解析",),
            source="tyc:judicial",
        )
    if "get_change_records" in hits:
        summary = str(hits["get_change_records"].get("summary") or "")
        governance = next((word for word in _GOVERNANCE_KEYWORDS if word in summary), None)
        if governance is not None:
            return ImpactEvidence(
                mechanism="治理变动",
                band="medium",
                score=50,
                factors=(governance,),
                source="tyc:change_records:governance",
            )
        return ImpactEvidence(
            mechanism="一般变更",
            band="low",
            score=25,
            factors=("其他变更记录",),
            source="tyc:change_records",
        )

    overview = hits.get("get_risk_overview", {})
    level = overview.get("risk_level")
    if level in _HIGH_RISK_LEVELS:
        return ImpactEvidence(
            mechanism="综合风险",
            band="critical",
            score=90,
            factors=(f"风险总览={level}",),
            source="tyc:overview:high",
        )
    if level in _MEDIUM_RISK_LEVELS:
        return ImpactEvidence(
            mechanism="综合风险",
            band="medium",
            score=50,
            factors=(f"风险总览={level}",),
            source="tyc:overview:medium",
        )
    return ImpactEvidence(
        mechanism="综合风险",
        band="low",
        score=25,
        factors=(f"风险总览={level or '未知'}",),
        source="tyc:overview:low",
    )
