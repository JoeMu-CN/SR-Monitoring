"""行情影响策略：沿用行情评估的确定性 severity band，不读 LLM 文本判断。"""

from __future__ import annotations

from app.risks.engine.impact.types import ImpactEvidence

_BANDS: dict[str, int] = {
    "critical": 90,
    "high": 70,
    "medium": 50,
    "low": 25,
}


def market_impact(suggested_severity: str | None) -> ImpactEvidence:
    """``suggested_severity`` 在行情路径由 ``market/evaluation.py`` 的 band 提供。"""
    band = suggested_severity if suggested_severity in _BANDS else "medium"
    return ImpactEvidence(
        mechanism="市场行情",
        band=band,
        score=_BANDS[band],
        factors=(f"band={band}",),
        source="market:band",
    )
