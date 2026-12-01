"""影响强度策略：把信源结构化事实映射为 impact 档位。

设计边界（规则引擎 v2）：
- LLM 不参与 impact 档位判定；``suggested_severity`` 只在行情等已确定性
  分档的信源里作为 band 输入，或在纯文本兜底时作为审计字段。
- 机制是有限枚举，不是穷举事件；未知机制一律显式兜底并标记。
- 返回值只表达 impact，不涉及 certainty 与最终等级。
- 规则表在 ``catalog`` 中声明，引擎判定与工作台「条件 / 档位」表同源。
"""

from __future__ import annotations

from app.risks.engine.impact.catalog import (
    fallback_impact,
    impact_for,
    market_impact,
    policy_impact,
    subtype_impact,
    tyc_impact,
    weather_impact,
)
from app.risks.engine.impact.types import ImpactEvidence

__all__ = [
    "ImpactEvidence",
    "fallback_impact",
    "impact_for",
    "market_impact",
    "policy_impact",
    "subtype_impact",
    "tyc_impact",
    "weather_impact",
]
