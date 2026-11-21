"""政策与地缘影响策略：按原文措施类型关键词定档。

第一版只做关键词表；未命中时按 medium 兜底，并由 certainty 上限约束等级。
同一套关键词强度被地缘、经济、政策三个维度复用，但机制名按维度语义区分，
避免三个维度的机制表看起来完全一样：

- 地缘政治：制裁/出口管制 → ``准入限制``，其余措施 → ``政策与合规``
- 经济与金融：贸易措施 → ``贸易摩擦``，汇率 → ``汇率波动``，其余 → ``政策与合规``
- 政策与法规：监管/禁售/合规要求 → ``监管合规``，劳动税收 → ``政策与合规``
- 产业与供应市场：断供/物流 → ``供应链中断``（行情由 market 策略处理）
"""

from __future__ import annotations

from dataclasses import dataclass

from app.risks.engine.impact.types import ImpactEvidence


@dataclass(frozen=True)
class PolicyRule:
    """一条关键词规则：命中任一关键词即采用该机制、档位与代表分。"""

    keywords: tuple[str, ...]
    mechanism: str
    band: str
    score: int


_DEFAULT_FALLBACK: dict[str, str] = {
    "default": "政策与合规",
    "geopolitical": "政策与合规",
    "economic": "政策与合规",
    "policy": "政策与合规",
    "industry": "供应链中断",
}

_RULES: dict[str, tuple[PolicyRule, ...]] = {
    # 未指定维度时的通用关键词表（保持既有调用方的行为）。
    "default": (
        PolicyRule(("全面制裁", "禁运", "封锁"), "政策与合规", "critical", 90),
        PolicyRule(
            ("出口管制", "关税", "禁用", "断供", "反倾销"),
            "政策与合规",
            "high",
            70,
        ),
        PolicyRule(("监管新规", "合规"), "政策与合规", "medium", 50),
    ),
    "geopolitical": (
        PolicyRule(("全面制裁", "禁运", "封锁"), "准入限制", "critical", 90),
        PolicyRule(("出口管制", "实体清单"), "准入限制", "high", 70),
        PolicyRule(("关税", "反倾销", "断供"), "政策与合规", "high", 70),
        PolicyRule(
            ("双边关系", "政局", "冲突", "战争", "公共安全"),
            "政策与合规",
            "medium",
            50,
        ),
    ),
    "economic": (
        PolicyRule(("全面制裁", "禁运", "封锁"), "贸易摩擦", "critical", 90),
        PolicyRule(
            ("出口管制", "关税", "反倾销", "断供", "禁用"),
            "贸易摩擦",
            "high",
            70,
        ),
        PolicyRule(("汇率", "外汇"), "汇率波动", "medium", 50),
        PolicyRule(
            ("监管新规", "合规", "货币政策"),
            "政策与合规",
            "medium",
            50,
        ),
    ),
    "policy": (
        PolicyRule(("全面禁售", "禁用", "禁令"), "监管合规", "critical", 90),
        PolicyRule(("出口管制", "断供", "反倾销"), "监管合规", "high", 70),
        PolicyRule(
            ("监管新规", "合规", "CSDDD", "CBAM", "UFLPA"),
            "监管合规",
            "medium",
            50,
        ),
        PolicyRule(("劳动", "税收"), "政策与合规", "medium", 50),
    ),
    "industry": (
        PolicyRule(("断供", "禁售", "短缺", "停产"), "供应链中断", "high", 70),
        PolicyRule(
            ("物流", "运价", "港口", "拥堵", "运力", "劳动力"),
            "供应链中断",
            "medium",
            50,
        ),
    ),
}


def policy_impact(
    title: str,
    content: str,
    dimension_key: str = "default",
) -> ImpactEvidence:
    text = f"{title}\n{content}"
    for rule in _RULES.get(dimension_key, ()):
        keyword = next((word for word in rule.keywords if word in text), None)
        if keyword is not None:
            return ImpactEvidence(
                mechanism=rule.mechanism,
                band=rule.band,
                score=rule.score,
                factors=(keyword,),
                source=f"{dimension_key}:{keyword}",
            )
    mechanism = _DEFAULT_FALLBACK.get(dimension_key, "政策与合规")
    return ImpactEvidence(
        mechanism=mechanism,
        band="medium",
        score=50,
        factors=(),
        source=f"{dimension_key}:default",
    )
