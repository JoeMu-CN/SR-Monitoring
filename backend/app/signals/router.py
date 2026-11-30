import hashlib
from datetime import UTC, datetime
from typing import Annotated, Literal
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session
from sqlalchemy.sql.elements import ColumnElement

from app.agent.tyc_batch import (
    TycBatchError,
    TycBatchNotTianyancha,
    TycBatchSupplierNotFound,
    run_tyc_supplier,
)
from app.auth.models import User
from app.auth.security import (
    PERM_BUSINESS_AUDIT_VIEW,
    PERM_COLLECTION_TRIGGER,
    PERM_RULE_MANAGE,
    PERM_SIGNAL_IMPORT,
    PERM_SOURCE_MANAGE,
    PERM_SOURCE_STATUS_VIEW,
    require_permission,
    verify_csrf,
)
from app.database import get_session
from app.risks.query_validity import valid_signal_condition as _valid_signal_condition
from app.signals.adapter import (
    MAX_FILE_BYTES,
    ManualJsonAdapter,
    SignalFileValidationError,
    SourceAdapter,
)
from app.signals.declarative import (
    AdapterSpec,
    DeclarativeSourceAdapter,
    preview_adapter,
)
from app.signals.ingestion import (
    LifecycleAuthority,
    SignalIngestion,
    SignalIngestionError,
    persist_signal_ingestions,
)
from app.signals.jobs import ACTIVE_STATUSES, enqueue_collection_job
from app.signals.models import (
    CollectionJob,
    CollectionRun,
    DataSource,
    DataSourceAuditLog,
    RawSignal,
    SourceHostAccess,
)
from app.signals.relevance import (
    FILTER_CONFIG_KEY,
    invalidate_filter_rules_cache,
    load_filter_rules,
)
from app.signals.schemas import (
    AdapterPreviewRequest,
    AdapterPreviewResponse,
    CollectionJobAccepted,
    CollectionJobRead,
    CollectionRunListResponse,
    CollectionRunRead,
    DataSourceAuditLogListResponse,
    DataSourceAuditLogRead,
    DataSourceRead,
    DataSourceSummaryRead,
    DataSourceUpdate,
    DataSourceWrite,
    SignalFilterConfigRead,
    SignalFilterConfigUpdate,
    SignalImportSummary,
    SourceSignalDetailRead,
    SourceSignalListResponse,
    SourceSignalRead,
    SourceSignalSourceRead,
    SourceValidityPolicy,
    SourceValidityPolicyRead,
    TycBatchRunRead,
)
from app.signals.secret_store import decrypt_secret, encrypt_secret
from app.signals.service import SourceNotCollectable
from app.signals.sources import (
    BisEntityListAdapter,
    CommodityFuturesAdapter,
    CustomsAnnouncementAdapter,
    EuComplianceAdapter,
    EuOfficialJournalAdapter,
    FmprcPressAdapter,
    FxRatesAdapter,
    MeeAnnouncementAdapter,
    MofcomEntityDetailAdapter,
    NmcBulletinAdapter,
    NmcWeatherAdapter,
    OfacSdnAdapter,
    PbcLprAdapter,
    PullSourceAdapter,
    SemiconductorIndexAdapter,
    SourceFetchError,
    SseShippingAdapter,
    StatsPmiAdapter,
    UflpaEntityAdapter,
    UsgsEarthquakeAdapter,
    WtoNewsAdapter,
)
from app.signals.tyc_report_views import (
    MAX_RAW_DATA_BYTES,
    SUMMARY_MAX_CHARS,
    build_detail_content,
    clip_text,
    derive_summary,
    extract_report,
    raw_data_json_bytes,
)

router = APIRouter(prefix="/api/v1", tags=["风险信号"])
SessionDependency = Annotated[Session, Depends(get_session)]
SourceStatusView = Annotated[User, Depends(require_permission(PERM_SOURCE_STATUS_VIEW))]
SourceManage = Annotated[User, Depends(require_permission(PERM_SOURCE_MANAGE))]
CollectionTrigger = Annotated[User, Depends(require_permission(PERM_COLLECTION_TRIGGER))]
SignalImport = Annotated[User, Depends(require_permission(PERM_SIGNAL_IMPORT))]
BusinessAuditView = Annotated[User, Depends(require_permission(PERM_BUSINESS_AUDIT_VIEW))]
RuleManage = Annotated[User, Depends(require_permission(PERM_RULE_MANAGE))]
CsrfGuard = Annotated[None, Depends(verify_csrf)]
adapter: SourceAdapter = ManualJsonAdapter()
SOURCE_SIGNAL_PAGE_SIZE = 20


def _validate_schedule(schedule: str | None) -> None:
    if schedule is None:
        return
    if len(schedule.split()) != 5:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="调度周期必须是 5 段 cron 表达式（分 时 日 月 周）",
        )


def _api_key_fields(api_key: str | None) -> dict[str, str | None]:
    if not api_key:
        return {}
    value = api_key.strip()
    return {
        "api_key_hash": hashlib.sha256(value.encode("utf-8")).hexdigest(),
        "api_key_last4": value[-4:],
        "api_key_encrypted": encrypt_secret(value),
    }


def _source_has_secret(source: DataSource, pending: dict[str, object]) -> bool:
    """信息源是否有可用运行密钥：刚加密的待写入密文或已存且可解密的密文。"""
    if pending.get("api_key_encrypted"):
        return True
    if source.api_key_encrypted:
        return decrypt_secret(source.api_key_encrypted) is not None
    return False


def _sanitize_login_config(config: dict[str, object] | None) -> dict[str, object]:
    sensitive = {"password", "secret", "token", "api_key", "apikey", "client_secret"}

    def clean(value: object, key: str | None = None) -> object:
        if key and key.lower() in sensitive:
            return "***"
        if isinstance(value, dict):
            return {
                str(child_key): clean(child_value, str(child_key))
                for child_key, child_value in value.items()
            }
        if isinstance(value, list):
            return [clean(item) for item in value]
        return value

    return clean(config) if config else {}  # type: ignore[return-value]


def _audit(
    session: Session,
    *,
    source_id: int | None,
    action: str,
    changes: dict[str, object],
    actor: User,
) -> None:
    session.add(
        DataSourceAuditLog(
            source_id=source_id,
            action=action,
            actor_role=actor.role,
            actor_id=str(actor.id),
            changes=changes,
        )
    )


def _stored_validity_policy(
    policy: SourceValidityPolicy | None,
) -> dict[str, str | int | bool | None] | None:
    """为任务 2 的受约束 JSONB 保存已规范化策略。"""
    if policy is None:
        return None
    return policy.model_dump(mode="json", exclude_none=True)


def _source_validity_policy_version(source: DataSource) -> str | None:
    """读取存量策略版本；兼容任务 2 写入但尚未带版本的记录。"""
    if source.validity_policy is None:
        return None
    stored = SourceValidityPolicyRead.model_validate(source.validity_policy)
    return stored.version or stored.fingerprint()


def _serialize_source(
    source: DataSource,
    session: Session | None = None,
    *,
    now_utc: datetime,
) -> DataSourceRead:
    payload = DataSourceRead.model_validate(source)
    policy_version = _source_validity_policy_version(source)
    if payload.validity_policy is not None:
        payload = payload.model_copy(
            update={
                "validity_policy": payload.validity_policy.model_copy(
                    update={"version": policy_version}
                ),
                "validity_policy_version": policy_version,
            }
        )
    effective_endpoint = source.endpoint_url
    if source.code == NmcWeatherAdapter.source_code:
        effective_endpoint = NmcWeatherAdapter.endpoint
    elif source.code == OfacSdnAdapter.source_code:
        effective_endpoint = OfacSdnAdapter.endpoint
    endpoint_host = (
        (urlparse(effective_endpoint).hostname or "").lower() if effective_endpoint else ""
    )
    access = session.get(SourceHostAccess, endpoint_host) if session and endpoint_host else None
    if access:
        access_status = "ready"
        if access.cooldown_until and access.cooldown_until > now_utc:
            access_status = "cooldown"
        elif access.lease_until and access.lease_until > now_utc:
            access_status = "busy"
        elif access.next_request_at and access.next_request_at > now_utc:
            access_status = "throttled"
        payload = payload.model_copy(
            update={
                "access_status": access_status,
                "access_cooldown_until": access.cooldown_until,
                "access_last_http_status": access.last_http_status,
                "access_last_error_kind": access.last_error_kind,
                "endpoint_url": effective_endpoint,
            }
        )
    elif effective_endpoint != source.endpoint_url:
        payload = payload.model_copy(update={"endpoint_url": effective_endpoint})
    if source.code == "tianyancha":
        # 运行密钥以信息源控制台加密存库为唯一来源。
        # 只覆盖密钥展示字段，继续执行下方通用计数逻辑，不因密钥分支漏掉记录数。
        db_configured = (
            source.api_key_encrypted is not None
            and decrypt_secret(source.api_key_encrypted) is not None
        )
        payload = payload.model_copy(
            update={
                "api_key_configured": db_configured,
                "api_key_hint": payload.api_key_hint if db_configured else None,
            }
        )
    if session is not None:
        total_signals = session.scalar(
            select(func.count()).select_from(RawSignal).where(
                RawSignal.source_id == source.id
            )
        ) or 0
        valid_signals = session.scalar(
            select(func.count()).select_from(RawSignal).where(
                RawSignal.source_id == source.id,
                _valid_signal_condition(source, now_utc=now_utc),
            )
        ) or 0
        payload = payload.model_copy(
            update={
                "total_signal_count": int(total_signals),
                "valid_signal_count": int(valid_signals),
            }
        )
    return payload


def _serialize_source_summary(
    source: DataSource,
    session: Session | None = None,
    *,
    now_utc: datetime,
) -> DataSourceSummaryRead:
    return DataSourceSummaryRead.model_validate(
        _serialize_source(source, session, now_utc=now_utc)
    )


def build_pull_adapter(source: DataSource | str) -> PullSourceAdapter:
    """按信息源编码构建拉取式适配器；不支持时抛 SourceNotCollectable。"""
    source_code = source.code if isinstance(source, DataSource) else source
    if source_code == NmcWeatherAdapter.source_code:
        return NmcWeatherAdapter()
    if source_code == NmcBulletinAdapter.source_code:
        return NmcBulletinAdapter()
    if source_code == OfacSdnAdapter.source_code:
        return OfacSdnAdapter()
    if source_code == EuOfficialJournalAdapter.source_code:
        return EuOfficialJournalAdapter()
    if source_code == EuComplianceAdapter.source_code:
        return EuComplianceAdapter()
    if source_code == UflpaEntityAdapter.source_code:
        return UflpaEntityAdapter()
    if source_code == BisEntityListAdapter.source_code:
        return BisEntityListAdapter()
    if source_code == CommodityFuturesAdapter.source_code:
        return CommodityFuturesAdapter()
    if source_code == SemiconductorIndexAdapter.source_code:
        return SemiconductorIndexAdapter()
    if source_code == PbcLprAdapter.source_code:
        return PbcLprAdapter()
    if source_code == StatsPmiAdapter.source_code:
        return StatsPmiAdapter()
    if source_code == MeeAnnouncementAdapter.source_code:
        return MeeAnnouncementAdapter()
    if source_code == WtoNewsAdapter.source_code:
        return WtoNewsAdapter()
    if source_code == CustomsAnnouncementAdapter.source_code:
        return CustomsAnnouncementAdapter()
    if source_code == MofcomEntityDetailAdapter.source_code:
        return MofcomEntityDetailAdapter()
    if source_code == FxRatesAdapter.source_code:
        return FxRatesAdapter()
    if source_code == SseShippingAdapter.source_code:
        return SseShippingAdapter()
    if source_code == FmprcPressAdapter.source_code:
        return FmprcPressAdapter()
    if source_code == UsgsEarthquakeAdapter.source_code:
        return UsgsEarthquakeAdapter()
    if isinstance(source, DataSource) and source.adapter_status == "published":
        try:
            spec = AdapterSpec.model_validate(source.adapter_config)
        except ValidationError as exc:
            raise SourceNotCollectable(f"信息源 {source_code} 的适配器配置无效") from exc
        return DeclarativeSourceAdapter(
            source_code,
            spec,
            auth_type=source.auth_type,
            credential_ref=source.credential_ref,
            login_config=source.login_config,
        )
    raise SourceNotCollectable(f"信息源 {source_code} 不支持手动拉取采集")


def _adapter_spec(config: dict[str, object] | None) -> AdapterSpec | None:
    if config is None:
        return None
    try:
        return AdapterSpec.model_validate(config)
    except ValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"message": "适配器配置无效", "errors": exc.errors(include_url=False)},
        ) from exc


def get_manual_source(session: Session) -> DataSource:
    source = session.scalar(select(DataSource).where(DataSource.code == adapter.source_code))
    if source is None or not source.enabled:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="手工 JSON 信息源不可用",
        )
    return source


def start_run(session: Session, source_id: int) -> CollectionRun:
    run = CollectionRun(source_id=source_id, status="running")
    session.add(run)
    session.commit()
    session.refresh(run)
    return run


def fail_run(session: Session, run_id: int, message: str) -> None:
    session.rollback()
    run = session.get(CollectionRun, run_id)
    if run is not None:
        run.status = "failed"
        run.finished_at = datetime.now(UTC)
        run.error = message[:2000]
        session.commit()


@router.get("/sources", response_model=list[DataSourceSummaryRead])
def list_sources(
    session: SessionDependency, _user: SourceStatusView
) -> list[DataSourceSummaryRead]:
    now_utc = datetime.now(UTC)
    return [
        _serialize_source_summary(source, session, now_utc=now_utc)
        for source in session.scalars(select(DataSource).order_by(DataSource.id))
    ]


@router.get("/sources/admin", response_model=list[DataSourceRead])
def list_sources_admin(
    session: SessionDependency, _user: SourceManage
) -> list[DataSourceRead]:
    now_utc = datetime.now(UTC)
    return [
        _serialize_source(source, session, now_utc=now_utc)
        for source in session.scalars(select(DataSource).order_by(DataSource.id))
    ]


#: 详情摘要上限（字符）：详情可展示比列表更完整的 AI 摘要；写入侧已按 1000 截断，
#: 这里只对派生摘要与历史异常值做兜底。
DETAIL_SUMMARY_MAX_CHARS = 1000


def _signal_summary(signal: RawSignal, *, limit: int) -> str:
    """摘要优先用 AI 自然语言摘要，缺失时回退 raw_data/content 派生摘要。"""
    summary = signal.ai_summary or derive_summary(signal.raw_data, signal.content)
    return clip_text(summary, limit)


def _signal_list_read(signal: RawSignal) -> SourceSignalRead:
    """列表视图：AI 摘要优先并按列表长度截断，不暴露 raw_data。"""
    return SourceSignalRead.model_validate(signal).model_copy(
        update={"summary": _signal_summary(signal, limit=SUMMARY_MAX_CHARS)}
    )


def _signal_detail_read(signal: RawSignal) -> SourceSignalDetailRead:
    """详情视图：仅当 raw_data 未超 256KB 且可解析为报告时返回 report。"""
    truncated = raw_data_json_bytes(signal.raw_data) > MAX_RAW_DATA_BYTES
    report = None if truncated else extract_report(signal.raw_data)
    return SourceSignalDetailRead.model_validate(signal).model_copy(
        update={
            "summary": _signal_summary(signal, limit=DETAIL_SUMMARY_MAX_CHARS),
            "content": build_detail_content(signal.content, truncated=truncated),
            "report": report,
            "report_truncated": truncated,
        }
    )


@router.get("/sources/{source_id}/signals", response_model=SourceSignalListResponse)
def list_source_signals(
    source_id: int,
    session: SessionDependency,
    _user: SourceStatusView,
    scope: Annotated[Literal["valid", "all"], Query()] = "valid",
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = SOURCE_SIGNAL_PAGE_SIZE,
) -> SourceSignalListResponse:
    now_utc = datetime.now(UTC)
    source = session.get(DataSource, source_id)
    if source is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="信息源不存在",
        )

    filters: list[ColumnElement[bool]] = [RawSignal.source_id == source.id]
    if scope == "valid":
        filters.append(_valid_signal_condition(source, now_utc=now_utc))

    total = session.scalar(
        select(func.count()).select_from(RawSignal).where(*filters)
    ) or 0
    signals = list(
        session.scalars(
            select(RawSignal)
            .where(*filters)
            .order_by(
                RawSignal.collected_at.desc(),
                RawSignal.id.desc(),
            )
            .limit(limit)
            .offset(offset)
        )
    )
    return SourceSignalListResponse(
        source=SourceSignalSourceRead.model_validate(source),
        items=[_signal_list_read(signal) for signal in signals],
        total=int(total),
        limit=limit,
        offset=offset,
    )


@router.get(
    "/sources/{source_id}/signals/{signal_id}",
    response_model=SourceSignalDetailRead,
)
def get_source_signal_detail(
    source_id: int,
    signal_id: int,
    session: SessionDependency,
    _user: SourceStatusView,
) -> SourceSignalDetailRead:
    """单条采集记录详情：严格限定 signal 属于 source，否则 404。"""
    signal = session.scalar(
        select(RawSignal).where(
            RawSignal.id == signal_id,
            RawSignal.source_id == source_id,
        )
    )
    if signal is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="采集记录不存在",
        )
    return _signal_detail_read(signal)


@router.get("/sources/audit-logs", response_model=DataSourceAuditLogListResponse)
def list_source_audit_logs(
    session: SessionDependency,
    _user: BusinessAuditView,
    source_id: int | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> DataSourceAuditLogListResponse:
    filters = [DataSourceAuditLog.source_id == source_id] if source_id is not None else []
    total = session.scalar(
        select(func.count()).select_from(DataSourceAuditLog).where(*filters)
    ) or 0
    items = list(
        session.scalars(
            select(DataSourceAuditLog)
            .where(*filters)
            .order_by(DataSourceAuditLog.created_at.desc(), DataSourceAuditLog.id.desc())
            .limit(limit)
            .offset(offset)
        )
    )
    return DataSourceAuditLogListResponse(
        items=[DataSourceAuditLogRead.model_validate(item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post("/sources", response_model=DataSourceRead, status_code=status.HTTP_201_CREATED)
def create_source(
    payload: DataSourceWrite,
    session: SessionDependency,
    user: SourceManage,
    _csrf: CsrfGuard,
) -> DataSourceRead:
    _validate_schedule(payload.schedule)
    spec = _adapter_spec(payload.adapter_config)
    if payload.enabled:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="新信息源必须先保存并发布适配器，创建时不得启用",
        )
    if session.scalar(select(DataSource).where(DataSource.code == payload.code)) is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="信息源编码已存在")
    source = DataSource(
        code=payload.code,
        name=payload.name,
        source_type=payload.source_type,
        credibility=payload.credibility,
        schedule=payload.schedule,
        endpoint_url=(
            spec.request.url
            if spec
            else str(payload.endpoint_url) if payload.endpoint_url else None
        ),
        auth_type=payload.auth_type,
        login_config=_sanitize_login_config(payload.login_config),
        credential_ref=payload.credential_ref,
        description=payload.description,
        adapter_config=spec.model_dump(mode="json") if spec else {},
        adapter_status="draft" if spec else "unconfigured",
        enabled=payload.enabled,
        signal_validity_days=payload.signal_validity_days,
        validity_policy=_stored_validity_policy(payload.validity_policy),
        **_api_key_fields(payload.api_key),
    )
    session.add(source)
    session.flush()
    _audit(
        session,
        source_id=source.id,
        action="created",
        actor=user,
        changes={
            "code": source.code,
            "name": source.name,
            "source_type": source.source_type,
            "validity_policy": "configured" if source.validity_policy else "not_configured",
            "validity_policy_version": _source_validity_policy_version(source),
            "applies_to": "new_signals_only",
        },
    )
    session.commit()
    session.refresh(source)
    return _serialize_source(source, session, now_utc=datetime.now(UTC))


@router.put("/sources/{source_id}", response_model=DataSourceRead)
def update_source(
    source_id: int,
    payload: DataSourceUpdate,
    session: SessionDependency,
    user: SourceManage,
    _csrf: CsrfGuard,
) -> DataSourceRead:
    now_utc = datetime.now(UTC)
    source = session.get(DataSource, source_id)
    if source is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="信息源不存在")
    _validate_schedule(payload.schedule)
    changes: dict[str, object] = {}
    update_values = payload.model_dump(exclude_unset=True, exclude={"api_key"})
    validity_policy_requested = bool(
        payload.model_fields_set & {"signal_validity_days", "validity_policy"}
    )
    if validity_policy_requested:
        update_values["validity_policy"] = _stored_validity_policy(payload.validity_policy)
    if "adapter_config" in update_values and update_values["adapter_config"] is not None:
        spec = _adapter_spec(update_values["adapter_config"])
        assert spec is not None
        update_values["adapter_config"] = spec.model_dump(mode="json")
        update_values["endpoint_url"] = spec.request.url
        update_values["adapter_status"] = "draft"
        update_values["adapter_published_at"] = None
        update_values["enabled"] = False
        changes["adapter_config"] = "updated"
    elif update_values.get("adapter_config") is None:
        update_values.pop("adapter_config", None)
    requested_enabled = update_values.get("enabled")
    resulting_status = str(update_values.get("adapter_status") or source.adapter_status)
    is_external_tool = (
        str(update_values.get("source_type") or source.source_type) == "external_tool"
    )
    if "api_key" in payload.model_fields_set:
        # 先写入本次待更新的密钥字段，使单次 PUT {api_key, enabled:true} 的启用门禁可判定
        update_values.update(
            _api_key_fields(payload.api_key)
            if payload.api_key
            else {
                "api_key_hash": None,
                "api_key_last4": None,
                "api_key_encrypted": None,
            }
        )
        changes["api_key"] = "updated" if payload.api_key else "cleared"
    if requested_enabled is True:
        if is_external_tool:
            # 按需外部核查工具：不要求适配器发布，但必须已有运行密钥
            if not _source_has_secret(source, update_values):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="未配置运行密钥，不能启用",
                )
        elif resulting_status not in {"builtin", "published"}:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="信息源适配器尚未发布，不能启用",
            )
    if "login_config" in update_values:
        update_values["login_config"] = _sanitize_login_config(update_values["login_config"])
    if "endpoint_url" in update_values and update_values["endpoint_url"] is not None:
        update_values["endpoint_url"] = str(update_values["endpoint_url"])
    for key, value in update_values.items():
        if key == "api_key":
            continue
        if getattr(source, key) != value:
            # adapter_config 以标记形式记录；密文只落库不进审计日志
            if key not in {"adapter_config", "api_key_encrypted"}:
                changes[key] = value
            setattr(source, key, value)
    if validity_policy_requested and "validity_policy" in changes:
        policy_version = _source_validity_policy_version(source)
        changes["validity_policy"] = "updated" if policy_version else "cleared"
        changes["validity_policy_version"] = policy_version
        changes["applies_to"] = "new_signals_only"
    if not changes:
        return _serialize_source(source, session, now_utc=now_utc)
    _audit(session, source_id=source.id, action="updated", actor=user, changes=changes)
    session.commit()
    session.refresh(source)
    return _serialize_source(source, session, now_utc=now_utc)


@router.post("/sources/preview", response_model=AdapterPreviewResponse)
async def preview_source_adapter(
    payload: AdapterPreviewRequest,
    _user: SourceManage,
    _csrf: CsrfGuard,
) -> AdapterPreviewResponse:
    spec = _adapter_spec(payload.adapter_config)
    assert spec is not None
    try:
        preview = await preview_adapter(
            payload.source_code,
            spec,
            auth_type=payload.auth_type,
            credential_ref=payload.credential_ref,
            login_config=_sanitize_login_config(payload.login_config),
        )
    except SourceFetchError as exc:
        if exc.error_kind == "deferred":
            # 受控延后：可重试的稳定 409，不冒充实时预览失败（502）。
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"code": "collection_deferred", "message": f"实时预览延后: {exc}"},
            ) from exc
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"实时预览失败: {exc}",
        ) from exc
    return AdapterPreviewResponse(fetched_count=preview.fetched_count, items=preview.items)


@router.post("/sources/{source_id}/publish", response_model=DataSourceRead)
async def publish_source_adapter(
    source_id: int,
    session: SessionDependency,
    user: SourceManage,
    _csrf: CsrfGuard,
) -> DataSourceRead:
    source = session.get(DataSource, source_id)
    if source is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="信息源不存在")
    spec = _adapter_spec(source.adapter_config)
    if spec is None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="信息源没有适配器草稿")
    try:
        await preview_adapter(
            source.code,
            spec,
            auth_type=source.auth_type,
            credential_ref=source.credential_ref,
            login_config=source.login_config,
        )
    except SourceFetchError as exc:
        if exc.error_kind == "deferred":
            # 受控延后：不是验证失败，不得误标 invalid/停用；审计延期并返回 409。
            _audit(
                session,
                source_id=source.id,
                action="adapter_validation_deferred",
                actor=user,
                changes={"message": str(exc)[:500], "error_kind": exc.error_kind},
            )
            session.commit()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"code": "collection_deferred", "message": f"发布前验证延后: {exc}"},
            ) from exc
        if not exc.error_kind:
            source.adapter_status = "invalid"
            source.enabled = False
        _audit(
            session,
            source_id=source.id,
            action=("adapter_access_blocked" if exc.error_kind else "adapter_validation_failed"),
            actor=user,
            changes={"message": str(exc)[:500], "error_kind": exc.error_kind},
        )
        session.commit()
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"发布前实时验证失败: {exc}",
        ) from exc
    source.adapter_status = "published"
    source.adapter_version += 1
    source.adapter_published_at = datetime.now(UTC)
    source.enabled = False
    _audit(
        session,
        source_id=source.id,
        action="adapter_published",
        actor=user,
        changes={"adapter_version": source.adapter_version, "enabled": False},
    )
    session.commit()
    session.refresh(source)
    return _serialize_source(source, session, now_utc=datetime.now(UTC))


@router.delete("/sources/{source_id}", response_model=dict[str, object])
def delete_source(
    source_id: int,
    session: SessionDependency,
    user: SourceManage,
    _csrf: CsrfGuard,
) -> dict[str, object]:
    source = session.get(DataSource, source_id)
    if source is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="信息源不存在")
    has_history = bool(
        session.scalar(
            select(func.count())
            .select_from(CollectionRun)
            .where(CollectionRun.source_id == source_id)
        )
        or session.scalar(
            select(func.count()).select_from(RawSignal).where(RawSignal.source_id == source_id)
        )
    )
    if has_history:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="信息源已有采集或风险信号历史，请改为停用以保留证据链",
        )
    code = source.code
    _audit(
        session,
        source_id=source.id,
        action="deleted",
        actor=user,
        changes={"code": code},
    )
    session.delete(source)
    session.commit()
    return {"deleted": True, "id": source_id, "code": code}


@router.get("/collection-runs", response_model=CollectionRunListResponse)
def list_collection_runs(
    session: SessionDependency,
    _user: SourceStatusView,
    source_id: int | None = None,
    run_status: Annotated[str | None, Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> CollectionRunListResponse:
    filters = []
    if source_id is not None:
        filters.append(CollectionRun.source_id == source_id)
    if run_status is not None:
        if run_status not in {"running", "succeeded", "failed"}:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="状态必须是 running、succeeded 或 failed",
            )
        filters.append(CollectionRun.status == run_status)

    total = (
        session.scalar(select(func.count()).select_from(CollectionRun).where(*filters)) or 0
    )
    items = list(
        session.scalars(
            select(CollectionRun)
            .where(*filters)
            .order_by(CollectionRun.started_at.desc(), CollectionRun.id.desc())
            .limit(limit)
            .offset(offset)
        )
    )
    return CollectionRunListResponse(
        items=[CollectionRunRead.model_validate(item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post("/signals/import", response_model=SignalImportSummary)
async def import_signals(
    session: SessionDependency,
    file: Annotated[UploadFile, File(description="标准 UTF-8 JSON 风险信号文件")],
    user: SignalImport,
    _csrf: CsrfGuard,
) -> SignalImportSummary:
    source = get_manual_source(session)
    run = start_run(session, source.id)
    try:
        filename = file.filename or ""
        if not filename.lower().endswith(".json"):
            raise SignalFileValidationError(
                [{"path": "文件", "message": "只支持 .json 文件"}]
            )
        data = await file.read(MAX_FILE_BYTES + 1)
        signals = adapter.parse(data)
        collected_at = datetime.now(UTC)
        created = persist_signal_ingestions(
            session,
            [
                SignalIngestion(
                    source=source,
                    signal=signal,
                    fingerprint=adapter.fingerprint(signal),
                    dedup_key=adapter.dedup_key(signal),
                    collected_at=collected_at,
                    authority=LifecycleAuthority(user.role, str(user.id)),
                )
                for signal in signals
            ],
        )
        stored_run = session.get(CollectionRun, run.id)
        assert stored_run is not None
        stored_run.status = "succeeded"
        stored_run.finished_at = datetime.now(UTC)
        stored_run.fetched_count = len(signals)
        stored_run.created_count = created
        stored_run.duplicate_count = len(signals) - created
        session.commit()
    except (SignalFileValidationError, SignalIngestionError) as exc:
        errors = (
            exc.errors
            if isinstance(exc, SignalFileValidationError)
            else [{"path": "signals", "message": str(exc)}]
        )
        fail_run(session, run.id, str(errors))
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"errors": errors},
        ) from exc
    except SQLAlchemyError as exc:
        fail_run(session, run.id, "数据库写入失败")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="风险信号导入失败",
        ) from exc

    return SignalImportSummary(
        run_id=run.id,
        fetched_signals=len(signals),
        created_signals=created,
        duplicate_signals=len(signals) - created,
    )


@router.get("/sources/collection-jobs/{job_id}", response_model=CollectionJobRead)
def get_collection_job(
    job_id: int,
    session: SessionDependency,
    _user: SourceStatusView,
) -> CollectionJob:
    """轮询手动采集任务状态；终态返回 result/error。"""
    job = session.get(CollectionJob, job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="采集任务不存在")
    return job


def _ensure_no_active_collection_job(session: Session, *, source_id: int | None) -> None:
    """活动任务互斥：全量任务全局唯一，单源任务按来源唯一。"""
    active_all = session.scalar(
        select(CollectionJob.id)
        .where(
            CollectionJob.kind == "all",
            CollectionJob.status.in_(ACTIVE_STATUSES),
        )
        .limit(1)
    )
    if active_all is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "collection_running",
                "message": "已有全量刷新任务正在执行，请稍候再试",
            },
        )
    if source_id is None:
        return
    active_single = session.scalar(
        select(CollectionJob.id)
        .where(
            CollectionJob.kind == "single",
            CollectionJob.status.in_(ACTIVE_STATUSES),
            CollectionJob.source_id == source_id,
        )
        .limit(1)
    )
    if active_single is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "collection_running",
                "message": "该信息源正在刷新，请稍候",
            },
        )


def _enqueue_collection_job(session: Session, job: CollectionJob) -> None:
    """提交后台执行；提交失败时把任务收敛为失败，不留下永久 queued。"""
    try:
        enqueue_collection_job(job.id)
    except Exception as exc:  # noqa: BLE001 —— 线程池不可用时明确失败
        job.status = "failed"
        job.error = "采集任务排队失败"
        job.finished_at = datetime.now(UTC)
        session.commit()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="采集任务排队失败，请稍后重试",
        ) from exc


@router.post(
    "/sources/{source_id}/run",
    response_model=CollectionJobAccepted,
    status_code=status.HTTP_202_ACCEPTED,
)
def run_source_collection(
    source_id: int,
    session: SessionDependency,
    _user: CollectionTrigger,
    _csrf: CsrfGuard,
) -> CollectionJobAccepted:
    """入队一次单源采集并立即返回 job id（仅支持 HTTP 拉取式信息源）。

    采集在后台线程执行：客户端断开或切换页面不会中断；进度/结果通过
    ``GET /sources/collection-jobs/{job_id}`` 轮询。
    """
    source = session.get(DataSource, source_id)
    if source is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="信息源不存在")
    if not source.enabled:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="信息源已停用"
        )
    try:
        build_pull_adapter(source)
    except SourceNotCollectable as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    _ensure_no_active_collection_job(session, source_id=source.id)
    job = CollectionJob(
        kind="single",
        status="queued",
        source_id=source.id,
        source_ids=[source.id],
        total=1,
    )
    session.add(job)
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "collection_running", "message": "该信息源正在刷新，请稍候"},
        ) from exc
    session.refresh(job)
    _enqueue_collection_job(session, job)
    return CollectionJobAccepted(
        job_id=job.id, kind="single", status=job.status, source_id=job.source_id
    )


@router.post(
    "/sources/run-all",
    response_model=CollectionJobAccepted,
    status_code=status.HTTP_202_ACCEPTED,
)
def run_all_sources_collection(
    session: SessionDependency,
    _user: CollectionTrigger,
    _csrf: CsrfGuard,
) -> CollectionJobAccepted:
    """入队一次全量采集并立即返回 job id（串行执行，单源失败不阻塞其余）。

    覆盖范围为启用中的 HTTP 拉取式信息源；外部工具与 manual-json 不参与。
    """
    _ensure_no_active_collection_job(session, source_id=None)
    sources = session.scalars(
        select(DataSource)
        .where(DataSource.enabled.is_(True))
        .order_by(DataSource.id)
    )
    source_ids = [
        source.id
        for source in sources
        if source.source_type != "external_tool" and source.code != "manual-json"
    ]
    job = CollectionJob(
        kind="all",
        status="queued",
        source_id=None,
        source_ids=source_ids,
        total=len(source_ids),
    )
    session.add(job)
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "collection_running",
                "message": "已有全量刷新任务正在执行，请稍候再试",
            },
        ) from exc
    session.refresh(job)
    _enqueue_collection_job(session, job)
    return CollectionJobAccepted(
        job_id=job.id, kind="all", status=job.status, source_id=None
    )


@router.post("/sources/{source_id}/run-tyc-batch", response_model=TycBatchRunRead)
def run_tyc_batch_collection(
    source_id: int,
    supplier_id: Annotated[int, Query()],
    session: SessionDependency,
    _user: CollectionTrigger,
    _csrf: CsrfGuard,
) -> TycBatchRunRead:
    """手动核查单个启用供应商：同步跑 ≤C 次工具并返回逐工具计数。

    稳定契约：缺/非法 supplier_id 422；source 不存在 404；非天眼查 422；
    供应商不存在或未启用 404；信息源未启用、密钥/起始额度不可用、批次运行中
    409（结构化 detail：code/message/上下文，含剩余额度）；中途额度耗尽仍
    返回 200 汇总并标记 quota_exhausted。
    """
    source = session.get(DataSource, source_id)
    if source is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="信息源不存在")
    try:
        result = run_tyc_supplier(session, source, supplier_id=supplier_id)
    except TycBatchNotTianyancha as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    except TycBatchSupplierNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc
    except TycBatchError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": exc.code, "message": str(exc), **exc.context},
        ) from exc
    return TycBatchRunRead.model_validate(result)


# ---- 信号过滤规则配置（signal-filter，运营可自主维护） ----

@router.get("/signals/filter-config", response_model=SignalFilterConfigRead)
def get_filter_config(
    session: SessionDependency, _user: SourceStatusView
) -> SignalFilterConfigRead:
    """读取生效中的信号过滤规则（DB 覆盖合并代码默认值）。"""
    from app.risks.models import RuleDimensionConfig

    rules = load_filter_rules(session)
    row = session.scalar(
        select(RuleDimensionConfig).where(
            RuleDimensionConfig.key == FILTER_CONFIG_KEY
        )
    )
    return SignalFilterConfigRead(
        high_impact=sorted(rules.high_impact),
        priority_countries=sorted(rules.priority_countries),
        list_sources=sorted(rules.list_sources),
        commodity_threshold_pct=rules.commodity_threshold_pct,
        source="configured" if row is not None else "default",
        updated_at=row.updated_at if row is not None else None,
    )


@router.put("/signals/filter-config", response_model=SignalFilterConfigRead)
def update_filter_config(
    payload: SignalFilterConfigUpdate,
    session: SessionDependency,
    _user: RuleManage,
    _csrf: CsrfGuard,
) -> SignalFilterConfigRead:
    """更新信号过滤规则；空列表=清空该项回退代码默认。更新后立即生效。"""
    from app.risks.models import RuleDimensionConfig

    _validate_filter_country_codes(payload.priority_countries)
    row = session.scalar(
        select(RuleDimensionConfig).where(
            RuleDimensionConfig.key == FILTER_CONFIG_KEY
        )
    )
    if row is None:
        row = RuleDimensionConfig(
            key=FILTER_CONFIG_KEY,
            label="信号过滤规则（高影响关键词/重点关注国家/清单类信源）",
            enabled=True,
            config={},
        )
        session.add(row)
    merged = dict(row.config or {})
    if payload.high_impact is not None:
        merged["high_impact"] = _clean_list(payload.high_impact)
    if payload.priority_countries is not None:
        merged["priority_countries"] = [
            c.strip().upper() for c in _clean_list(payload.priority_countries)
        ]
    if payload.list_sources is not None:
        merged["list_sources"] = _clean_list(payload.list_sources)
    if payload.commodity_threshold_pct is not None:
        merged["commodity_threshold_pct"] = payload.commodity_threshold_pct
    if not merged:
        # 全部清空：删除配置行回退代码默认
        session.delete(row)
    else:
        row.config = merged
    session.commit()
    invalidate_filter_rules_cache()
    session.expire_all()
    return get_filter_config(session, _user)


@router.delete("/signals/filter-config", status_code=status.HTTP_204_NO_CONTENT)
def reset_filter_config(
    session: SessionDependency,
    _user: RuleManage,
    _csrf: CsrfGuard,
) -> None:
    """删除信号过滤配置，回退代码默认值。"""
    from app.risks.models import RuleDimensionConfig

    row = session.scalar(
        select(RuleDimensionConfig).where(
            RuleDimensionConfig.key == FILTER_CONFIG_KEY
        )
    )
    if row is not None:
        session.delete(row)
        session.commit()
    invalidate_filter_rules_cache()


def _clean_list(values: list[str]) -> list[str]:
    return [v.strip() for v in values if v and v.strip()]


def _validate_filter_country_codes(countries: list[str] | None) -> None:
    """重点关注国家须为 ISO 3166-1 alpha-2 两字母码（容错小写）。"""
    if countries is None:
        return
    for code in countries:
        cleaned = code.strip().upper()
        if len(cleaned) != 2 or not cleaned.isalpha():
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"重点关注国家须为 ISO 3166-1 alpha-2 两字母码：{code!r}",
            )
