"""风险事件归并、供应商匹配、评分与提醒处理。"""

import logging
from collections.abc import Callable
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, selectinload

from app.ai.models import AIAnalysisRecord
from app.ai.schemas import MARKET_EVENT_TYPES, SignalAnalysisResult
from app.risks.engine.alert_persistence import AlertValues, upsert_alert
from app.risks.engine.config import (
    COLUMN_COUNTRY,
    COLUMN_CURRENCY,
    COLUMN_ENTITY,
    COLUMN_INDUSTRY,
    COLUMN_LOCATION,
    COLUMN_PRODUCT,
)
from app.risks.engine.event_identity import (
    find_or_create_event,
    persist_event_facts,
    refresh_result_fields,
)
from app.risks.engine.impact import impact_for
from app.risks.engine.matching import (
    MATCH_ORDER,
    MatchCandidate,
    match_countries,
    match_currencies,
    match_entities,
    match_industries,
    match_locations,
    match_products,
)
from app.risks.engine.profile_target import (
    ProfileTarget,
    expire_off_target_alerts,
    resolve_profile_target,
)
from app.risks.engine.registry import RuntimeDimension, load_dimensions
from app.risks.freshness import event_fact_time, event_max_age_days, is_event_stale
from app.risks.models import RiskEventSignal, SupplierEventMatch
from app.risks.schemas import RiskProcessResult
from app.risks.scoring import (
    ScoringSettings,
    certainty_for_match_types,
    load_scoring_settings,
    resolve_level_v2,
)
from app.risks.validity import (
    InactiveRiskSignalError,
    expire_alerts,
    is_raw_signal_effective,
    refresh_event_support,
)
from app.signals.models import DataSource, RawSignal
from app.suppliers.models import Supplier

logger = logging.getLogger(__name__)

MatcherFn = Callable[
    [Session, SignalAnalysisResult, list[Supplier], dict[str, int], dict[int, MatchCandidate]],
    None,
]

MATCHERS: dict[str, MatcherFn] = {
    COLUMN_ENTITY: match_entities,
    COLUMN_LOCATION: match_locations,
    COLUMN_PRODUCT: match_products,
    COLUMN_COUNTRY: match_countries,
    COLUMN_INDUSTRY: match_industries,
    COLUMN_CURRENCY: match_currencies,
}


def match_type(types: set[str]) -> str:
    return "+".join(sorted(types, key=MATCH_ORDER.__getitem__))


def load_suppliers(session: Session) -> list[Supplier]:
    return list(
        session.scalars(
            select(Supplier)
            .where(Supplier.enabled.is_(True))
            .options(
                selectinload(Supplier.aliases),
                selectinload(Supplier.sites),
                selectinload(Supplier.products),
            )
        ).unique()
    )


def _declaring_dimensions(
    dimensions: list[RuntimeDimension], source_code: str
) -> list[RuntimeDimension]:
    """声明该信源 code 的维度（不区分 enabled），保持传入声明顺序。"""
    return [
        dimension
        for dimension in dimensions
        if any(source.code == source_code for source in dimension.config.data_sources)
    ]


def resolve_dimension(
    dimensions: list[RuntimeDimension],
    event_type: str,
    source_code: str | None = None,
) -> RuntimeDimension | None:
    """解析事件接管维度：信源归属优先、事件类型兜底。

    合同（source-first）：
    - source_code 恰好被一个维度声明且该维度 enabled：返回该维度，**不受 AI
      粗事件类型影响**（用于 policy 等不占用事件类型的信源维度）。
    - source_code 被恰好一个维度声明但该维度 disabled：返回 None，**禁止**
      回退到 event_type（否则会错误地把政策信号交给其它维度评分）。
    - source_code 被多个维度重复声明：归属冲突，返回 None 并记 warning，
      交由调用方写入可诊断的复核原因。
    - source_code 未声明（或为 None）：保留旧 event_type 匹配逻辑（含重复
      事件类型时记 warning 并取第一个）。
    """
    if source_code is not None:
        owners = _declaring_dimensions(dimensions, source_code)
        if len(owners) > 1:
            logger.warning(
                "信源 %s 被多个维度重复声明（%s），归属冲突，拒绝接管",
                source_code,
                ", ".join(dimension.key for dimension in owners),
            )
            return None
        if len(owners) == 1:
            owner = owners[0]
            return owner if owner.enabled else None
    matches = [
        dimension
        for dimension in dimensions
        if dimension.enabled and dimension.handles(event_type)
    ]
    if len(matches) > 1:
        logger.warning(
            "事件类型 %s 被多个启用维度声明（%s），取第一个 %s",
            event_type,
            ", ".join(dimension.key for dimension in matches),
            matches[0].key,
        )
    return matches[0] if matches else None


def resolve_dimension_reason(
    dimensions: list[RuntimeDimension],
    event_type: str,
    source_code: str | None,
) -> str:
    """为 resolve_dimension 返回 None 生成准确、可诊断的复核原因。

    区分三种失败：信源归属冲突、信源归属维度已禁用、以及无任何维度接管
    （未声明信源或事件类型无归属）。信源已知时原因中必须出现该 code，避免
    把"归属维度被禁用/冲突"泛化为"无事件类型接管"。
    """
    if source_code is not None:
        owners = _declaring_dimensions(dimensions, source_code)
        if len(owners) > 1:
            return (
                f"信源 {source_code} 被多个维度重复声明"
                f"（{'、'.join(dimension.key for dimension in owners)}），归属冲突"
            )
        if len(owners) == 1:
            return f"信源 {source_code} 的归属维度 {owners[0].key} 已禁用，未接管事件"
    return f"没有启用的维度接管信源 {source_code or '未声明'} / 事件类型 {event_type}"


def match_suppliers(
    session: Session,
    result: SignalAnalysisResult,
    scoring: ScoringSettings | None = None,
) -> list[MatchCandidate]:
    """兼容包装：主体、地点与产品三柱匹配。"""
    resolved_scoring = scoring or load_scoring_settings()
    suppliers = load_suppliers(session)
    matches: dict[int, MatchCandidate] = {}
    match_entities(session, result, suppliers, resolved_scoring.association_scores, matches)
    match_locations(session, result, suppliers, resolved_scoring.association_scores, matches)
    match_products(session, result, suppliers, resolved_scoring.association_scores, matches)
    return [matches[key] for key in sorted(matches)]


def _upsert_match(
    session: Session, event_id: int, candidate: MatchCandidate
) -> SupplierEventMatch:
    match = session.scalar(
        select(SupplierEventMatch).where(
            SupplierEventMatch.supplier_id == candidate.supplier.id,
            SupplierEventMatch.event_id == event_id,
        )
    )
    if match is None:
        match = SupplierEventMatch(
            supplier_id=candidate.supplier.id,
            event_id=event_id,
            match_type=match_type(candidate.match_types),
            score=candidate.association_score,
            reasons=candidate.reasons,
            evidence=candidate.evidence,
        )
        session.add(match)
        session.flush()
        return match
    match.match_type = match_type(set(match.match_type.split("+")) | candidate.match_types)
    match.score = max(match.score, candidate.association_score)
    match.reasons = list(dict.fromkeys([*match.reasons, *candidate.reasons]))
    match.evidence = [
        *match.evidence,
        *(item for item in candidate.evidence if item not in match.evidence),
    ]
    return match


def _matchable_suppliers(
    session: Session, target: ProfileTarget | None
) -> list[Supplier]:
    """画像事件只在目标供应商内匹配；普通事件沿用全清单。"""
    return [target.supplier] if target is not None else load_suppliers(session)


def process_event(
    session: Session,
    signal: RawSignal,
    analysis: AIAnalysisRecord,
    *,
    now_utc: datetime | None = None,
) -> RiskProcessResult:
    """仅以当前有效信号归并事件、匹配、评分并生成提醒。"""
    now = now_utc or datetime.now(UTC)
    if analysis.status != "succeeded" or analysis.result is None:
        raise ValueError("AI 分析尚未成功")
    if not is_raw_signal_effective(signal, now_utc=now):
        raise InactiveRiskSignalError(signal.id, str(signal.validity_state))
    result = SignalAnalysisResult.model_validate(analysis.result)
    # 画像报告：服务端确定性注入主体、稳定身份与唯一目标供应商（其余信号原样通过）。
    result, profile_target = resolve_profile_target(session, signal, result)
    identity_override = (
        profile_target.identity_override if profile_target is not None else None
    )
    event, event_created = find_or_create_event(
        session, result, identity_override=identity_override
    )
    # 行情同一 episode 的后续交易日再次触发：复用同一事件行，但把快照刷新成当日
    # 口径（summary / severity / facts / 有效期坐标），dedup_key 不动——否则事件
    # 会永远停在首日口径，而提醒已按当日严重性计分，两者长期互相矛盾。
    # 画像路径由 find_or_create_event 内部按 identity_override 刷新；普通事件
    # 保持既有语义：同键复用不重写首次快照。
    if (
        not event_created
        and identity_override is None
        and result.event_type in MARKET_EVENT_TYPES
    ):
        refresh_result_fields(event, result)
    # 画像路径侧表随当前周快照精确替换；普通事件保持既有增量补齐语义。
    persist_event_facts(
        session, event, result, replace=identity_override is not None
    )
    linked_id = session.scalar(
        insert(RiskEventSignal)
        .values(event_id=event.id, signal_id=signal.id)
        .on_conflict_do_nothing(
            index_elements=[RiskEventSignal.event_id, RiskEventSignal.signal_id]
        )
        .returning(RiskEventSignal.signal_id)
    )
    support = refresh_event_support(session, event, now_utc=now)
    source = session.get(DataSource, signal.source_id)
    assert source is not None
    dimensions = load_dimensions(session)
    dimension = resolve_dimension(
        dimensions, result.event_type, source_code=source.code
    )
    if dimension is None:
        analysis.needs_review = True
        reason = resolve_dimension_reason(dimensions, result.event_type, source.code)
        analysis.review_reason = "；".join(
            item for item in (analysis.review_reason, reason) if item
        )

    # 历史事件过滤：事件与信号关联、有效期快照、分析记录全部保留可审计，
    # 但不再创建供应商匹配与当前提醒，避免重新采集的旧闻变成新告警。
    if is_event_stale(event, now_utc=now):
        logger.info(
            "历史事件跳过匹配与告警：event_id=%s event_type=%s fact_time=%s max_age_days=%s",
            event.id,
            event.event_type,
            event_fact_time(event),
            event_max_age_days(event.event_type),
        )
        expire_alerts(session, now_utc=now)
        session.commit()
        return RiskProcessResult(
            signal_id=signal.id,
            event_id=event.id,
            event_created=event_created,
            signal_linked=linked_id is not None,
            alert_ids=[],
        )

    alert_ids: list[int] = []
    if dimension is not None:
        scoring = dimension.scoring
        matches: dict[int, MatchCandidate] = {}
        suppliers = _matchable_suppliers(session, profile_target)
        for column in dimension.config.match_columns:
            matcher = MATCHERS.get(column)
            if matcher is not None:
                matcher(session, result, suppliers, scoring.association_scores, matches)
        # 画像事件：非目标供应商的历史 current 提醒收敛为 expired，原评分与 match 保留。
        if profile_target is not None:
            expire_off_target_alerts(
                session,
                event.id,
                profile_target.supplier.id,
                now_utc=now,
            )
        for candidate in (matches[key] for key in sorted(matches)):
            match = _upsert_match(session, event.id, candidate)
            # v2 唯一评分链：确定性 impact → certainty 上限 → 强制规则。
            # LLM 的 suggested_severity 只作为审计字段，不参与定档。
            impact = impact_for(
                dimension.key,
                event_type=event.event_type,
                event_subtype=result.event_subtype,
                raw_data=signal.raw_data,
                title=signal.title,
                content=signal.content,
                suggested_severity=result.suggested_severity,
            )
            score_detail: dict[str, object] = {"dimension": dimension.key}
            level, score = resolve_level_v2(
                scoring,
                impact_band=impact.band,
                impact_score=impact.score,
                impact_source=impact.source,
                impact_mechanism=impact.mechanism,
                impact_facts=list(impact.factors),
                certainty=certainty_for_match_types(set(match.match_type.split("+"))),
                match_type=match.match_type,
                event_type=event.event_type,
                event_subtype=result.event_subtype,
                detail=score_detail,
                llm_severity=result.suggested_severity,
                needs_review=impact.needs_review,
                review_reason=impact.review_reason,
            )
            if impact.needs_review:
                analysis.needs_review = True
                analysis.review_reason = "；".join(
                    item
                    for item in (analysis.review_reason, impact.review_reason)
                    if item
                )
            alert = upsert_alert(
                session,
                match,
                AlertValues(
                    level=level,
                    score=score,
                    score_detail=score_detail,
                    expires_at=support.expires_at,
                    now_utc=now,
                ),
            )
            alert_ids.append(alert.id)
        if not alert_ids:
            analysis.needs_review = True
            reason = "AI 分析成功但未匹配到供应商，未生成风险提醒"
            analysis.review_reason = "；".join(
                item for item in (analysis.review_reason, reason) if item
            )
    expire_alerts(session, now_utc=now)
    session.commit()
    return RiskProcessResult(
        signal_id=signal.id,
        event_id=event.id,
        event_created=event_created,
        signal_linked=linked_id is not None,
        alert_ids=alert_ids,
    )
