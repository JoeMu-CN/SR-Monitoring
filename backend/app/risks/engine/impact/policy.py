"""政策与地缘影响策略：按原文措施类型关键词定档。

第一版只做关键词表；未命中时按 medium 兜底，并由 certainty 上限约束等级。
"""

from __future__ import annotations

from app.risks.engine.impact.types import ImpactEvidence

_POLICY_KEYWORDS: tuple[tuple[str, str, int], ...] = (
    ("全面制裁", "critical", 90),
    ("禁运", "critical", 90),
    ("封锁", "critical", 90),
    ("出口管制", "high", 70),
    ("关税", "high", 70),
    ("禁用", "high", 70),
    ("断供", "high", 70),
    ("反倾销", "high", 70),
    ("监管新规", "medium", 50),
    ("合规", "medium", 50),
)


def policy_impact(title: str, content: str) -> ImpactEvidence:
    text = f"{title}\n{content}"
    for keyword, band, score in _POLICY_KEYWORDS:
        if keyword in text:
            return ImpactEvidence(
                mechanism="政策与合规",
                band=band,
                score=score,
                factors=(keyword,),
                source=f"policy:{keyword}",
            )
    return ImpactEvidence(
        mechanism="政策与合规",
        band="medium",
        score=50,
        factors=(),
        source="policy:default",
    )
