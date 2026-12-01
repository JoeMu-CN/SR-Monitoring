import json
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from pytest import MonkeyPatch
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.ai import service as ai_service
from app.ai.models import AIAnalysisRecord
from app.ai.schemas import SignalAnalysisResult
from app.risks.engine.processing import match_type
from app.risks.models import (
    EventEntity,
    EventLocation,
    RiskAlert,
    RiskEvent,
    RiskEventSignal,
    SupplierEventMatch,
)
from app.risks.router import _resolve_valid_from
from app.signals.models import RawSignal


class StaticProvider:
    provider_name = "static-test"
    model = "static-v1"

    def __init__(self, result: SignalAnalysisResult | None = None) -> None:
        self.calls = 0
        # 事件事实时间取相对当前时间：新鲜度过滤按真实时钟分档，固定历史日期会
        # 让天气等短阈值事件被判为历史事件而不再生成提醒。
        now = datetime.now(UTC)
        self.result = result or SignalAnalysisResult(
            event_type="weather",
            event_subtype="weather_alert",
            suggested_severity="high",
            organizations=[{"name": "测试供应商有限公司", "aliases": []}],
            locations=[{"name": "上海市", "country_code": "CN", "city": "上海市"}],
            affected_activities=["production", "logistics"],
            affected_products=[],
            start_at=(now - timedelta(days=1)).isoformat(),
            end_at=now.isoformat(),
            summary_zh="台风影响上海地区生产和物流",
            evidence_sentences=["受台风影响，上海地区部分生产和物流活动暂停。"],
            confidence=0.9,
        )

    async def analyze_signal(self, _value: object) -> SignalAnalysisResult:
        self.calls += 1
        return self.result


def create_supplier(client: TestClient) -> None:
    response = client.post(
        "/api/v1/suppliers",
        json={
            "supplier_code": "D5-TEST",
            "legal_name": "测试供应商有限公司",
            "country_code": "CN",
            "registry_no": "91310000D5TEST001",
            "aliases": [],
            "sites": [
                {
                    "site_name": "上海工厂",
                    "country_code": "CN",
                    "region": "上海市",
                    "city": "上海市",
                    "district": "浦东新区",
                    "address": "上海市浦东新区测试路1号",
                    "latitude": 31.2304,
                    "longitude": 121.4737,
                }
            ],
            "products": [],
        },
    )
    assert response.status_code == 201


def create_rich_supplier(client: TestClient, *, district: str = "浦东新区") -> None:
    response = client.post(
        "/api/v1/suppliers",
        json={
            "supplier_code": "D6-TEST",
            "legal_name": "德六精密制造有限公司",
            "country_code": "CN",
            "registry_no": "91310000D6TEST001",
            "aliases": [{"alias": "D6 Precision", "language": "en"}],
            "sites": [
                {
                    "site_name": "上海工厂",
                    "country_code": "CN",
                    "region": "上海市",
                    "city": "上海市",
                    "district": district,
                    "address": "上海市浦东新区测试路1号",
                    "latitude": 31.2304,
                    "longitude": 121.4737,
                }
            ],
            "products": [
                {
                    "name": "精密零部件",
                    "keywords": ["轴承", "精密加工"],
                }
            ],
        },
    )
    assert response.status_code == 201


def import_signals(client: TestClient) -> None:
    document = {
        "version": "1.0",
        "signals": [
            {
                "external_id": "D5-SIGNAL-001",
                "title": "台风生产影响公告",
                "content": "受台风影响，测试供应商有限公司生产和物流活动暂停。",
                "url": "https://example.com/d5/001",
                "published_at": "2026-08-11T08:00:00+08:00",
            },
            {
                "external_id": "D5-SIGNAL-002",
                "title": "台风公告转载",
                "content": "测试供应商有限公司受同一台风事件影响。",
                "url": "https://example.com/d5/002",
                "published_at": "2026-08-11T09:00:00+08:00",
            },
        ],
    }
    response = client.post(
        "/api/v1/signals/import",
        files={
            "file": (
                "signals.json",
                json.dumps(document, ensure_ascii=False).encode(),
                "application/json",
            )
        },
    )
    assert response.status_code == 200


def test_complete_risk_pipeline_merges_and_scores_idempotently(
    client: TestClient,
    db_session: Session,
    monkeypatch: MonkeyPatch,
) -> None:
    provider = StaticProvider()
    monkeypatch.setattr(ai_service, "get_ai_provider", lambda _settings: provider)
    create_supplier(client)
    import_signals(client)
    signal_ids = list(db_session.scalars(select(RawSignal.id).order_by(RawSignal.id)))

    first = client.post(f"/api/v1/signals/{signal_ids[0]}/process")
    second = client.post(f"/api/v1/signals/{signal_ids[1]}/process")
    repeated = client.post(f"/api/v1/signals/{signal_ids[0]}/process")

    assert first.status_code == second.status_code == repeated.status_code == 200
    assert first.json()["event_created"] is True
    assert second.json()["event_created"] is False
    assert repeated.json()["signal_linked"] is False
    assert provider.calls == 2
    assert db_session.scalar(select(func.count()).select_from(AIAnalysisRecord)) == 2
    assert db_session.scalar(select(func.count()).select_from(RiskEvent)) == 1
    assert db_session.scalar(select(func.count()).select_from(RiskEventSignal)) == 2
    assert db_session.scalar(select(func.count()).select_from(SupplierEventMatch)) == 1
    assert db_session.scalar(select(func.count()).select_from(RiskAlert)) == 1

    response = client.get("/api/v1/risk-alerts")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 1
    alert = payload["items"][0]
    # 自然环境按地点匹配：城市级事件为 省市确定性，high 档封顶 P3。
    assert alert["level"] == "P3"
    assert alert["score"] == 70
    assert alert["supplier_name"] == "测试供应商有限公司"
    assert alert["match_type"] == "site_region"
    assert alert["score_detail"]["rule_version"].startswith("risk-score-v2-")
    # 增量组级字段：单事件单信源时组即自身，合并数为 1。
    assert alert["group_status"] == "active"
    assert alert["group_event_count"] == 1
    assert alert["group_source_count"] == 1
    assert alert["merged_count"] == 1
    assert alert["merged_events"] == []
    # 有效期起点取最新信号的发布时间（D5-SIGNAL-002 为 09:00+08:00）。
    assert datetime.fromisoformat(alert["valid_from"]).astimezone(UTC) == datetime(
        2026, 8, 11, 1, tzinfo=UTC
    )
    # 组级增量字段：单条提醒自成一组，状态看实时判活。
    assert alert["group_status"] == "active"
    assert alert["group_event_count"] == 1
    assert alert["group_source_count"] == 1
    assert alert["group_expires_min"] == alert["group_expires_max"]


def test_alert_valid_from_falls_back_to_collected_at_for_check_events(
    client: TestClient,
    db_session: Session,
    monkeypatch: MonkeyPatch,
) -> None:
    """天眼查类核查事件没有 published_at：有效期起点取采集时间，而不是案件事实日期。"""
    now = datetime.now(UTC)
    provider = StaticProvider(
        SignalAnalysisResult(
            event_type="judicial",
            event_subtype="judicial_case",
            suggested_severity="high",
            organizations=[{"name": "测试供应商有限公司", "aliases": []}],
            locations=[{"name": "上海市", "country_code": "CN", "city": "上海市"}],
            start_at=(now - timedelta(days=30)).isoformat(),
            summary_zh="测试供应商有限公司新增司法案件",
            evidence_sentences=["测试供应商有限公司新增一条司法案件记录。"],
            confidence=0.9,
        )
    )
    monkeypatch.setattr(ai_service, "get_ai_provider", lambda _settings: provider)
    create_supplier(client)
    document = {
        "version": "1.0",
        "signals": [
            {
                "external_id": "TYC-CHECK-001",
                "title": "天眼查核查：司法案件",
                "content": "测试供应商有限公司新增司法案件。",
                "url": "https://example.com/tyc/001",
            }
        ],
    }
    imported = client.post(
        "/api/v1/signals/import",
        files={
            "file": (
                "signals.json",
                json.dumps(document, ensure_ascii=False).encode(),
                "application/json",
            )
        },
    )
    assert imported.status_code == 200, imported.text
    signal = db_session.scalar(select(RawSignal).order_by(RawSignal.id))
    assert signal is not None
    assert signal.published_at is None
    processed = client.post(f"/api/v1/signals/{signal.id}/process")
    assert processed.status_code == 200, processed.text

    alert = client.get("/api/v1/risk-alerts").json()["items"][0]
    # start_at 是 30 天前的案件事实日期（仍在司法类 365 天阈值内），
    # valid_from 必须落在采集（核查）时间上。
    assert alert["event_start_at"] is not None
    assert datetime.fromisoformat(alert["event_start_at"]).astimezone(
        UTC
    ) < signal.collected_at.astimezone(UTC)
    assert datetime.fromisoformat(alert["valid_from"]).astimezone(
        UTC
    ) == signal.collected_at.astimezone(UTC)


def test_valid_from_falls_back_to_event_start_then_created_at() -> None:
    """无信号时间时：先回退事件 start_at，再回退事件 created_at。"""
    start_at = datetime(2026, 1, 2, tzinfo=UTC)
    created_at = datetime(2026, 1, 3, tzinfo=UTC)

    assert _resolve_valid_from(None, None, start_at, created_at) == start_at
    assert _resolve_valid_from(None, None, None, created_at) == created_at


def test_expired_list_includes_realtime_expired_alert_with_current_status(
    client: TestClient,
    db_session: Session,
    monkeypatch: MonkeyPatch,
) -> None:
    """已失效列表必须覆盖「已过 expires_at 但状态尚未物化」的提醒行。"""
    provider = StaticProvider()
    monkeypatch.setattr(ai_service, "get_ai_provider", lambda _settings: provider)
    create_supplier(client)
    import_signals(client)
    signal_id = db_session.scalar(select(RawSignal.id).order_by(RawSignal.id))
    assert signal_id is not None
    assert client.post(f"/api/v1/signals/{signal_id}/process").status_code == 200

    alert = db_session.scalar(select(RiskAlert))
    assert alert is not None
    alert.status = "current"
    alert.expiry_kind = "finite"
    alert.expires_at = datetime(2020, 1, 1, tzinfo=UTC)
    db_session.commit()

    response = client.get("/api/v1/risk-alerts?status=expired")

    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 1
    assert payload["items"][0]["status"] == "current"
    assert payload["items"][0]["expires_at"].startswith("2020-01-01")


def test_process_without_matching_supplier_creates_event_without_alert(
    client: TestClient,
    db_session: Session,
    monkeypatch: MonkeyPatch,
) -> None:
    provider = StaticProvider()
    monkeypatch.setattr(ai_service, "get_ai_provider", lambda _settings: provider)
    import_signals(client)
    signal_id = db_session.scalar(select(RawSignal.id).order_by(RawSignal.id))
    assert signal_id is not None

    response = client.post(f"/api/v1/signals/{signal_id}/process")

    assert response.status_code == 200
    assert response.json()["alert_ids"] == []
    assert db_session.scalar(select(func.count()).select_from(RiskEvent)) == 1
    assert db_session.scalar(select(func.count()).select_from(RiskAlert)) == 0


def test_alias_match_persists_entity_and_structured_evidence(
    client: TestClient,
    db_session: Session,
    monkeypatch: MonkeyPatch,
) -> None:
    result = SignalAnalysisResult(
        event_type="corporate",
        event_subtype="corporate_distress",
        suggested_severity="high",
        organizations=[{"name": "D6 Precision", "aliases": []}],
        locations=[],
        affected_activities=["operations"],
        affected_products=[],
        summary_zh="D6 Precision 暂停部分经营活动",
        evidence_sentences=["D6 Precision 暂停部分经营活动。"],
        confidence=0.88,
    )
    provider = StaticProvider(result)
    monkeypatch.setattr(ai_service, "get_ai_provider", lambda _settings: provider)
    create_rich_supplier(client)
    import_signals(client)
    signal_id = db_session.scalar(select(RawSignal.id).order_by(RawSignal.id))
    assert signal_id is not None

    response = client.post(f"/api/v1/signals/{signal_id}/process")

    assert response.status_code == 200
    match = db_session.scalar(select(SupplierEventMatch))
    assert match is not None
    assert match.match_type == "alias"
    assert match.evidence[0]["object_type"] == "alias"
    assert db_session.scalar(select(func.count()).select_from(EventEntity)) == 1


def test_coordinate_radius_without_district_no_longer_matches(
    client: TestClient,
    db_session: Session,
    monkeypatch: MonkeyPatch,
) -> None:
    """地点匹配不再使用经纬度与影响半径：坐标与生产地点完全重合也不生成匹配。"""
    result = SignalAnalysisResult(
        event_type="weather",
        event_subtype="weather_alert",
        suggested_severity="critical",
        organizations=[],
        locations=[
            {
                "name": "台风中心",
                "country_code": "CN",
                "latitude": 31.2304,
                "longitude": 121.4737,
                "radius_km": 50,
            }
        ],
        affected_activities=["production", "logistics"],
        affected_products=[],
        summary_zh="台风影响上海周边生产和物流",
        evidence_sentences=["台风中心周边50公里受影响。"],
        confidence=0.95,
    )
    provider = StaticProvider(result)
    monkeypatch.setattr(ai_service, "get_ai_provider", lambda _settings: provider)
    create_rich_supplier(client)
    import_signals(client)
    signal_id = db_session.scalar(select(RawSignal.id).order_by(RawSignal.id))
    assert signal_id is not None

    response = client.post(f"/api/v1/signals/{signal_id}/process")

    assert response.status_code == 200
    assert response.json()["alert_ids"] == []
    assert db_session.scalar(select(func.count()).select_from(SupplierEventMatch)) == 0
    assert db_session.scalar(select(func.count()).select_from(RiskAlert)) == 0
    # 事件地点本身仍正常持久化，只是不再参与供应商关联
    assert db_session.scalar(select(func.count()).select_from(EventLocation)) == 1


def test_same_district_match_only_produces_site_text(
    client: TestClient,
    db_session: Session,
    monkeypatch: MonkeyPatch,
) -> None:
    """同区县命中只产生 site_text；事件携带坐标与半径也不再生成 site_distance。"""
    result = SignalAnalysisResult(
        event_type="weather",
        event_subtype="weather_alert",
        suggested_severity="high",
        organizations=[],
        locations=[
            {
                "name": "上海市浦东新区",
                "country_code": "CN",
                "region": "上海市",
                "city": "上海市",
                "district": "浦东新区",
                "latitude": 31.2304,
                "longitude": 121.4737,
                "radius_km": 50,
            }
        ],
        affected_activities=["production"],
        affected_products=[],
        summary_zh="浦东新区天气影响",
        evidence_sentences=["浦东新区发布天气风险预警。"],
        confidence=0.9,
    )
    provider = StaticProvider(result)
    monkeypatch.setattr(ai_service, "get_ai_provider", lambda _settings: provider)
    create_rich_supplier(client, district="浦东新区")
    import_signals(client)
    signal_id = db_session.scalar(select(RawSignal.id).order_by(RawSignal.id))
    assert signal_id is not None

    response = client.post(f"/api/v1/signals/{signal_id}/process")

    assert response.status_code == 200
    assert len(response.json()["alert_ids"]) == 1
    match = db_session.scalar(select(SupplierEventMatch))
    assert match is not None
    assert match.match_type == "site_text"
    assert match.evidence[0]["method"] == "text"
    assert match.evidence[0]["precision"] == "district"
    assert match.evidence[0]["district"] == "浦东"
    assert "distance_km" not in match.evidence[0]


def test_county_level_city_district_matches_explicitly(
    client: TestClient,
    db_session: Session,
    monkeypatch: MonkeyPatch,
) -> None:
    """显式 district 为县级市（如张家港市）时不受“区县旗”后缀限制，可精确匹配。"""
    result = SignalAnalysisResult(
        event_type="weather",
        event_subtype="weather_alert",
        suggested_severity="high",
        organizations=[],
        locations=[
            {
                "name": "张家港市",
                "country_code": "CN",
                "region": "江苏省",
                "city": "苏州市",
                "district": "张家港市",
            }
        ],
        affected_activities=["production"],
        affected_products=[],
        summary_zh="张家港市天气影响",
        evidence_sentences=["张家港市发布天气风险预警。"],
        confidence=0.9,
    )
    provider = StaticProvider(result)
    monkeypatch.setattr(ai_service, "get_ai_provider", lambda _settings: provider)
    response = client.post(
        "/api/v1/suppliers",
        json={
            "supplier_code": "D7-COUNTY",
            "legal_name": "张家港精工制造有限公司",
            "country_code": "CN",
            "registry_no": "91320000D7COUNTY01",
            "aliases": [],
            "sites": [
                {
                    "site_name": "张家港工厂",
                    "country_code": "CN",
                    "region": "江苏省",
                    "city": "苏州市",
                    "district": "张家港市",
                    "address": "江苏省苏州市张家港市测试路1号",
                    "latitude": None,
                    "longitude": None,
                }
            ],
            "products": [],
        },
    )
    assert response.status_code == 201
    import_signals(client)
    signal_id = db_session.scalar(select(RawSignal.id).order_by(RawSignal.id))
    assert signal_id is not None

    processed = client.post(f"/api/v1/signals/{signal_id}/process")

    assert processed.status_code == 200
    assert len(processed.json()["alert_ids"]) == 1
    match = db_session.scalar(select(SupplierEventMatch))
    assert match is not None
    assert match.match_type == "site_text"
    assert match.evidence[0]["method"] == "text"
    assert match.evidence[0]["precision"] == "district"
    assert match.evidence[0]["district"] == "张家港市"


def test_city_only_event_matches_by_city_region_level(
    client: TestClient,
    db_session: Session,
    monkeypatch: MonkeyPatch,
) -> None:
    """仅市级事件按市名弱匹配（site_region），不产生区县级 site_text。"""
    result = SignalAnalysisResult(
        event_type="weather",
        event_subtype="weather_alert",
        suggested_severity="high",
        organizations=[],
        locations=[
            {
                "name": "上海市",
                "country_code": "CN",
                "region": "上海市",
                "city": "上海市",
            }
        ],
        affected_activities=["production"],
        affected_products=[],
        summary_zh="上海市天气影响",
        evidence_sentences=["上海地区发布天气风险预警。"],
        confidence=0.9,
    )
    provider = StaticProvider(result)
    monkeypatch.setattr(ai_service, "get_ai_provider", lambda _settings: provider)
    create_rich_supplier(client, district="浦东新区")
    import_signals(client)
    signal_id = db_session.scalar(select(RawSignal.id).order_by(RawSignal.id))
    assert signal_id is not None

    response = client.post(f"/api/v1/signals/{signal_id}/process")

    assert response.status_code == 200
    assert len(response.json()["alert_ids"]) == 1
    match = db_session.scalar(select(SupplierEventMatch))
    assert match is not None
    assert match.match_type == "site_region"
    assert match.evidence[0]["precision"] == "city"


def test_province_only_event_matches_by_province_region_level(
    client: TestClient,
    db_session: Session,
    monkeypatch: MonkeyPatch,
) -> None:
    """仅省级事件按省名弱匹配（site_region），不回退到地址文本包含。"""
    result = SignalAnalysisResult(
        event_type="weather",
        event_subtype="weather_alert",
        suggested_severity="high",
        organizations=[],
        locations=[{"name": "江苏省", "country_code": "CN", "region": "江苏省"}],
        affected_activities=["production"],
        affected_products=[],
        summary_zh="江苏省天气影响",
        evidence_sentences=["江苏地区发布天气风险预警。"],
        confidence=0.9,
    )
    provider = StaticProvider(result)
    monkeypatch.setattr(ai_service, "get_ai_provider", lambda _settings: provider)
    response = client.post(
        "/api/v1/suppliers",
        json={
            "supplier_code": "D7-PROVINCE",
            "legal_name": "昆山精工制造有限公司",
            "country_code": "CN",
            "registry_no": "91320000D7PROVINCE1",
            "aliases": [],
            "sites": [
                {
                    "site_name": "昆山工厂",
                    "country_code": "CN",
                    "region": "江苏省",
                    "city": "苏州市",
                    "district": "昆山市",
                    "address": "江苏省苏州市昆山市测试路1号",
                    "latitude": None,
                    "longitude": None,
                }
            ],
            "products": [],
        },
    )
    assert response.status_code == 201
    import_signals(client)
    signal_id = db_session.scalar(select(RawSignal.id).order_by(RawSignal.id))
    assert signal_id is not None

    processed = client.post(f"/api/v1/signals/{signal_id}/process")

    assert processed.status_code == 200
    assert len(processed.json()["alert_ids"]) == 1
    match = db_session.scalar(select(SupplierEventMatch))
    assert match is not None
    assert match.match_type == "site_region"
    assert match.evidence[0]["precision"] == "region"


def test_non_weather_event_does_not_use_region_fallback(
    client: TestClient,
    db_session: Session,
    monkeypatch: MonkeyPatch,
) -> None:
    """省市弱匹配只对 weather/geological 开放，其他事件类型仍要求区县精确匹配。"""
    result = SignalAnalysisResult(
        event_type="trade_policy",
        event_subtype="regulatory_change",
        suggested_severity="medium",
        organizations=[],
        locations=[{"name": "江苏省", "country_code": "CN", "region": "江苏省"}],
        affected_activities=["trade"],
        affected_products=[],
        summary_zh="江苏省贸易政策变化",
        evidence_sentences=["江苏省发布贸易政策调整通知。"],
        confidence=0.9,
    )
    provider = StaticProvider(result)
    monkeypatch.setattr(ai_service, "get_ai_provider", lambda _settings: provider)
    response = client.post(
        "/api/v1/suppliers",
        json={
            "supplier_code": "D7-NON-WEATHER",
            "legal_name": "昆山精工制造有限公司",
            "country_code": "CN",
            "registry_no": "91320000D7NOWEATHER",
            "aliases": [],
            "sites": [
                {
                    "site_name": "昆山工厂",
                    "country_code": "CN",
                    "region": "江苏省",
                    "city": "苏州市",
                    "district": "昆山市",
                    "address": "江苏省苏州市昆山市测试路1号",
                    "latitude": None,
                    "longitude": None,
                }
            ],
            "products": [],
        },
    )
    assert response.status_code == 201
    import_signals(client)
    signal_id = db_session.scalar(select(RawSignal.id).order_by(RawSignal.id))
    assert signal_id is not None

    processed = client.post(f"/api/v1/signals/{signal_id}/process")

    assert processed.status_code == 200
    assert processed.json()["alert_ids"] == []
    assert db_session.scalar(select(func.count()).select_from(SupplierEventMatch)) == 0


def test_address_text_resolves_district_and_matches(
    client: TestClient,
    db_session: Session,
    monkeypatch: MonkeyPatch,
) -> None:
    """事件地点名是地址文本时仍可解析出区县，并与同区县生产地点命中。"""
    result = SignalAnalysisResult(
        event_type="weather",
        event_subtype="weather_alert",
        suggested_severity="high",
        organizations=[],
        locations=[{"name": "上海市浦东新区华辰路1号", "country_code": "CN"}],
        affected_activities=["production"],
        affected_products=[],
        summary_zh="浦东地址天气影响",
        evidence_sentences=["上海市浦东新区华辰路1号发布天气风险预警。"],
        confidence=0.9,
    )
    provider = StaticProvider(result)
    monkeypatch.setattr(ai_service, "get_ai_provider", lambda _settings: provider)
    create_rich_supplier(client, district="浦东新区")
    import_signals(client)
    signal_id = db_session.scalar(select(RawSignal.id).order_by(RawSignal.id))
    assert signal_id is not None

    response = client.post(f"/api/v1/signals/{signal_id}/process")

    assert response.status_code == 200
    assert len(response.json()["alert_ids"]) == 1
    match = db_session.scalar(select(SupplierEventMatch))
    assert match is not None
    assert match.match_type == "site_text"
    assert match.evidence[0]["district"] == "浦东"
    assert match.evidence[0]["precision"] == "district"


def test_match_type_order_keeps_legacy_site_distance() -> None:
    """历史匹配行含 site_distance 时排序不抛 KeyError（新匹配已不再产生该类型）。"""
    assert match_type({"site_distance", "site_text"}) == "site_distance+site_text"


def test_district_location_match_rejects_same_city_other_district(
    client: TestClient,
    db_session: Session,
    monkeypatch: MonkeyPatch,
) -> None:
    result = SignalAnalysisResult(
        event_type="weather",
        event_subtype="weather_alert",
        suggested_severity="high",
        organizations=[],
        locations=[
            {
                "name": "上海市浦东新区",
                "country_code": "CN",
                "region": "上海市",
                "city": "上海市",
                "district": "浦东新区",
            }
        ],
        affected_activities=["production"],
        affected_products=[],
        summary_zh="浦东新区天气影响",
        evidence_sentences=["浦东新区发布天气风险预警。"],
        confidence=0.9,
    )
    provider = StaticProvider(result)
    monkeypatch.setattr(ai_service, "get_ai_provider", lambda _settings: provider)
    create_rich_supplier(client, district="宝山区")
    import_signals(client)
    signal_id = db_session.scalar(select(RawSignal.id).order_by(RawSignal.id))
    assert signal_id is not None

    response = client.post(f"/api/v1/signals/{signal_id}/process")

    assert response.status_code == 200
    assert response.json()["alert_ids"] == []
    assert db_session.scalar(select(func.count()).select_from(SupplierEventMatch)) == 0
    event_location = db_session.scalar(select(EventLocation))
    assert event_location is not None
    assert event_location.district == "浦东新区"

    detail = client.get(f"/api/v1/events/{event_location.event_id}")
    assert detail.status_code == 200
    assert detail.json()["locations"][0]["district"] == "浦东新区"


def test_district_in_location_name_rejects_site_city_other_district(
    client: TestClient,
    db_session: Session,
    monkeypatch: MonkeyPatch,
) -> None:
    """事件未填 district 时，也不能因 city/region 字段错位跨区命中。"""
    result = SignalAnalysisResult(
        event_type="weather",
        event_subtype="weather_alert",
        suggested_severity="high",
        organizations=[],
        locations=[
            {
                "name": "上海市宝山区",
                "country_code": "CN",
                "region": "上海市",
                "city": "上海市",
            }
        ],
        affected_activities=["production"],
        affected_products=[],
        summary_zh="宝山区天气影响",
        evidence_sentences=["宝山区发布天气风险预警。"],
        confidence=0.9,
    )
    provider = StaticProvider(result)
    monkeypatch.setattr(ai_service, "get_ai_provider", lambda _settings: provider)
    response = client.post(
        "/api/v1/suppliers",
        json={
            "supplier_code": "D7-TEST",
            "legal_name": "上海松江测试有限公司",
            "country_code": "CN",
            "registry_no": "91310000D7TEST001",
            "aliases": [],
            "sites": [
                {
                    "site_name": "上海松江",
                    "country_code": "CN",
                    "region": "上海市",
                    "city": "松江区",
                    "district": None,
                    "address": "上海市松江区测试路1号",
                    "latitude": None,
                    "longitude": None,
                }
            ],
            "products": [],
        },
    )
    assert response.status_code == 201
    import_signals(client)
    signal_id = db_session.scalar(select(RawSignal.id).order_by(RawSignal.id))
    assert signal_id is not None

    processed = client.post(f"/api/v1/signals/{signal_id}/process")

    assert processed.status_code == 200
    assert processed.json()["alert_ids"] == []
    assert db_session.scalar(select(func.count()).select_from(SupplierEventMatch)) == 0


def test_district_match_rejects_same_district_in_wrong_city(
    client: TestClient,
    db_session: Session,
    monkeypatch: MonkeyPatch,
) -> None:
    """区县相同但省份/城市不一致仍拒绝；事件坐标与生产地点重合也不放行。"""
    result = SignalAnalysisResult(
        event_type="weather",
        event_subtype="weather_alert",
        suggested_severity="high",
        organizations=[],
        locations=[
            {
                "name": "南京市浦东新区",
                "country_code": "CN",
                "region": "江苏省",
                "city": "南京市",
                "district": "浦东新区",
                "latitude": 31.2304,
                "longitude": 121.4737,
                "radius_km": 50,
            }
        ],
        affected_activities=["production"],
        affected_products=[],
        summary_zh="南京市浦东新区天气影响",
        evidence_sentences=["南京市浦东新区发布天气风险预警。"],
        confidence=0.9,
    )
    provider = StaticProvider(result)
    monkeypatch.setattr(ai_service, "get_ai_provider", lambda _settings: provider)
    create_rich_supplier(client, district="浦东新区")
    import_signals(client)
    signal_id = db_session.scalar(select(RawSignal.id).order_by(RawSignal.id))
    assert signal_id is not None

    response = client.post(f"/api/v1/signals/{signal_id}/process")

    assert response.status_code == 200
    assert response.json()["alert_ids"] == []
    assert db_session.scalar(select(func.count()).select_from(SupplierEventMatch)) == 0


def test_product_keyword_match_sets_product_relevance(
    client: TestClient,
    db_session: Session,
    monkeypatch: MonkeyPatch,
) -> None:
    result = SignalAnalysisResult(
        event_type="logistics",
        event_subtype="transport_disruption",
        suggested_severity="medium",
        organizations=[],
        locations=[],
        affected_activities=["logistics"],
        affected_products=["高精度轴承"],
        summary_zh="高精度轴承运输延迟",
        evidence_sentences=["高精度轴承运输预计延迟。"],
        confidence=0.82,
    )
    provider = StaticProvider(result)
    monkeypatch.setattr(ai_service, "get_ai_provider", lambda _settings: provider)
    create_rich_supplier(client)
    import_signals(client)
    signal_id = db_session.scalar(select(RawSignal.id).order_by(RawSignal.id))
    assert signal_id is not None

    response = client.post(f"/api/v1/signals/{signal_id}/process")

    assert response.status_code == 200
    alert = db_session.scalar(select(RiskAlert))
    match = db_session.scalar(select(SupplierEventMatch))
    assert alert is not None and match is not None
    assert match.match_type == "product"
    assert match.evidence[0]["product_name"] == "精密零部件"
    assert alert.score == 50
    assert alert.level == "P3"
    assert alert.score_detail["certainty"] == "product_industry"


def test_dashboard_summary_reflects_current_alerts(
    client: TestClient,
    db_session: Session,
    monkeypatch: MonkeyPatch,
) -> None:
    """验收场景支持：风险总览汇总 P1-P4、今日新增、类型分布与信息源状态。"""
    provider = StaticProvider()
    monkeypatch.setattr(ai_service, "get_ai_provider", lambda _settings: provider)
    create_supplier(client)
    import_signals(client)
    signal_id = db_session.scalar(select(RawSignal.id).order_by(RawSignal.id))
    assert signal_id is not None
    response = client.post(f"/api/v1/signals/{signal_id}/process")
    assert response.status_code == 200

    summary = client.get("/api/v1/dashboard/summary")
    assert summary.status_code == 200
    payload = summary.json()
    assert payload["total_current"] >= 1
    assert payload["level_counts"][0]["level"] == "P1"
    assert sum(item["count"] for item in payload["level_counts"]) == payload["total_current"]
    assert payload["today_new"] >= 1
    assert any(item["event_type"] == "weather" for item in payload["type_distribution"])
    assert len(payload["recent_alerts"]) >= 1
    codes = {source["code"] for source in payload["sources"]}
    assert "manual-json" in codes


def test_risk_alert_detail_contains_evidence_and_score(
    client: TestClient,
    db_session: Session,
    monkeypatch: MonkeyPatch,
) -> None:
    """验收场景 8：风险详情能够查看评分明细、匹配理由与原始来源。"""
    provider = StaticProvider()
    monkeypatch.setattr(ai_service, "get_ai_provider", lambda _settings: provider)
    create_supplier(client)
    import_signals(client)
    signal_id = db_session.scalar(select(RawSignal.id).order_by(RawSignal.id))
    assert signal_id is not None
    assert client.post(f"/api/v1/signals/{signal_id}/process").status_code == 200

    alert_id = db_session.scalar(select(RiskAlert.id))
    assert alert_id is not None
    response = client.get(f"/api/v1/risk-alerts/{alert_id}")
    assert response.status_code == 200
    detail = response.json()
    assert detail["score_detail"]["rule_version"].startswith("risk-score-v2-")
    assert detail["match_reasons"]
    assert detail["match_evidence"]
    assert detail["source_url"] == "https://example.com/d5/001"
    assert detail["supplier_name"] == "测试供应商有限公司"

    missing = client.get("/api/v1/risk-alerts/999999")
    assert missing.status_code == 404


def test_list_risk_alerts_handles_orphan_event_without_signal(
    client: TestClient,
    db_session: Session,
    monkeypatch: MonkeyPatch,
) -> None:
    """事件仍存在但 risk_event_signals 已被 CASCADE 清空（信号删除场景），
    列表接口应正常返回并使用降级字段，不应 500。"""
    from app.risks.models import RiskEventSignal

    provider = StaticProvider()
    monkeypatch.setattr(ai_service, "get_ai_provider", lambda _settings: provider)
    create_supplier(client)
    import_signals(client)
    signal_id = db_session.scalar(select(RawSignal.id).order_by(RawSignal.id))
    assert signal_id is not None
    assert client.post(f"/api/v1/signals/{signal_id}/process").status_code == 200
    # 模拟 raw_signal 删除触发 risk_event_signals CASCADE 清空
    deleted = db_session.execute(
        delete(RiskEventSignal).where(RiskEventSignal.signal_id == signal_id)
    )
    db_session.commit()
    assert deleted.rowcount >= 1

    response = client.get("/api/v1/risk-alerts")
    assert response.status_code == 200
    items = response.json()["items"]
    assert items, "至少应有一条历史提醒"
    fallback = next(
        (item for item in items if item["source_title"] == "信号源已失效"),
        None,
    )
    assert fallback is not None, "孤儿事件应回退到 source_title='信号源已失效'"
    assert fallback["source_url"] is None
    assert fallback["published_at"] is None


def test_event_detail_contains_signals_entities_locations(
    client: TestClient,
    db_session: Session,
    monkeypatch: MonkeyPatch,
) -> None:
    """事件详情：全部信号证据、涉及主体与地点。"""
    provider = StaticProvider()
    monkeypatch.setattr(ai_service, "get_ai_provider", lambda _settings: provider)
    create_supplier(client)
    import_signals(client)
    signal_ids = list(db_session.scalars(select(RawSignal.id).order_by(RawSignal.id)))
    assert client.post(f"/api/v1/signals/{signal_ids[0]}/process").status_code == 200
    assert client.post(f"/api/v1/signals/{signal_ids[1]}/process").status_code == 200

    event_id = db_session.scalar(select(RiskEvent.id))
    assert event_id is not None
    response = client.get(f"/api/v1/events/{event_id}")
    assert response.status_code == 200
    detail = response.json()
    assert detail["event_type"] == "weather"
    assert len(detail["signals"]) == 2
    # 普通信号没有天眼查画像上下文：不产生核查完整性提示。
    assert detail["coverage_note"] is None
    # 非画像信号没有结构化条目，前端按 content 原样展示。
    assert detail["signals"][0]["summary_items"] == []
    for signal in detail["signals"]:
        assert signal["collected_at"]
        assert signal["validity_state"]
    assert any(entity["name"] == "测试供应商有限公司" for entity in detail["entities"])
    assert any("上海" in str(location["city"]) for location in detail["locations"])
    # 事件详情供应商增量字段：一行一个供应商，含提醒状态与版本替代标记。
    suppliers = detail["suppliers"]
    assert len(suppliers) == 1
    assert suppliers[0]["supplier_name"] == "测试供应商有限公司"
    assert suppliers[0]["level"] == "P3"
    assert suppliers[0]["alert_status"] == "current"
    assert suppliers[0]["version_superseded"] is False
    assert suppliers[0]["alert_id"] is not None
    # 事件详情增量字段：受影响供应商列表（一行一个供应商）。
    suppliers = detail["suppliers"]
    assert len(suppliers) == 1
    assert suppliers[0]["supplier_name"] == "测试供应商有限公司"
    assert suppliers[0]["alert_status"] == "current"
    assert suppliers[0]["version_superseded"] is False
    assert suppliers[0]["level"] in {"P1", "P2", "P3", "P4"}

    missing = client.get("/api/v1/events/999999")
    assert missing.status_code == 404


def test_event_detail_hides_superseded_signals_by_default(
    client: TestClient,
    db_session: Session,
    monkeypatch: MonkeyPatch,
) -> None:
    """已被新版本替代的历史信号默认不进事件详情，显式传参才返回。"""
    provider = StaticProvider()
    monkeypatch.setattr(ai_service, "get_ai_provider", lambda _settings: provider)
    create_supplier(client)
    import_signals(client)
    signal_ids = list(db_session.scalars(select(RawSignal.id).order_by(RawSignal.id)))
    assert client.post(f"/api/v1/signals/{signal_ids[0]}/process").status_code == 200
    assert client.post(f"/api/v1/signals/{signal_ids[1]}/process").status_code == 200
    event_id = db_session.scalar(select(RiskEvent.id))
    assert event_id is not None

    superseded = db_session.get(RawSignal, signal_ids[0])
    assert superseded is not None
    superseded.validity_state = "superseded"
    db_session.commit()

    default_detail = client.get(f"/api/v1/events/{event_id}")
    assert default_detail.status_code == 200
    assert [item["signal_id"] for item in default_detail.json()["signals"]] == [
        signal_ids[1]
    ]

    full_detail = client.get(f"/api/v1/events/{event_id}?include_superseded=true")
    assert full_detail.status_code == 200
    assert {item["signal_id"] for item in full_detail.json()["signals"]} == set(
        signal_ids
    )


def test_event_detail_hides_expired_signals_by_default(
    client: TestClient,
    db_session: Session,
    monkeypatch: MonkeyPatch,
) -> None:
    """已过期信号默认不进事件详情，显式传参才返回全量历史证据。"""
    provider = StaticProvider()
    monkeypatch.setattr(ai_service, "get_ai_provider", lambda _settings: provider)
    create_supplier(client)
    import_signals(client)
    signal_ids = list(db_session.scalars(select(RawSignal.id).order_by(RawSignal.id)))
    assert client.post(f"/api/v1/signals/{signal_ids[0]}/process").status_code == 200
    assert client.post(f"/api/v1/signals/{signal_ids[1]}/process").status_code == 200
    event_id = db_session.scalar(select(RiskEvent.id))
    assert event_id is not None

    expired = db_session.get(RawSignal, signal_ids[0])
    assert expired is not None
    expired.validity_state = "expired"
    db_session.commit()

    default_detail = client.get(f"/api/v1/events/{event_id}")
    assert default_detail.status_code == 200
    assert [item["signal_id"] for item in default_detail.json()["signals"]] == [
        signal_ids[1]
    ]

    full_detail = client.get(f"/api/v1/events/{event_id}?include_superseded=true")
    assert full_detail.status_code == 200
    assert {item["signal_id"] for item in full_detail.json()["signals"]} == set(
        signal_ids
    )


def test_stale_judicial_event_keeps_event_and_signal_but_creates_no_alert(
    client: TestClient,
    db_session: Session,
    monkeypatch: MonkeyPatch,
) -> None:
    """历史司法事件（事实时间 400 天前）：事件与信号证据保留，不生成匹配与提醒。"""
    now = datetime.now(UTC)
    provider = StaticProvider(
        SignalAnalysisResult(
            event_type="judicial",
            event_subtype="judicial_case",
            suggested_severity="high",
            organizations=[{"name": "测试供应商有限公司", "aliases": []}],
            locations=[{"name": "上海市", "country_code": "CN", "city": "上海市"}],
            start_at=(now - timedelta(days=400)).isoformat(),
            end_at=(now - timedelta(days=399)).isoformat(),
            summary_zh="测试供应商有限公司历史司法案件",
            evidence_sentences=["测试供应商有限公司存在一条历史司法案件记录。"],
            confidence=0.9,
        )
    )
    monkeypatch.setattr(ai_service, "get_ai_provider", lambda _settings: provider)
    create_supplier(client)
    import_signals(client)
    signal_id = db_session.scalar(select(RawSignal.id).order_by(RawSignal.id))
    assert signal_id is not None

    response = client.post(f"/api/v1/signals/{signal_id}/process")

    assert response.status_code == 200
    payload = response.json()
    assert payload["alert_ids"] == []
    assert payload["event_created"] is True
    assert payload["signal_linked"] is True
    # 事件、信号关联与分析记录都保留，只是没有供应商匹配与提醒。
    assert db_session.scalar(select(func.count()).select_from(RiskEvent)) == 1
    assert db_session.scalar(select(func.count()).select_from(RiskEventSignal)) == 1
    assert db_session.scalar(select(func.count()).select_from(AIAnalysisRecord)) == 1
    assert db_session.scalar(select(func.count()).select_from(SupplierEventMatch)) == 0
    assert db_session.scalar(select(func.count()).select_from(RiskAlert)) == 0


def test_recent_weather_event_still_creates_alert(
    client: TestClient,
    db_session: Session,
    monkeypatch: MonkeyPatch,
) -> None:
    """3 天前的天气事件仍在 7 天阈值内，正常生成匹配与提醒。"""
    now = datetime.now(UTC)
    provider = StaticProvider(
        SignalAnalysisResult(
            event_type="weather",
            event_subtype="weather_alert",
            suggested_severity="high",
            organizations=[{"name": "测试供应商有限公司", "aliases": []}],
            locations=[{"name": "上海市", "country_code": "CN", "city": "上海市"}],
            start_at=(now - timedelta(days=4)).isoformat(),
            end_at=(now - timedelta(days=3)).isoformat(),
            summary_zh="台风影响上海地区生产和物流",
            evidence_sentences=["受台风影响，上海地区部分生产和物流活动暂停。"],
            confidence=0.9,
        )
    )
    monkeypatch.setattr(ai_service, "get_ai_provider", lambda _settings: provider)
    create_supplier(client)
    import_signals(client)
    signal_id = db_session.scalar(select(RawSignal.id).order_by(RawSignal.id))
    assert signal_id is not None

    response = client.post(f"/api/v1/signals/{signal_id}/process")

    assert response.status_code == 200
    assert len(response.json()["alert_ids"]) == 1
    assert db_session.scalar(select(func.count()).select_from(SupplierEventMatch)) == 1
    assert db_session.scalar(select(func.count()).select_from(RiskAlert)) == 1
