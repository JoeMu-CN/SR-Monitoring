"""影响强度策略：把信源结构化事实映射为 impact 档位。

设计边界（规则引擎 v2）：
- LLM 不参与 impact 档位判定；``suggested_severity`` 只在行情等已确定性
  分档的信源里作为 band 输入，或在纯文本兜底时作为审计字段。
- 机制是有限枚举，不是穷举事件；未知机制一律显式兜底并标记。
- 返回值只表达 impact，不涉及 certainty 与最终等级。
"""

from __future__ import annotations

from app.risks.engine.impact.fallback import fallback_impact
from app.risks.engine.impact.market import market_impact
from app.risks.engine.impact.policy import policy_impact
from app.risks.engine.impact.subtype import subtype_impact
from app.risks.engine.impact.tyc import tyc_impact
from app.risks.engine.impact.types import ImpactEvidence
from app.risks.engine.impact.weather import weather_impact


def impact_for(
    dimension_key: str,
    *,
    event_type: str,
    event_subtype: str | None,
    raw_data: dict[str, object] | None,
    title: str,
    content: str,
    suggested_severity: str | None = None,
) -> ImpactEvidence:
    """按维度分派影响策略；未知维度走兜底。"""
    if dimension_key == "corporate":
        # 制裁细类优先于画像维度：天眼查报告可能只标记 sanctions 而没有独立维度命中。
        if event_subtype == "sanctions":
            return subtype_impact("sanctions", title, content)
        if isinstance(raw_data, dict) and isinstance(raw_data.get("dimensions"), list):
            return tyc_impact(raw_data)
        # 无天眼查维度时，制裁/出口管制/经营异常等细类本身有明确语义，
        # 按细类与原文关键词定档；其余走兜底，沙箱可再用样例 severity 模拟。
        if event_subtype in {
            "sanctions",
            "export_control",
            "judicial_case",
            "compliance_violation",
            "corporate_distress",
        }:
            return subtype_impact(event_subtype, title, content)
        return fallback_impact(event_type=event_type, title=title, content=content)
    if dimension_key == "natural":
        return weather_impact(title, content)
    if dimension_key == "industry":
        if event_type in {"market", "exchange_rate"}:
            return market_impact(suggested_severity)
        return policy_impact(title, content, dimension_key)
    if dimension_key in {"economic", "geopolitical", "policy"}:
        return policy_impact(title, content, dimension_key)
    return fallback_impact(event_type=event_type, title=title, content=content)


__all__ = [
    "ImpactEvidence",
    "impact_for",
    "tyc_impact",
    "weather_impact",
    "market_impact",
    "policy_impact",
    "fallback_impact",
]
