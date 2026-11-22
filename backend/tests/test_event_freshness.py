"""事件新鲜度分档与事实时间判定（单元测试，不触库）。"""

from datetime import UTC, datetime, timedelta

import pytest

from app.risks.freshness import (
    DEFAULT_MAX_AGE_DAYS,
    EVENT_MAX_AGE_DAYS_BY_TYPE,
    event_fact_time,
    event_max_age_days,
    is_event_stale,
)
from app.risks.models import RiskEvent

NOW = datetime(2026, 11, 22, 12, 0, tzinfo=UTC)


def _event(
    event_type: str = "weather",
    *,
    start_at: datetime | None = None,
    end_at: datetime | None = None,
) -> RiskEvent:
    return RiskEvent(
        dedup_key=f"freshness-{event_type}-{start_at}-{end_at}",
        event_type=event_type,
        severity="high",
        summary="测试事件",
        start_at=start_at,
        end_at=end_at,
        confidence=0.9,
        facts={},
    )


def test_max_age_table_matches_agreed_defaults() -> None:
    assert EVENT_MAX_AGE_DAYS_BY_TYPE == {
        "weather": 7,
        "earthquake": 30,
        "judicial": 365,
        "sanction": 365,
        "compliance": 365,
        "corporate": 180,
        "policy": 180,
    }
    assert DEFAULT_MAX_AGE_DAYS == 365


@pytest.mark.parametrize("event_type", ["unknown-type", "", "  "])
def test_unknown_event_type_falls_back_to_default(event_type: str) -> None:
    assert event_max_age_days(event_type) == DEFAULT_MAX_AGE_DAYS


@pytest.mark.parametrize(
    ("event_type", "days", "expected_stale"),
    [
        # 天气 7 天阈值：6 天新鲜、8 天历史。
        ("weather", 6, False),
        ("weather", 8, True),
        # 司法 365 天阈值。
        ("judicial", 364, False),
        ("judicial", 366, True),
        # 供应商主体 180 天阈值。
        ("corporate", 179, False),
        ("corporate", 181, True),
        # 未知类型按默认 365 天阈值。
        ("mystery", 364, False),
        ("mystery", 366, True),
    ],
)
def test_is_event_stale_by_type_boundary(
    event_type: str, days: int, expected_stale: bool
) -> None:
    fact_time = NOW - timedelta(days=days)
    event = _event(event_type, start_at=fact_time, end_at=fact_time)

    assert is_event_stale(event, now_utc=NOW) is expected_stale


def test_end_at_wins_over_older_start_at() -> None:
    """持续事件按结束时间计算：start 很久以前、end 很近时不判历史。"""
    event = _event(
        "judicial",
        start_at=NOW - timedelta(days=400),
        end_at=NOW - timedelta(days=1),
    )

    assert event_fact_time(event) == NOW - timedelta(days=1)
    assert is_event_stale(event, now_utc=NOW) is False


def test_start_at_is_used_when_end_at_missing() -> None:
    event = _event("weather", start_at=NOW - timedelta(days=9), end_at=None)

    assert event_fact_time(event) == NOW - timedelta(days=9)
    assert is_event_stale(event, now_utc=NOW) is True


def test_without_any_fact_time_is_not_stale() -> None:
    """无 start_at / end_at 时无法判断，保守放行。"""
    event = _event("weather", start_at=None, end_at=None)

    assert event_fact_time(event) is None
    assert is_event_stale(event, now_utc=NOW) is False


def test_future_fact_time_is_not_stale() -> None:
    """未来时间属于来源时间异常，不按历史事件丢弃。"""
    event = _event("weather", start_at=NOW + timedelta(days=3), end_at=None)

    assert is_event_stale(event, now_utc=NOW) is False
