"""行情监控 LLM 解读：只读视图、幂等生成、冷却与幻觉护栏。

锁定的行为契约（每条都对应一种静默失效）：
1. **GET 永不触发模型**：模块关闭时只回 ``enabled=false`` 与全 ``pending`` 条目，
   不写库、不消耗额度。
2. **生成幂等**：指纹未变时二次 POST 不再调用 Provider，``stale_codes`` 变空。
3. **指纹变化才算 stale**：插入新读数后先由 GET 暴露 stale，再由 POST 触发第二次
   调用（测试把最小间隔置 0，避免冷却掩盖幂等逻辑）。
4. **模型故障落 failed 而不抛 HTTP**：error 截断到 2000，页面可继续展示缓存。
5. **服务端百分数护栏**：报告里出现输入中不存在的百分数时该条判 failed，且
   ready 文本不落库。
6. **suggestions 确定性收敛**：去空、去重、截断到 3 条，而不是整条报告作废。
7. **``pending`` 只存在于响应**：GET 后库里仍无解读行。
"""

from __future__ import annotations

from collections.abc import Callable, Generator
from datetime import UTC, datetime, timedelta
from typing import Final

import pytest
from fastapi.testclient import TestClient
from pytest import MonkeyPatch
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai.market_insight_providers import FakeMarketInsightProvider
from app.ai.providers import AIProviderError
from app.auth.permissions import PERM_SUPPLIER_VIEW, ROLE_PERMISSIONS
from app.market import insight_service
from app.market.config_store import invalidate_market_config_cache
from app.market.insight_models import MarketInsight
from app.market.insight_schemas import (
    MARKET_INSIGHT_PROMPT_VERSION,
    MarketInsightInput,
    MarketInsightOutput,
    MarketInsightOutputItem,
)
from app.market.registry import FUTURES_SOURCE_CODE
from app.signals.models import DataSource, RawSignal

BASE: Final = "/api/v1/market"
INSIGHTS_URL: Final = f"{BASE}/insights"
GENERATE_URL: Final = f"{BASE}/insights/generate"
CU_CODE: Final = "fut-CU"
CU_SYMBOL: Final = "nf_CU0"

ITEM_KEYS: Final = {
    "code",
    "label",
    "status",
    "report_zh",
    "suggestions",
    "generated_at",
    "error",
}
RESPONSE_KEYS: Final = {
    "enabled",
    "provider",
    "model",
    "prompt_version",
    "generated_at",
    "stale_codes",
    "items",
}


# ---- 隔离与注入 ------------------------------------------------------


@pytest.fixture(autouse=True)
def _isolated_insight_state() -> Generator[None]:
    """模块级配置缓存与当日调用计数都必须在用例前后清空。"""
    invalidate_market_config_cache()
    insight_service._CALL_LOG.clear()
    yield
    insight_service._CALL_LOG.clear()
    invalidate_market_config_cache()


def _configure(
    monkeypatch: MonkeyPatch,
    *,
    enabled: bool = True,
    interval_minutes: int = 0,
    max_calls: int = 48,
) -> None:
    """覆盖服务读取的模块级配置；``interval_minutes=0`` 关闭冷却以便测幂等。"""
    monkeypatch.setattr(insight_service, "MARKET_INSIGHT_ENABLED", enabled)
    monkeypatch.setattr(
        insight_service, "MARKET_INSIGHT_MIN_INTERVAL_MINUTES", interval_minutes
    )
    monkeypatch.setattr(
        insight_service, "MARKET_INSIGHT_MAX_CALLS_PER_DAY", max_calls
    )


class CountingProvider:
    """真实 Fake + 调用计数，用于断言幂等。"""

    provider_name = "fake"
    model = "counting-v1"

    def __init__(self) -> None:
        self.calls = 0

    async def generate_market_insights(
        self, value: MarketInsightInput
    ) -> MarketInsightOutput:
        self.calls += 1
        return await FakeMarketInsightProvider().generate_market_insights(value)


def _use_provider(
    monkeypatch: MonkeyPatch, provider: object
) -> None:
    monkeypatch.setattr(
        insight_service, "build_market_insight_provider", lambda _settings: provider
    )


# ---- 数据构造 --------------------------------------------------------


def _source(session: Session) -> DataSource:
    source = session.scalar(
        select(DataSource).where(DataSource.code == FUTURES_SOURCE_CODE)
    )
    if source is None:
        source = DataSource(
            code=FUTURES_SOURCE_CODE,
            name="期货行情（测试）",
            source_type="api",
            credibility=90,
            enabled=True,
            adapter_status="builtin",
            adapter_version=0,
            auth_type="none",
            login_config={},
            adapter_config={},
        )
        session.add(source)
        session.flush()
    return source


def _observation(
    session: Session,
    source: DataSource,
    *,
    index: int,
    value: float,
    change_pct: float | None,
    days_ago: int,
) -> RawSignal:
    collected = datetime.now(UTC) - timedelta(days=days_ago)
    extra: dict[str, object] = {"symbol": CU_SYMBOL, "last_price": value}
    if change_pct is not None:
        extra["change_pct"] = change_pct
    signal = RawSignal(
        source_id=source.id,
        external_id=f"insight-obs-{index}",
        dedup_key=f"insight-obs-{index}",
        title=f"沪铜主力 日行情 {index}",
        content=f"沪铜主力 nf_CU0 收盘 {value}",
        published_at=collected,
        collected_at=collected,
        fingerprint=f"insight-obs-fp-{index}",
        raw_data={"title": f"沪铜主力 日行情 {index}", "source_extra": extra},
    )
    session.add(signal)
    session.flush()
    return signal


def _seed_cu_series(session: Session) -> DataSource:
    """三个观察点：100 → 103 → 106，累计 +6%，单日最大 1.2%。"""
    source = _source(session)
    _observation(session, source, index=0, value=100.0, change_pct=0.5, days_ago=3)
    _observation(session, source, index=1, value=103.0, change_pct=1.2, days_ago=2)
    _observation(session, source, index=2, value=106.0, change_pct=-0.8, days_ago=1)
    return source


# ---- HTTP 辅助 -------------------------------------------------------


def _get(client: TestClient) -> dict[str, object]:
    response = client.get(INSIGHTS_URL)
    assert response.status_code == 200, response.text
    return response.json()  # type: ignore[no-any-return]


def _post(client: TestClient) -> dict[str, object]:
    response = client.post(GENERATE_URL)
    assert response.status_code == 200, response.text
    return response.json()  # type: ignore[no-any-return]


def _item(body: dict[str, object], code: str = CU_CODE) -> dict[str, object]:
    items = body["items"]
    assert isinstance(items, list)
    for entry in items:  # type: ignore[union-attr]
        if entry["code"] == code:
            return entry  # type: ignore[no-any-return]
    raise AssertionError(f"响应缺少指标 {code}")


def _count_rows(session: Session) -> int:
    session.expire_all()
    value = session.scalar(select(func.count()).select_from(MarketInsight))
    return int(value or 0)


# ---- 用例 ------------------------------------------------------------


def test_get_only_reports_pending_when_disabled(
    client: TestClient, db_session: Session, monkeypatch: MonkeyPatch
) -> None:
    # Given：模块关闭且库里没有任何解读行
    _configure(monkeypatch, enabled=False)
    _seed_cu_series(db_session)

    # When：只读 GET
    body = _get(client)

    # Then：不触发、不落库；所有条目 pending，CU 计入 stale
    assert set(body) == RESPONSE_KEYS
    assert body["enabled"] is False
    assert body["prompt_version"] == MARKET_INSIGHT_PROMPT_VERSION
    assert body["generated_at"] is None
    assert CU_CODE in body["stale_codes"]
    items = body["items"]
    assert isinstance(items, list)
    assert {entry["status"] for entry in items} == {"pending"}  # type: ignore[union-attr]
    assert set(_item(body)) == ITEM_KEYS
    assert _item(body)["report_zh"] is None
    assert _item(body)["suggestions"] == []
    assert _count_rows(db_session) == 0


def test_fake_provider_generates_ready_rows(
    client: TestClient, db_session: Session, monkeypatch: MonkeyPatch
) -> None:
    # Given：启用模块 + 离线确定性 Provider
    _configure(monkeypatch)
    _use_provider(monkeypatch, FakeMarketInsightProvider())
    _seed_cu_series(db_session)

    # When：一次生成
    body = _post(client)

    # Then：所有启用指标落 ready，CU 有报告与 1-3 条建议，stale 清空
    assert body["enabled"] is True
    assert body["stale_codes"] == []
    assert body["generated_at"] is not None
    item = _item(body)
    assert item["status"] == "ready"
    assert isinstance(item["report_zh"], str) and item["report_zh"]
    suggestions = item["suggestions"]
    assert isinstance(suggestions, list)
    assert 1 <= len(suggestions) <= 3
    assert item["error"] is None

    db_session.expire_all()
    row = db_session.scalar(
        select(MarketInsight).where(MarketInsight.indicator_code == CU_CODE)
    )
    assert row is not None
    assert row.status == "ready"
    assert row.prompt_version == MARKET_INSIGHT_PROMPT_VERSION
    assert row.report_zh == item["report_zh"]
    assert row.input_fingerprint
    # 每个启用指标一行（覆盖写，不按事件累积）
    assert _count_rows(db_session) == len(body["items"])  # type: ignore[arg-type]


def test_second_generate_with_same_fingerprint_skips_provider(
    client: TestClient, db_session: Session, monkeypatch: MonkeyPatch
) -> None:
    # Given：计数 Provider + 关闭冷却，避免冷却掩盖幂等语义
    _configure(monkeypatch, interval_minutes=0)
    provider = CountingProvider()
    _use_provider(monkeypatch, provider)
    _seed_cu_series(db_session)

    # When：连续两次 POST
    first = _post(client)
    second = _post(client)

    # Then：只调用一次，第二次直接返回缓存
    assert provider.calls == 1
    assert first["stale_codes"] == []
    assert second["stale_codes"] == []
    assert _item(second)["status"] == "ready"


def test_new_reading_makes_indicator_stale_and_triggers_second_call(
    client: TestClient, db_session: Session, monkeypatch: MonkeyPatch
) -> None:
    # Given：已生成一轮，随后插入一条新读数
    _configure(monkeypatch, interval_minutes=0)
    provider = CountingProvider()
    _use_provider(monkeypatch, provider)
    source = _seed_cu_series(db_session)
    _post(client)
    assert provider.calls == 1

    _observation(
        db_session, source, index=3, value=108.0, change_pct=0.9, days_ago=0
    )

    # When：先 GET 观察 stale，再 POST 重新生成
    stale_view = _get(client)
    assert CU_CODE in stale_view["stale_codes"]
    assert _item(stale_view)["status"] == "ready"  # 旧解读仍可展示
    refreshed = _post(client)

    # Then：触发第二次调用，指纹更新后 stale 清空
    assert provider.calls == 2
    assert refreshed["stale_codes"] == []
    assert _item(refreshed)["generated_at"] is not None


def test_provider_failure_is_persisted_without_http_error(
    client: TestClient, db_session: Session, monkeypatch: MonkeyPatch
) -> None:
    # Given：始终失败的 Provider，错误信息远超 2000 字
    _configure(monkeypatch, interval_minutes=0)

    class FailingProvider:
        provider_name = "fake"
        model = "failing-v1"

        async def generate_market_insights(
            self, value: MarketInsightInput
        ) -> MarketInsightOutput:
            del value
            raise AIProviderError("模型不可用：" + "x" * 3000)

    _use_provider(monkeypatch, FailingProvider())
    _seed_cu_series(db_session)

    # When：生成
    body = _post(client)

    # Then：200 + failed + error 截断，旧文本清空
    item = _item(body)
    assert item["status"] == "failed"
    assert item["report_zh"] is None
    error = item["error"]
    assert isinstance(error, str)
    assert error.startswith("模型不可用：")
    assert len(error) == 2000

    db_session.expire_all()
    row = db_session.scalar(
        select(MarketInsight).where(MarketInsight.indicator_code == CU_CODE)
    )
    assert row is not None
    assert row.status == "failed"
    assert row.report_zh is None
    assert row.generated_at is not None


def test_hallucinated_percentage_fails_only_that_item(
    client: TestClient, db_session: Session, monkeypatch: MonkeyPatch
) -> None:
    # Given：Provider 在报告里编造一个输入中不存在的百分数
    _configure(monkeypatch, interval_minutes=0)

    class HallucinatingProvider:
        provider_name = "fake"
        model = "hallucinating-v1"

        async def generate_market_insights(
            self, value: MarketInsightInput
        ) -> MarketInsightOutput:
            output = await FakeMarketInsightProvider().generate_market_insights(value)
            for item in output.items:
                if item.code == CU_CODE:
                    item.report_zh = "沪铜主力较基期累计上涨 99.99%。"
            return output

    _use_provider(monkeypatch, HallucinatingProvider())
    _seed_cu_series(db_session)

    # When：生成
    body = _post(client)

    # Then：该条 failed 且 ready 文本不落库；其他指标不受影响
    item = _item(body)
    assert item["status"] == "failed"
    assert item["error"] == "报告包含输入数据中不存在的百分数"
    assert item["report_zh"] is None

    db_session.expire_all()
    row = db_session.scalar(
        select(MarketInsight).where(MarketInsight.indicator_code == CU_CODE)
    )
    assert row is not None
    assert row.status == "failed"
    assert row.report_zh is None
    assert row.suggestions == []
    others = db_session.scalars(
        select(MarketInsight).where(MarketInsight.indicator_code != CU_CODE)
    ).all()
    assert others and all(other.status == "ready" for other in others)


def test_suggestions_are_deduped_and_truncated(
    client: TestClient, db_session: Session, monkeypatch: MonkeyPatch
) -> None:
    # Given：Provider 返回 6 条（含空串与重复）
    _configure(monkeypatch, interval_minutes=0)

    class NoisySuggestionsProvider:
        provider_name = "fake"
        model = "noisy-v1"

        async def generate_market_insights(
            self, value: MarketInsightInput
        ) -> MarketInsightOutput:
            return MarketInsightOutput(
                items=[
                    MarketInsightOutputItem(
                        code=item.code,
                        report_zh=f"{item.label}读数平稳，暂无异常。",
                        suggestions=[
                            "核对成本敞口",
                            "  ",
                            "核对成本敞口",
                            "锁价评估",
                            "继续观察",
                            "备选供应",
                        ],
                    )
                    for item in value.items
                ]
            )

    _use_provider(monkeypatch, NoisySuggestionsProvider())
    _seed_cu_series(db_session)

    # When：生成
    body = _post(client)

    # Then：去空去重后按出现顺序截断到 3 条
    item = _item(body)
    assert item["status"] == "ready"
    assert item["suggestions"] == ["核对成本敞口", "锁价评估", "继续观察"]

    db_session.expire_all()
    row = db_session.scalar(
        select(MarketInsight).where(MarketInsight.indicator_code == CU_CODE)
    )
    assert row is not None
    assert row.suggestions == ["核对成本敞口", "锁价评估", "继续观察"]


def test_permission_required(
    client: TestClient,
    auth_as: Callable[[str, str], object],
    monkeypatch: MonkeyPatch,
) -> None:
    # Given：viewer 角色被收回 risk_view（users.role 受 CHECK 约束，不能造假角色）
    monkeypatch.setitem(ROLE_PERMISSIONS, "viewer", {PERM_SUPPLIER_VIEW})
    auth_as("viewer", "viewer-market-insight")

    # Then：读与生成都 403
    assert client.get(INSIGHTS_URL).status_code == 403
    assert client.post(GENERATE_URL).status_code == 403
