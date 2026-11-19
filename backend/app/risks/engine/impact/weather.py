"""气象影响策略：预警颜色优先，其次关键天气现象，最后保守兜底。"""

from __future__ import annotations

from app.risks.engine.impact.types import ImpactEvidence

_COLOR_BANDS: tuple[tuple[str, str, int], ...] = (
    ("红色", "critical", 90),
    ("橙色", "high", 70),
    ("黄色", "medium", 50),
    ("蓝色", "low", 25),
)

# 无预警颜色时，按原文明确出现的灾害性天气现象定档。
_SEVERE_KEYWORDS = (
    "特大暴雨",
    "大暴雨",
    "暴雪",
    "台风",
    "地震",
    "山洪",
    "泥石流",
    "滑坡",
)


def weather_impact(title: str, content: str) -> ImpactEvidence:
    text = f"{title}\n{content}"
    for color, band, score in _COLOR_BANDS:
        if f"{color}预警" in text:
            return ImpactEvidence(
                mechanism="灾害性天气",
                band=band,
                score=score,
                factors=(f"{color}预警",),
                source=f"weather:{color}",
            )
    severe = next((word for word in _SEVERE_KEYWORDS if word in text), None)
    if severe is not None:
        return ImpactEvidence(
            mechanism="灾害性天气",
            band="high",
            score=70,
            factors=(severe,),
            source="weather:severe",
        )
    return ImpactEvidence(
        mechanism="一般天气",
        band="medium",
        score=50,
        factors=(),
        source="weather:default",
    )
