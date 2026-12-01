from collections.abc import Callable, Generator
from datetime import UTC, datetime, timedelta
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy import delete, select
from sqlalchemy.orm import Session
from test_stack_guard import UnsafeTestDatabaseError, require_test_database_url

from app.ai.models import AIAnalysisRecord
from app.ai.schemas import SignalAnalysisResult
from app.auth.models import User
from app.auth.security import create_session, csrf_token_for_session
from app.config import CSRF_COOKIE_NAME, SESSION_COOKIE_NAME
from app.database import engine, get_session
from app.main import app
from app.notification.models import NotificationDelivery, NotificationSubscription
from app.notification.user_models import (
    NotificationMonthlyReport,
    UserNotificationSubscription,
    UserSupplierAssignment,
)
from app.research.models import (
    ResearchBatch,
    ResearchCitation,
    ResearchClaim,
    ResearchClaimCitation,
    ResearchProviderQuotaPeriod,
    ResearchReport,
    ResearchScheduleConfig,
    ResearchSource,
    ResearchTask,
    ResearchTaskEvent,
    ResearchWorkerHeartbeat,
)
from app.risks import router as risks_router
from app.risks.models import (
    EventEntity,
    EventLocation,
    RiskAlert,
    RiskEvent,
    RiskEventSignal,
    RuleDimensionConfig,
    SupplierEventMatch,
)
from app.scheduler.runtime_models import SchedulerRuntimeState
from app.signals.models import CollectionJob, CollectionRun, DataSource, RawSignal
from app.suppliers.importer import (
    SHEET_PRODUCTS,
    SHEET_SITES,
    SHEET_SUPPLIERS,
    create_template,
)
from app.suppliers.models import Supplier


def pytest_sessionstart(session: pytest.Session) -> None:
    del session
    try:
        require_test_database_url(str(engine.url))
    except UnsafeTestDatabaseError as error:
        raise pytest.UsageError(str(error)) from None


# 手工导入信道已下线：测试仍用它构造信号。路由只认信源归属，因此测试在进入
# 评分链前把 manual-json 信号挂到事件类型对应的已声明信源，并固定有效窗口。
_ROUTE_SOURCE_BY_EVENT: dict[str, str] = {
    "weather": "nmc-weather",
    "geological": "nmc-weather",
    "geopolitical": "ofac-sdn",
    "trade_policy": "wto-news",
    "exchange_rate": "fx-rates",
    "market": "commodity-futures",
    "logistics": "sse-shipping",
    "compliance": "tianyancha",
    "judicial": "tianyancha",
    "corporate": "tianyancha",
    "other": "tianyancha",
}

_PROFILE_BY_EVENT: dict[str, str] = {
    "weather": "weather_alert",
    "geological": "geological_hazard",
    "geopolitical": "sanctions",
    "trade_policy": "trade_tariff",
    "exchange_rate": "regulatory_change",
    "market": "regulatory_change",
    "logistics": "transport_disruption",
    "compliance": "compliance_violation",
    "judicial": "compliance_violation",
    "corporate": "compliance_violation",
    "other": "regulatory_change",
}


def _routed_source(session: Session, code: str) -> DataSource:
    source = session.scalar(select(DataSource).where(DataSource.code == code))
    if source is None:
        source = DataSource(
            code=code,
            name=code,
            source_type="pull",
            credibility=80,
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


@pytest.fixture(autouse=True)
def _route_manual_json_signals(monkeypatch: pytest.MonkeyPatch) -> None:
    original = risks_router.process_analysis

    def routed(
        session: Session,
        signal: RawSignal,
        analysis: AIAnalysisRecord,
        *args: object,
        **kwargs: object,
    ) -> object:
        source = session.get(DataSource, signal.source_id)
        if source is not None and source.code == "manual-json" and analysis.result is not None:
            result = SignalAnalysisResult.model_validate(analysis.result)
            signal.source_id = _routed_source(
                session, _ROUTE_SOURCE_BY_EVENT.get(result.event_type, "tianyancha")
            ).id
            now = datetime.now(UTC)
            signal.validity_state = "active"
            signal.validity_profile = _PROFILE_BY_EVENT.get(
                result.event_type, "regulatory_change"
            )
            signal.validity_mode = "fixed_days"
            signal.valid_from = now - timedelta(days=1)
            signal.valid_until = now + timedelta(days=3650)
            signal.review_due_at = None
            signal.validity_policy_version = "test-manual-route-v1"
            signal.validity_reason = {
                "code": "classification_resolved",
                "anchor_source": "published_at",
                "details": {},
            }
            session.flush()
        return original(session, signal, analysis, *args, **kwargs)

    monkeypatch.setattr(risks_router, "process_analysis", routed)


@pytest.fixture(autouse=True)
def _reset_scheduler_runtime_state() -> Generator[None]:
    """观测表由 Scheduler 用独立短事务写入，测试间必须在事务外提交式清空，
    否则未提交的 db_session 事务删除已提交行会与观测写入的 upsert 相互死锁。"""
    with engine.begin() as connection:
        connection.execute(delete(SchedulerRuntimeState))
    yield


@pytest.fixture
def committed_tyc_env() -> Generator[None]:
    """天眼查提交态隔离：快照配置、清空计费表、用例后恢复（D9 执行器跨连接可见）。

    Wave 1 起额度执行器使用独立 Session，用例对天眼查的额度/密钥/维度配置
    必须真提交才可见；计费行也会跨连接残留，因此在用例前后一律清空，
    消除跨用例状态泄漏（不弱化任何断言）。
    """
    from tyc_batch_support import (
        restore_tyc_source,
        snapshot_tyc_source,
        truncate_committed_tyc_usage,
    )

    original = snapshot_tyc_source()
    truncate_committed_tyc_usage()
    yield
    restore_tyc_source(original)
    truncate_committed_tyc_usage()


@pytest.fixture
def db_session() -> Generator[Session]:
    connection = engine.connect()
    outer_transaction = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    session.execute(delete(NotificationDelivery))
    session.execute(delete(NotificationMonthlyReport))
    session.execute(delete(UserSupplierAssignment))
    session.execute(delete(UserNotificationSubscription))
    session.execute(delete(NotificationSubscription))
    session.execute(delete(RiskAlert))
    session.execute(delete(SupplierEventMatch))
    session.execute(delete(RiskEventSignal))
    session.execute(delete(EventLocation))
    session.execute(delete(EventEntity))
    session.execute(delete(RiskEvent))
    session.execute(delete(AIAnalysisRecord))
    session.execute(delete(RawSignal))
    session.execute(delete(CollectionRun))
    session.execute(delete(CollectionJob))
    session.execute(delete(ResearchTaskEvent))
    session.execute(delete(ResearchWorkerHeartbeat))
    session.execute(delete(ResearchScheduleConfig))
    session.execute(delete(ResearchProviderQuotaPeriod))
    session.execute(delete(ResearchBatch))
    session.execute(delete(ResearchReport))
    session.execute(delete(ResearchClaimCitation))
    session.execute(delete(ResearchCitation))
    session.execute(delete(ResearchSource))
    session.execute(delete(ResearchClaim))
    session.execute(delete(ResearchTask))
    session.execute(delete(Supplier))
    session.execute(delete(RuleDimensionConfig))
    session.flush()

    # 测试不依赖 prod 种子：缺失时 seed 必要的 DataSource（事务回滚，prod 库不被污染）。
    # 当前仅 signals/import 端点需要 manual-json。生产已下线此信道，测试保留。
    manual_source = session.scalar(
        select(DataSource).where(DataSource.code == "manual-json")
    )
    test_validity_policy = {
        "mode": "fixed_days",
        "fixed_days": 3650,
    }
    if manual_source is None:
        now = datetime.now(UTC)
        session.add(
            DataSource(
                id=1_000_000,
                code="manual-json",
                name="标准 JSON 手工导入",
                source_type="manual",
                credibility=50,
                enabled=True,
                adapter_status="builtin",
                adapter_version=0,
                auth_type="none",
                login_config={},
                adapter_config={},
                validity_policy=test_validity_policy,
                created_at=now,
                updated_at=now,
            )
        )
    else:
        manual_source.validity_policy = test_validity_policy
    session.flush()

    try:
        yield session
    finally:
        session.close()
        outer_transaction.rollback()
        connection.close()


def authenticate_client(
    test_client: TestClient,
    db_session: Session,
    *,
    role: str = "platform_admin",
    username: str = "test-platform-admin",
) -> User:
    user = User(
        username=username,
        password_hash="not-used-by-test-session",
        display_name=username,
        role=role,
        status="active",
    )
    db_session.add(user)
    db_session.commit()
    token = create_session(db_session, user=user)
    csrf_token = csrf_token_for_session(token)
    test_client.cookies.set(SESSION_COOKIE_NAME, token)
    test_client.cookies.set(CSRF_COOKIE_NAME, csrf_token)
    test_client.headers["Origin"] = "http://testserver"
    test_client.headers["X-CSRF-Token"] = csrf_token
    return user


@pytest.fixture
def client(
    db_session: Session, request: pytest.FixtureRequest
) -> Generator[TestClient]:
    def override_session() -> Generator[Session]:
        yield db_session

    app.dependency_overrides[get_session] = override_session
    with TestClient(app) as test_client:
        if request.path.name != "test_auth.py":
            authenticate_client(test_client, db_session)
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture
def auth_as(
    client: TestClient, db_session: Session
) -> Callable[[str, str], User]:
    def authenticate(role: str, username: str) -> User:
        client.cookies.clear()
        client.headers.pop("X-CSRF-Token", None)
        return authenticate_client(
            client, db_session, role=role, username=username
        )

    return authenticate


@pytest.fixture
def workbook_factory() -> Callable[..., bytes]:
    def build(
        *,
        supplier_code: str = "SUP-0001",
        legal_name: str = "测试供应商有限公司",
        enabled: bool = True,
        latitude: object = 31.2304,
        longitude: object = 121.4737,
        industry: str | None = None,
        raw_materials: str | None = None,
    ) -> bytes:
        workbook = load_workbook(BytesIO(create_template()))
        workbook[SHEET_SUPPLIERS].append(
            [
                supplier_code,
                legal_name,
                "CN",
                "91310000TEST00001",
                "上海市浦东新区测试登记路1号",
                industry,
                raw_materials,
                "测试供应商;Test Supplier",
                enabled,
            ]
        )
        workbook[SHEET_SITES].append(
            [
                supplier_code,
                "上海工厂",
                "CN",
                "上海市",
                "上海市",
                "浦东新区",
                "上海市浦东新区测试路1号",
                latitude,
                longitude,
            ]
        )
        workbook[SHEET_PRODUCTS].append(
            [supplier_code, "精密零部件", "零部件;精密加工"]
        )
        output = BytesIO()
        workbook.save(output)
        return output.getvalue()

    return build
