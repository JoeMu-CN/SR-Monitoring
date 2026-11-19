"""规则工作台的不落库事件评估。"""

from sqlalchemy.orm import Session

from app.ai.schemas import SignalAnalysisResult
from app.risks.engine.impact import ImpactEvidence
from app.risks.engine.matching import MatchCandidate
from app.risks.engine.processing import (
    MATCHERS,
    load_suppliers,
    match_type,
    resolve_dimension,
    resolve_dimension_reason,
)
from app.risks.engine.registry import RuntimeDimension, load_dimensions
from app.risks.scoring import (
    IMPACT_LEVEL,
    certainty_for_match_types,
    resolve_level_v2,
)


def evaluate_event(
    session: Session,
    result: SignalAnalysisResult,
    *,
    credibility: int = 80,
    has_published_at: bool = True,
    source_code: str | None = None,
) -> dict[str, object]:
    """按当前维度配置执行匹配与评分，但不落库。

    可选 ``source_code`` 复用与真实处理链相同的信源优先路由：提供时按信源
    归属优先判定接管维度；不提供时保持旧的事件类型匹配语义。
    """
    dimensions = load_dimensions(session)
    dimension = resolve_dimension(
        dimensions, result.event_type, source_code=source_code
    )
    if dimension is None and source_code is not None:
        return {
            "dimension": None,
            "message": resolve_dimension_reason(
                dimensions, result.event_type, source_code
            ),
            "candidates": [],
        }
    return evaluate_event_with_dimension(
        session,
        dimension,
        result,
        credibility=credibility,
        has_published_at=has_published_at,
    )


def evaluate_event_with_dimension(
    session: Session,
    dimension: RuntimeDimension | None,
    result: SignalAnalysisResult,
    *,
    credibility: int = 80,
    has_published_at: bool = True,
) -> dict[str, object]:
    """按预构造的运行时维度执行匹配与评分，但不落库。

    草稿预览（/test 携带 draft_config/global_config）与实时评估共用本入口，
    评分链路完全复用 compute_score/resolve_level（base → LLM 采纳 → 上限 →
    强制规则），不存在第二份公式；沙箱事件没有 LLM 建议时行为与旧链一致。
    """
    if dimension is None:
        return {
            "dimension": None,
            "message": f"没有启用的维度接管事件类型 {result.event_type}",
            "candidates": [],
        }
    scoring = dimension.scoring
    suppliers = load_suppliers(session)
    matches: dict[int, MatchCandidate] = {}
    for column in dimension.config.match_columns:
        matcher = MATCHERS.get(column)
        if matcher is not None:
            matcher(session, result, suppliers, scoring.association_scores, matches)

    candidates: list[dict[str, object]] = []
    for candidate in (matches[key] for key in sorted(matches)):
        candidate_match_type = match_type(candidate.match_types)
        # 沙箱没有原始信号上下文：直接用样例 severity 作为 impact 档位，
        # 保证预览可重复、可解释；真实处理链仍由信源结构化事实定档。
        band = (
            result.suggested_severity
            if result.suggested_severity in IMPACT_LEVEL
            else "medium"
        )
        impact = ImpactEvidence(
            mechanism="沙箱模拟",
            band=band,
            score=scoring.impact_scores.get(band, 50),
            factors=("sandbox",),
            source="sandbox:severity",
        )
        score_detail: dict[str, object] = {"dimension": dimension.key}
        level, score = resolve_level_v2(
            scoring,
            impact_band=impact.band,
            impact_score=impact.score,
            impact_source=impact.source,
            impact_mechanism=impact.mechanism,
            impact_facts=list(impact.factors),
            certainty=certainty_for_match_types(candidate.match_types),
            match_type=candidate_match_type,
            event_type=result.event_type,
            event_subtype=result.event_subtype,
            detail=score_detail,
            llm_severity=result.suggested_severity,
            needs_review=impact.needs_review,
            review_reason=impact.review_reason,
        )
        candidates.append(
            {
                "supplier_id": candidate.supplier.id,
                "supplier_name": candidate.supplier.legal_name,
                "match_type": candidate_match_type,
                "association_score": candidate.association_score,
                "reasons": candidate.reasons,
                "score": score,
                "level": level,
                "score_detail": score_detail,
            }
        )

    def sort_key(item: dict[str, object]) -> tuple[int, str]:
        score = item["score"]
        return (-(score if isinstance(score, int) else 0), str(item["supplier_name"]))

    candidates.sort(key=sort_key)
    return {
        "dimension": {
            "key": dimension.key,
            "label": dimension.config.label,
            "match_columns": list(dimension.config.match_columns),
        },
        "candidates": candidates,
    }
