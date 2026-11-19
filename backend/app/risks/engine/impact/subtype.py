"""按事件细类兜底影响档位：用于无结构化上下文、但细类本身有明确语义的事件。

只覆盖监管/地缘中“措辞即结论”的细类；其余仍走 fallback 的 medium。
企业经営异常再按原文关键词区分停业/吊销等持续履约受损情形。
"""

from __future__ import annotations

from app.risks.engine.impact.types import ImpactEvidence

_SUBTYPE_BANDS: dict[str, tuple[str, str, int]] = {
    "sanctions": ("准入限制", "critical", 90),
    "export_control": ("准入限制", "high", 70),
    "judicial_case": ("法律争议", "high", 70),
    "compliance_violation": ("监管处罚", "medium", 50),
}

_DISTRESS_CRITICAL_KEYWORDS = ("停业", "吊销", "破产", "清算", "注销")


def subtype_impact(
    event_subtype: str | None,
    title: str = "",
    content: str = "",
) -> ImpactEvidence:
    text = f"{title}\n{content}"
    if event_subtype == "corporate_distress":
        hit = next((word for word in _DISTRESS_CRITICAL_KEYWORDS if word in text), None)
        if hit is not None:
            return ImpactEvidence(
                mechanism="履约能力",
                band="critical",
                score=90,
                factors=(hit,),
                source="subtype:corporate_distress:critical",
            )
        return ImpactEvidence(
            mechanism="经营异常",
            band="high",
            score=70,
            factors=("企业经营异常",),
            source="subtype:corporate_distress",
        )
    mechanism, band, score = _SUBTYPE_BANDS.get(
        event_subtype or "", ("未知机制", "medium", 50)
    )
    return ImpactEvidence(
        mechanism=mechanism,
        band=band,
        score=score,
        factors=(event_subtype,) if event_subtype else (),
        source=f"subtype:{event_subtype}" if event_subtype else "subtype:unknown",
    )
