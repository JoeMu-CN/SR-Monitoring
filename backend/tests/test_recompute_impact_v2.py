"""规则引擎 v2 重算脚本的核心逻辑测试。"""

from __future__ import annotations

from datetime import UTC, datetime

from risk_validity_fixtures import SignalSpec, linked_risk
from sqlalchemy.orm import Session

from app.risks.engine.recompute import recompute_current_alerts

NOW = datetime(2026, 11, 19, 12, tzinfo=UTC)


def _seed(db_session: Session):
    linked = linked_risk(
        db_session,
        (SignalSpec("recompute-1", mode="indefinite"),),
        now_utc=NOW,
    )
    linked.event.event_type = "judicial"
    linked.event.event_subtype = "judicial_case"
    linked.event.facts = {"suggested_severity": "medium"}
    linked.alert.score_detail = {"dimension": "corporate", "rule_version": "rule-v1"}
    linked.alert.level = "P3"
    linked.alert.score = 60
    db_session.flush()
    return linked


def test_dry_run_does_not_write(db_session: Session) -> None:
    linked = _seed(db_session)

    results = recompute_current_alerts(db_session)

    assert len(results) == 1
    result = results[0]
    assert (result.old_level, result.old_score) == ("P3", 60)
    assert (result.new_level, result.new_score) == ("P2", 70)
    assert result.dimension == "corporate"
    assert result.impact_source == "subtype:judicial_case"
    assert result.skipped_reason is None
    # dry-run 不写库
    assert linked.alert.level == "P3"
    assert linked.alert.score == 60


def test_apply_writes_v2_detail(db_session: Session) -> None:
    linked = _seed(db_session)

    results = recompute_current_alerts(db_session, apply=True)

    assert results[0].new_level == "P2"
    assert linked.alert.level == "P2"
    assert linked.alert.score == 70
    assert linked.alert.score_detail["engine"] == "v2"
    assert linked.alert.score_detail["dimension"] == "corporate"
    assert linked.alert.score_detail["impact_level"] == "high"
    assert linked.alert.score_detail["certainty"] == "entity_exact"
    assert linked.alert.score_detail["final_level"] == "P2"


def test_missing_dimension_is_skipped(db_session: Session) -> None:
    linked = _seed(db_session)
    linked.alert.score_detail = {"dimension": "not-a-dimension"}

    results = recompute_current_alerts(db_session, apply=True)

    assert results[0].skipped_reason is not None
    assert linked.alert.level == "P3"
    assert linked.alert.score == 60


def test_limit_caps_processed_rows(db_session: Session) -> None:
    _seed(db_session)

    results = recompute_current_alerts(db_session, limit=0)
    assert results == []
