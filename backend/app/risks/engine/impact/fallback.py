"""兜底影响策略：无结构化机制可识别时按 medium 处理。

兜底的等级最终仍受 certainty 上限约束；纯文本信源通常只能到 P3。
"""

from __future__ import annotations

from app.risks.engine.impact.types import ImpactEvidence


def fallback_impact(*, event_type: str, title: str, content: str) -> ImpactEvidence:
    return ImpactEvidence(
        mechanism="未知机制",
        band="medium",
        score=50,
        factors=(),
        source=f"fallback:{event_type or 'unknown'}",
    )
