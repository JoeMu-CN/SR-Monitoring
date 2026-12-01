from collections.abc import Generator
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.balance import fetch_provider_balance, reset_balance_cache
from app.ai.models import AIAnalysisRecord
from app.ai.usage import build_llm_usage, shanghai_day_start
from app.config import AISettings
from app.signals.models import DataSource, RawSignal


@pytest.fixture(autouse=True)
def _clear_balance_cache() -> Generator[None]:
    reset_balance_cache()
    yield
    reset_balance_cache()


def _settings(**overrides: object) -> AISettings:
    values: dict[str, object] = {
        "provider": "openai-compatible",
        "base_url": "https://api.deepseek.com",
        "model": "deepseek-v4-flash",
        "api_key": "test-key",
        "timeout_seconds": 5.0,
        "max_retries": 0,
    }
    values.update(overrides)
    return AISettings(**values)  # type: ignore[arg-type]


def _signal(session: Session) -> RawSignal:
    source = session.scalar(select(DataSource).where(DataSource.code == "manual-json"))
    assert source is not None
    signal = RawSignal(
        source_id=source.id,
        title="余额与用量测试信号",
        content="正文",
        fingerprint="usage-fp",
        dedup_key="usage-dk",
        raw_data={},
    )
    session.add(signal)
    session.flush()
    return signal


def test_shanghai_day_start_uses_local_midnight() -> None:
    assert shanghai_day_start(datetime(2026, 11, 30, 16, 30, tzinfo=UTC)) == datetime(
        2026, 11, 30, 16, 0, tzinfo=UTC
    )


def test_build_llm_usage_excludes_deterministic_records(db_session: Session) -> None:
    signal = _signal(db_session)
    now = datetime(2026, 12, 1, 2, 0, tzinfo=UTC)  # 上海 12-01 10:00
    db_session.add_all(
        [
            AIAnalysisRecord(
                signal_id=signal.id,
                provider="openai-compatible",
                model="deepseek-v4-flash",
                prompt_version="v1",
                status="succeeded",
                started_at=now - timedelta(hours=1),
            ),
            AIAnalysisRecord(
                signal_id=signal.id,
                provider="openai-compatible",
                model="deepseek-v4-flash",
                prompt_version="v1",
                status="failed",
                started_at=now - timedelta(days=2),
            ),
            AIAnalysisRecord(
                signal_id=signal.id,
                provider="deterministic-filter",
                model="relevance-v1",
                prompt_version="v1",
                status="succeeded",
                started_at=now - timedelta(minutes=5),
            ),
        ]
    )
    db_session.flush()

    snapshot = build_llm_usage(db_session, now_utc=now)

    assert (snapshot.calls.today, snapshot.calls.today_succeeded) == (1, 1)
    assert (snapshot.calls.total, snapshot.calls.total_succeeded) == (2, 1)
    assert snapshot.tokens.scope == "research_only"


def test_balance_parses_and_caches_for_a_minute() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(
            200,
            json={
                "is_available": True,
                "balance_infos": [
                    {
                        "currency": "CNY",
                        "total_balance": "12.34",
                        "granted_balance": "1.00",
                        "topped_up_balance": "11.34",
                    }
                ],
            },
        )

    transport = httpx.MockTransport(handler)
    balance, error = fetch_provider_balance(_settings(), transport=transport)

    assert error is None
    assert balance is not None
    assert balance.currency == "CNY"
    assert balance.total_balance == "12.34"
    assert balance.granted_balance == "1.00"
    assert requests[0].headers["Authorization"] == "Bearer test-key"
    assert requests[0].url.path == "/user/balance"

    cached, cached_error = fetch_provider_balance(_settings(), transport=transport)
    assert (cached, cached_error) == (balance, None)
    assert len(requests) == 1


def test_balance_failure_degrades_without_raising() -> None:
    transport = httpx.MockTransport(lambda _request: httpx.Response(503))

    balance, error = fetch_provider_balance(_settings(), transport=transport)

    assert balance is None
    assert error is not None and "HTTP 503" in error


def test_balance_skips_non_deepseek_providers() -> None:
    balance, error = fetch_provider_balance(
        _settings(provider="fake", base_url="", api_key="")
    )

    assert balance is None
    assert error


def test_usage_endpoint_returns_balance_and_counts(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fake_balance(_settings: AISettings) -> tuple[None, str]:
        return None, "余额暂不可用"

    monkeypatch.setattr("app.ai.router.fetch_provider_balance", fake_balance)

    response = client.get("/api/v1/ai/usage")

    assert response.status_code == 200
    body = response.json()
    assert body["balance"] is None
    assert body["balance_error"] == "余额暂不可用"
    assert body["calls"]["total"] >= 0
    assert body["tokens"]["scope"] == "research_only"
    assert body["as_of"]
