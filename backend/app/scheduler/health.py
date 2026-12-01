"""只读监控健康聚合：不写任何表，只把已持久化的观测与业务事实汇总成健康视图。

口径要点：
- 心跳：``scheduler_runtime_state`` 中 ``scheduler`` 行的 ``heartbeat_at``；
  从未写入=unknown，``now - HEARTBEAT_STALE_SECONDS`` 之前=stale，否则=ok。
- 信源：与采集链同款能力判定（``build_pull_adapter``）区分拉取源与按需源；
  ``schedule=NULL`` 的可调度拉取源使用 ``SCHEDULER_COLLECT_CRON`` 推导下一预期；
  仅 manual-json / 无法构建拉取适配器的来源为 on_demand。天眼查是 external_tool，
  虽无信源 cron，但由固定的周度分片 job 触发，因此启用时按权威周度 cadence
  （``TYC_WEEKLY_SCHEDULE``）推导新鲜度，而不是降级为 on_demand。
- 锚点：最近成功（runtime 优先于可被 30 天清理的 collection_runs）；
  tianyancha 外部核查工具无 CollectionRun/runtime 观测，最近成功取
  ``tyc_usage_records`` 最新一条 ``success`` 的 ``called_at``；
  无成功时用首次创建/最近配置更新时间推导首个预期触发点，再加 300 秒宽限。
- pending：复用业务候选谓词（不含 batch limit，候选谓词由写入侧按
  ``processing_state = 'pending_classification'`` 维护），classification_failed 另列，
  并给出启用信源下的处理状态分布。
- 状态判定全部在 ``health_rules``（纯函数）；本模块只做数据聚合。
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.agent.budget import TYC_SOURCE_CODE
from app.agent.models import TycUsageRecord
from app.config import SCHEDULER_COLLECT_CRON
from app.scheduler.health_rules import (
    ACTIVE_ADAPTER_STATES,
    classify_schedule_source,
    overall_status,
)
from app.scheduler.health_schemas import (
    CurrentWorkRead,
    HeartbeatStatus,
    MonitoringHealthRead,
    ProcessingHealthRead,
    ProcessingRunRead,
    RunStatus,
    ScheduledJobRead,
    SchedulerHealthRead,
    SchedulerJobRunRead,
    SourceHealthRead,
    SourceHealthStatus,
)
from app.scheduler.jobs import (
    TYC_WEEKLY_SCHEDULE,
    pending_signal_candidate_filters,
    pending_signal_candidate_id_select,
)
from app.scheduler.observability_models import (
    JobRunStatus,
    SchedulerJobRegistry,
    SchedulerJobRun,
)
from app.scheduler.run_results import RunResult
from app.scheduler.runtime import (
    HEARTBEAT_INTERVAL_SECONDS,
    HEARTBEAT_JOB_KEY,
    HEARTBEAT_STALE_SECONDS,
    PENDING_SIGNALS_JOB_KEY,
    source_collection_job_key,
)
from app.scheduler.runtime_models import (
    CurrentWorkKind,
    CurrentWorkStage,
    SchedulerRuntimeState,
)
from app.signals.models import CollectionRun, DataSource, RawSignal
from app.signals.router import build_pull_adapter
from app.signals.service import SourceNotCollectable
from app.signals.validity import ProcessingState


def _utc(value: datetime) -> datetime:
    """非空时间戳的 UTC 规范化；naive 值视为 UTC。"""
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return _utc(value)


# runtime.status 是普通 Text 列；仅接受四个稳定取值，其余按 idle 处理。
_RUN_STATUS_BY_NAME: dict[str, RunStatus] = {
    "idle": "idle",
    "running": "running",
    "succeeded": "succeeded",
    "failed": "failed",
}

# scheduler_job_run.status 同为 Text 列：只投影白名单枚举，未知值安全省略。
_JOB_RUN_STATUS_BY_NAME: dict[str, JobRunStatus] = {
    "running": "running",
    "completed": "completed",
    "error": "error",
    "missed": "missed",
    "max_instances": "max_instances",
}

# 最近调度执行历史条数上限：足以诊断最近调度，不做分页。
RECENT_RUN_LIMIT = 30

# 健康接口的最近窗口排除高频提醒扫描：notify 仍写执行历史，但不能挤占 30 条窗口。
RECENT_RUN_EXCLUDED_JOB_IDS: frozenset[str] = frozenset({"notify"})

# current_kind/current_stage 同为 Text 列：只投影白名单枚举，其余一律省略。
_CURRENT_WORK_KIND_BY_NAME: dict[str, CurrentWorkKind] = {
    "source_collection": "source_collection",
    "pending_signal_processing": "pending_signal_processing",
}
_CURRENT_WORK_STAGE_BY_NAME: dict[str, CurrentWorkStage] = {
    "collecting": "collecting",
    "processing_signal": "processing_signal",
}


def _max_utc(*values: datetime | None) -> datetime | None:
    present = [value for value in values if value is not None]
    return max(present) if present else None


def _is_pull_source(source: DataSource) -> bool:
    """与采集链同款能力判定：manual-json/external_tool 及无法构建拉取适配器的不是拉取源。"""
    if source.source_type == "external_tool" or source.code == "manual-json":
        return False
    try:
        build_pull_adapter(source)
    except SourceNotCollectable:
        return False
    return True


def _runtime_success_at(row: SchedulerRuntimeState | None) -> datetime | None:
    """最近成功锚点只认已持久化的 ``last_success_at``，与当前状态无关。

    受控延后会把状态收敛为中性 ``idle`` 且保留 ``last_success_at``；
    若按状态过滤，延后期间会丢失成功锚点、误报 never_run/overdue。
    """
    if row is not None and row.last_success_at is not None:
        return _as_utc(row.last_success_at)
    return None


def _runtime_failure_at(row: SchedulerRuntimeState | None) -> datetime | None:
    if row is not None and row.status == "failed":
        return _as_utc(row.last_finished_at)
    return None


def _latest_successful_tyc_call(session: Session) -> datetime | None:
    """天眼查成功锚点：``tyc_usage_records`` 中最新一次 ``success`` 的调用时间。"""
    return _as_utc(
        session.scalar(
            select(func.max(TycUsageRecord.called_at)).where(
                TycUsageRecord.status == "success"
            )
        )
    )


def _scheduled_jobs(session: Session) -> list[ScheduledJobRead]:
    """真实排期快照（只读）：按 next_run_at 升序，NULL（无下一次触发）排最后。

    next_run_at 由 Scheduler 进程从 ``Job.next_run_time`` 写库，本模块不推算。
    """
    rows = session.scalars(
        select(SchedulerJobRegistry).order_by(
            SchedulerJobRegistry.next_run_at.asc().nulls_last(),
            SchedulerJobRegistry.job_id,
        )
    )
    return [
        ScheduledJobRead(
            job_id=row.job_id,
            name=row.name,
            next_run_at=_as_utc(row.next_run_at),
        )
        for row in rows
    ]


def _run_result(value: dict[str, object] | None) -> RunResult | None:
    """旧数据或非法摘要一律投影为 null，不因脏值中断健康聚合。"""
    if value is None:
        return None
    try:
        return RunResult.model_validate(value)
    except Exception:
        return None


def _run_read(row: SchedulerJobRun) -> SchedulerJobRunRead | None:
    """把一行执行历史投影为响应模型；未知状态安全省略。"""
    status = _JOB_RUN_STATUS_BY_NAME.get(row.status)
    if status is None:
        return None
    return SchedulerJobRunRead(
        id=row.id,
        job_id=row.job_id,
        name=row.name,
        status=status,
        scheduled_run_at=_utc(row.scheduled_run_at),
        started_at=_as_utc(row.started_at),
        finished_at=_as_utc(row.finished_at),
        result=_run_result(row.result_summary),
    )


def _latest_runs(session: Session) -> list[SchedulerJobRunRead]:
    """每个 job 的最新一条执行历史（包含 notify），用于节点卡片“上次”。

    ``recent_runs`` 是全局 30 条诊断窗口，会被高频任务挤占；节点卡片不能拿它
    推断某个任务是否从未执行。这里按 job_id 取最新一条，避免 N+1 查询。
    """
    rows = session.scalars(
        select(SchedulerJobRun)
        .distinct(SchedulerJobRun.job_id)
        .order_by(
            SchedulerJobRun.job_id,
            SchedulerJobRun.scheduled_run_at.desc(),
            SchedulerJobRun.id.desc(),
        )
    )
    items: list[SchedulerJobRunRead] = []
    for row in rows:
        item = _run_read(row)
        if item is not None:
            items.append(item)
    return items


def _recent_runs(session: Session) -> list[SchedulerJobRunRead]:
    """最新 ``RECENT_RUN_LIMIT`` 条调度执行历史：按调度时间倒序，同刻按 id 倒序。

    未知状态（如历史脏值）安全省略，不猜测映射；高频 notify 不进入该窗口
    （它的历史仍可在按任务接口查询）。
    """
    rows = session.scalars(
        select(SchedulerJobRun)
        .where(SchedulerJobRun.job_id.not_in(RECENT_RUN_EXCLUDED_JOB_IDS))
        .order_by(SchedulerJobRun.scheduled_run_at.desc(), SchedulerJobRun.id.desc())
        .limit(RECENT_RUN_LIMIT)
    )
    items: list[SchedulerJobRunRead] = []
    for row in rows:
        item = _run_read(row)
        if item is not None:
            items.append(item)
    return items


def recent_runs_for_job(
    session: Session, *, job_id: str, limit: int
) -> list[SchedulerJobRunRead]:
    """按任务读取最近若干次执行（新→旧），用于底部节点详情。

    只读、不写库；任务已移除时自然返回空列表。结果摘要来自 ``result_summary``，
    旧数据或非法摘要投影为 null。
    """
    rows = session.scalars(
        select(SchedulerJobRun)
        .where(SchedulerJobRun.job_id == job_id)
        .order_by(SchedulerJobRun.scheduled_run_at.desc(), SchedulerJobRun.id.desc())
        .limit(limit)
    )
    items: list[SchedulerJobRunRead] = []
    for row in rows:
        item = _run_read(row)
        if item is not None:
            items.append(item)
    return items


def _heartbeat(
    row: SchedulerRuntimeState | None,
    now: datetime,
    *,
    current_work: list[CurrentWorkRead],
    scheduled_jobs: list[ScheduledJobRead],
    recent_runs: list[SchedulerJobRunRead],
    latest_runs: list[SchedulerJobRunRead],
) -> SchedulerHealthRead:
    last = _as_utc(row.heartbeat_at) if row is not None else None
    status: HeartbeatStatus
    if last is None:
        status = "unknown"
        age: int | None = None
    else:
        age = int((now - last).total_seconds())
        status = "ok" if age <= HEARTBEAT_STALE_SECONDS else "stale"
    return SchedulerHealthRead(
        status=status,
        last_heartbeat_at=last,
        age_seconds=age,
        interval_seconds=HEARTBEAT_INTERVAL_SECONDS,
        stale_after_seconds=HEARTBEAT_STALE_SECONDS,
        current_work=current_work,
        scheduled_jobs=scheduled_jobs,
        recent_runs=recent_runs,
        latest_runs=latest_runs,
    )


def _source_id_from_collection_key(job_key: str) -> int | None:
    """从 ``collect:<source_id>`` 解析信源 id；格式不符一律 None。"""
    prefix, separator, raw = job_key.partition(":")
    if prefix != "collect" or separator != ":" or not raw.isdigit():
        return None
    return int(raw)


def _current_work(
    session: Session, runtime: dict[str, SchedulerRuntimeState]
) -> list[CurrentWorkRead]:
    """运行中任务的当前工作投影（只读）。

    只接受两个已知观测点：``collect:<source_id>``（信源采集）与
    ``pending_signals``（待处理信号）。``status=running`` 且已登记
    ``current_kind`` 才进入投影；结束行、未登记行、未知 job_key，以及
    关联信源记录缺失（如已删除）的采集行一律安全省略。pending 行有
    ``current_item_id`` 时投影该信号所属信源；缺失或关联已删除则
    ``source_id``/``source_name`` 保持 null，但该行仍保留。
    """
    rows = sorted(
        (
            row
            for row in runtime.values()
            if row.status == "running" and row.current_kind is not None
        ),
        key=lambda row: row.job_key,
    )
    if not rows:
        return []
    collection_ids: set[int] = set()
    pending_item_ids: set[int] = set()
    for row in rows:
        if row.current_kind == "source_collection":
            parsed_source_id = _source_id_from_collection_key(row.job_key)
            if parsed_source_id is not None:
                collection_ids.add(parsed_source_id)
        elif (
            row.current_kind == "pending_signal_processing"
            and row.job_key == PENDING_SIGNALS_JOB_KEY
            and row.current_item_id is not None
        ):
            pending_item_ids.add(row.current_item_id)
    names: dict[int, str] = {}
    if collection_ids:
        names = {
            source.id: source.name
            for source in session.scalars(
                select(DataSource).where(DataSource.id.in_(collection_ids))
            )
        }
    # 批量解析 pending 当前信号 → 所属信源，避免逐行 N+1；
    # 关联 RawSignal/DataSource 缺失（已删除）时该 item 自然缺行，投影保持 null。
    pending_sources: dict[int, tuple[int, str]] = {}
    if pending_item_ids:
        pending_sources = {
            signal_id: (source_id, name)
            for signal_id, source_id, name in session.execute(
                select(RawSignal.id, RawSignal.source_id, DataSource.name)
                .join(DataSource, DataSource.id == RawSignal.source_id)
                .where(RawSignal.id.in_(pending_item_ids))
            )
        }
    items: list[CurrentWorkRead] = []
    for row in rows:
        kind = _CURRENT_WORK_KIND_BY_NAME.get(row.current_kind or "")
        stage = _CURRENT_WORK_STAGE_BY_NAME.get(row.current_stage or "")
        if kind is None or stage is None:
            continue
        source_id: int | None = None
        source_name: str | None = None
        if kind == "source_collection":
            collection_source_id = _source_id_from_collection_key(row.job_key)
            # 缺失关联信源记录：该观测不完整，安全省略整条。
            if collection_source_id is None or collection_source_id not in names:
                continue
            source_id = collection_source_id
            source_name = names[collection_source_id]
        elif kind == "pending_signal_processing":
            # 只有已知的 pending 观测点才投影；其它 job_key 不展示。
            if row.job_key != PENDING_SIGNALS_JOB_KEY:
                continue
            # 有 current_item_id 时投影该信号所属信源；缺失或关联已删除则保持 null。
            resolved = (
                pending_sources.get(row.current_item_id)
                if row.current_item_id is not None
                else None
            )
            if resolved is not None:
                source_id, source_name = resolved
        else:
            continue
        items.append(
            CurrentWorkRead(
                kind=kind,
                job_key=row.job_key,
                source_id=source_id,
                source_name=source_name,
                stage=stage,
                started_at=_as_utc(row.last_started_at),
                item_id=row.current_item_id,
            )
        )
    return items


def _pending(
    session: Session,
    runtime: dict[str, SchedulerRuntimeState],
    now: datetime,
) -> ProcessingHealthRead:
    candidate_ids = pending_signal_candidate_id_select().subquery()
    candidate_id_column = candidate_ids.c.signal_id
    total = session.scalar(select(func.count()).select_from(candidate_ids)) or 0

    classification_failed = session.scalar(
        select(func.count())
        .select_from(RawSignal)
        .join(DataSource, DataSource.id == RawSignal.source_id)
        .where(
            DataSource.enabled.is_(True),
            or_(
                RawSignal.processing_state == ProcessingState.CLASSIFICATION_FAILED,
                # 历史兼容：旧行只有 validity_reason.code，没有处理状态列。
                RawSignal.validity_reason["code"].astext == "classification_failed",
            ),
        )
    ) or 0

    backlog_cutoff = now - timedelta(hours=1)
    backlog = session.scalar(
        select(func.count())
        .select_from(RawSignal)
        .where(
            RawSignal.id.in_(select(candidate_id_column)),
            RawSignal.collected_at < backlog_cutoff,
        )
    ) or 0
    oldest = session.scalar(
        select(func.min(RawSignal.collected_at)).where(
            RawSignal.id.in_(select(candidate_id_column))
        )
    )
    oldest_utc = _as_utc(oldest)
    oldest_age = int((now - oldest_utc).total_seconds()) if oldest_utc is not None else None

    # 队列按信源类型拆解（同一份候选谓词）：一眼看出积压来自哪类信源。
    queue_rows = session.execute(
        select(DataSource.source_type, func.count())
        .select_from(RawSignal)
        .join(DataSource, DataSource.id == RawSignal.source_id)
        .where(*pending_signal_candidate_filters(now_utc=now))
        .group_by(DataSource.source_type)
    ).all()
    queue_by_source_type = {
        str(source_type): int(count) for source_type, count in queue_rows
    }

    # 处理状态分布：只统计启用信源下的全部信号，用于一眼看出积压与终态构成。
    processing_rows = session.execute(
        select(RawSignal.processing_state, func.count())
        .select_from(RawSignal)
        .join(DataSource, DataSource.id == RawSignal.source_id)
        .where(DataSource.enabled.is_(True))
        .group_by(RawSignal.processing_state)
    ).all()
    processing_state_counts = {
        str(state): int(count) for state, count in processing_rows if state is not None
    }

    collect_row = runtime.get(PENDING_SIGNALS_JOB_KEY)
    if collect_row is None:
        last_run = ProcessingRunRead(
            status="idle",
            started_at=None,
            finished_at=None,
            processed=0,
            filtered=0,
            failed=0,
        )
    else:
        status = _RUN_STATUS_BY_NAME.get(collect_row.status, "idle")
        last_run = ProcessingRunRead(
            status=status,
            started_at=_as_utc(collect_row.last_started_at),
            finished_at=_as_utc(collect_row.last_finished_at),
            processed=collect_row.processed_count,
            filtered=collect_row.filtered_count,
            failed=collect_row.failed_count,
        )
    return ProcessingHealthRead(
        total=int(total),
        classification_failed=int(classification_failed),
        backlog_over_1h=int(backlog),
        oldest_pending_age_seconds=oldest_age,
        queue_by_source_type=queue_by_source_type,
        processing_state_counts=processing_state_counts,
        last_run=last_run,
    )


def _source_health(
    session: Session,
    runtime: dict[str, SchedulerRuntimeState],
    now: datetime,
) -> list[SourceHealthRead]:
    sources = list(session.scalars(select(DataSource).order_by(DataSource.code)))
    run_rows = session.execute(
        select(
            CollectionRun.source_id,
            func.max(CollectionRun.started_at).filter(
                CollectionRun.status == "succeeded"
            ),
            func.max(CollectionRun.started_at),
            func.max(CollectionRun.started_at).filter(CollectionRun.status == "failed"),
        ).group_by(CollectionRun.source_id)
    ).all()
    by_source: dict[int, tuple[object, object, object]] = {
        int(row[0]): (row[1], row[2], row[3]) for row in run_rows
    }
    # 外部核查工具（天眼查）不写 CollectionRun/runtime 观测：
    # 仅有该信源时查询记账表，用最近 success 补全 last_success_at。
    tyc_success_at = (
        _latest_successful_tyc_call(session)
        if any(source.code == TYC_SOURCE_CODE for source in sources)
        else None
    )

    items: list[SourceHealthRead] = []
    for source in sources:
        state: SourceHealthStatus
        reason_code: str
        next_expected: datetime | None
        runtime_row = runtime.get(source_collection_job_key(source.id))
        run_success, run_latest, run_failed = by_source.get(
            source.id, (None, None, None)
        )
        # 最近成功：runtime 成功锚点优先，collection_runs（可被 30 天清理）作补充，
        # 两者都存在时取更近的一次（“最近成功”）。
        success_at = _max_utc(_runtime_success_at(runtime_row), _as_utc(run_success))  # type: ignore[arg-type]
        if source.code == TYC_SOURCE_CODE:
            success_at = _max_utc(success_at, tyc_success_at)
        failure_at = _max_utc(_runtime_failure_at(runtime_row), _as_utc(run_failed))  # type: ignore[arg-type]
        attempt_at = _max_utc(
            _as_utc(runtime_row.last_started_at) if runtime_row is not None else None,
            _as_utc(runtime_row.last_finished_at) if runtime_row is not None else None,
            _as_utc(run_latest),  # type: ignore[arg-type]
        )

        # 外部核查工具（external_tool）不参与声明式适配器生命周期：控制台启用门禁只要求
        # “已存运行密钥”（见 app/signals/router.py 启用校验）。因此对 external_tool 而言，
        # adapter_status 的任何取值（unconfigured / draft / invalid …）都不作为“停用”依据。
        adapter_ready = source.adapter_status in ACTIVE_ADAPTER_STATES
        is_external_tool = source.source_type == "external_tool"
        if not source.enabled or (not adapter_ready and not is_external_tool):
            state, reason_code, next_expected = "disabled", "disabled", None
        else:
            # 只对可调度拉取源算到期：先按采集链同款能力判定拉取资格，
            # schedule=NULL 的拉取源使用 SCHEDULER_COLLECT_CRON；其余一律 on_demand。
            # 天眼查是 external_tool，不经信源 cron 调度，但由固定的周度分片 job
            # 触发；启用时按权威周度 cadence 分类，而不是降级为 on_demand。
            schedule: str | None = None
            if _is_pull_source(source):
                schedule = (
                    source.schedule
                    if source.schedule is not None
                    else SCHEDULER_COLLECT_CRON
                )
            elif source.code == TYC_SOURCE_CODE:
                schedule = TYC_WEEKLY_SCHEDULE
            if schedule is None:
                state, reason_code, next_expected = "on_demand", "on_demand", None
            else:
                # 锚点：最近成功；否则首次创建/最近配置更新时间。
                anchor = (
                    success_at
                    or _as_utc(source.updated_at)
                    or _as_utc(source.created_at)
                )
                state, reason_code, next_expected = classify_schedule_source(
                    schedule=schedule,
                    anchor=anchor,
                    latest_success_at=success_at,
                    latest_failure_at=failure_at,
                    now=now,
                )
        items.append(
            SourceHealthRead(
                source_id=source.id,
                code=source.code,
                name=source.name,
                state=state,
                reason_code=reason_code,
                last_success_at=success_at,
                last_attempt_at=attempt_at,
                next_expected_at=next_expected,
            )
        )
    return items


def build_monitoring_health(
    session: Session, *, now: datetime | None = None
) -> MonitoringHealthRead:
    moment = now or datetime.now(UTC)
    runtime = {
        row.job_key: row
        for row in session.scalars(select(SchedulerRuntimeState))
    }
    scheduler_health = _heartbeat(
        runtime.get(HEARTBEAT_JOB_KEY),
        moment,
        current_work=_current_work(session, runtime),
        scheduled_jobs=_scheduled_jobs(session),
        recent_runs=_recent_runs(session),
        latest_runs=_latest_runs(session),
    )
    processing = _pending(session, runtime, moment)
    sources = _source_health(session, runtime, moment)
    return MonitoringHealthRead(
        as_of=moment,
        overall=overall_status(
            scheduler_status=scheduler_health.status,
            processing_total=processing.total,
            oldest_pending_age_seconds=processing.oldest_pending_age_seconds,
            last_run_status=processing.last_run.status,
            source_states=[item.state for item in sources],
        ),
        scheduler=scheduler_health,
        processing=processing,
        sources=sources,
    )
