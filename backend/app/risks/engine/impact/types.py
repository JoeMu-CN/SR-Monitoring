"""影响强度策略的共享类型（独立模块，避免策略与包的循环导入）。"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ImpactEvidence:
    """一次 impact 判定：机制、档位、代表分、因子与来源。"""

    mechanism: str
    band: str
    score: int
    factors: tuple[str, ...]
    source: str
    needs_review: bool = False
    review_reason: str | None = None
