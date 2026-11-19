"""按规则引擎 v2 重算当前有效提醒（不经过 AI、不重新匹配）。

用途：M3 迁移工具。旧提醒的 `score_detail` 是 v1 五项加法；本模块用事件、
匹配方式与代表信号重新走 ``impact_for`` + ``resolve_level_v2``，得到 v2 明细。
默认只计算不写库；``apply=True`` 时才更新 `risk_alerts`。

边界：
- 只处理 ``status='current'`` 的提醒；legacy 提醒跳过。
- 不新增/删除提醒、不改匹配、不改事件、不改信号。
- 找不到维度或代表信号时跳过并给出原因，不猜测。
- 强制规则仍按维度当前配置生效；命中时等级由规则决定、impact 记 100。
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.risks.engine.impact import impact_for
from app.risks.engine.registry import load_dimensions
from app.risks.models import RiskAlert, RiskEvent, RiskEventSignal, SupplierEventMatch
from app.risks.scoring import certainty_for_match_types, resolve_level_v2
from app.signals.models import RawSignal


@dataclass(frozen=True)
class RecomputeResult:
    """单条提醒的重算结果；skipped_reason 非空时 new_* 等于旧值。"""

    alert_id: int
    old_level: str
    old_score: int
    new_level: str
    new_score: int
    dimension: str
    impact_source: str
    skipped_reason: str | None = None


def _representative_rows(
    session: Session, limit: int | None
) -> list[tuple[RiskAlert, SupplierEventMatch, RiskEvent, RawSignal]]:
    """每个 current 提醒取一条代表信号（signal_id 最大者），按提醒 id 升序。"""
    stmt = (
        select(RiskAlert, SupplierEventMatch, RiskEvent, RawSignal)
        .join(SupplierEventMatch, SupplierEventMatch.id == RiskAlert.match_id)
        .join(RiskEvent, RiskEvent.id == SupplierEventMatch.event_id)
        .join(RiskEventSignal, RiskEventSignal.event_id == RiskEvent.id)
        .join(RawSignal, RawSignal.id == RiskEventSignal.signal_id)
        .where(RiskAlert.status == "current")
        .order_by(RiskAlert.id, RawSignal.id.desc())
    )
    rows = session.execute(stmt).all()
    representatives: dict[
        int, tuple[RiskAlert, SupplierEventMatch, RiskEvent, RawSignal]
    ] = {}
    for row in rows:
        if limit is not None and len(representatives) >= limit:
            break
        representatives.setdefault(row[0].id, row)
    return list(representatives.values())


def recompute_current_alerts(
    session: Session,
    *,
    apply: bool = False,
    limit: int | None = None,
) -> list[RecomputeResult]:
    """重算当前有效提醒；``apply`` 为真时写回等级、分数与明细。"""
    dimensions = {dimension.key: dimension for dimension in load_dimensions(session)}
    results: list[RecomputeResult] = []

    for alert, match, event, signal in _representative_rows(session, limit):
        raw_dimension = alert.score_detail.get("dimension")
        dimension_key = str(raw_dimension) if raw_dimension is not None else ""
        dimension = dimensions.get(dimension_key)
        if dimension is None:
            results.append(
                RecomputeResult(
                    alert_id=alert.id,
                    old_level=alert.level,
                    old_score=alert.score,
                    new_level=alert.level,
                    new_score=alert.score,
                    dimension=dimension_key or "—",
                    impact_source="—",
                    skipped_reason=f"维度 {dimension_key or '未记录'} 不存在或未启用",
                )
            )
            continue

        facts = event.facts if isinstance(event.facts, dict) else {}
        suggested = facts.get("suggested_severity")
        impact = impact_for(
            dimension.key,
            event_type=event.event_type,
            event_subtype=event.event_subtype,
            raw_data=signal.raw_data if isinstance(signal.raw_data, dict) else None,
            title=signal.title,
            content=signal.content,
            suggested_severity=suggested if isinstance(suggested, str) else None,
        )
        detail: dict[str, object] = {"dimension": dimension.key, "recomputed": True}
        level, score = resolve_level_v2(
            dimension.scoring,
            impact_band=impact.band,
            impact_score=impact.score,
            impact_source=impact.source,
            impact_mechanism=impact.mechanism,
            impact_facts=list(impact.factors),
            certainty=certainty_for_match_types(set(match.match_type.split("+"))),
            match_type=match.match_type,
            event_type=event.event_type,
            event_subtype=event.event_subtype,
            detail=detail,
            llm_severity=suggested if isinstance(suggested, str) else None,
            needs_review=impact.needs_review,
            review_reason=impact.review_reason,
        )
        results.append(
            RecomputeResult(
                alert_id=alert.id,
                old_level=alert.level,
                old_score=alert.score,
                new_level=level,
                new_score=score,
                dimension=dimension.key,
                impact_source=impact.source,
            )
        )
        if apply:
            alert.level = level
            alert.score = score
            alert.score_detail = detail

    if apply:
        session.commit()
    return results
