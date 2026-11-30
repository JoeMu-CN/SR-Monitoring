"""手动信息源采集任务：入队、后台执行与状态收尾。

设计要点：
- ``POST /sources/{id}/run`` 与 ``POST /sources/run-all`` 只创建 ``collection_jobs``
  行并提交，随后把 job id 交给进程内线程池；HTTP 响应立即返回，采集不再绑定
  页面停留或连接存活。
- 页面按 job id 轮询 ``GET /sources/collection-jobs/{id}``，切页/刷新后可从
  sessionStorage 恢复轮询，任务本身不受影响。
- 单进程 uvicorn + 线程池是部署前提（Dockerfile 未指定 ``--workers``）。进程
  重启后遗留的 queued/running 任务在启动时统一收尾为失败，避免永久“运行中”。
"""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import SessionLocal
from app.signals.models import CollectionJob, CollectionRun, DataSource
from app.signals.schemas import RunAllSourcesItem, RunAllSourcesResult
from app.signals.service import (
    CollectionDeferred,
    CollectionFailed,
    SourceNotCollectable,
    collect_source,
)

if TYPE_CHECKING:
    from app.signals.sources import PullSourceAdapter

logger = logging.getLogger(__name__)

# 单源与全量各占一个执行槽：全量串行跑时仍可执行单个来源任务。
EXECUTOR_MAX_WORKERS = 2
ACTIVE_STATUSES = ("queued", "running")
RECENT_SUCCESS_WINDOW = timedelta(minutes=5)
INTERRUPTED_JOB_ERROR = "服务重启，任务已中断，请重新触发"

_EXECUTOR = ThreadPoolExecutor(
    max_workers=EXECUTOR_MAX_WORKERS,
    thread_name_prefix="collection-job",
)


def enqueue_collection_job(job_id: int) -> None:
    """把已提交的任务交给后台线程；调用方（路由）负责先 commit。"""
    _EXECUTOR.submit(_execute_guarded, job_id)


def reconcile_interrupted_collection_jobs() -> int:
    """启动时收尾上次进程遗留的活动任务，返回收尾数量。

    仅适用于单进程部署：启动阶段所有 queued/running 任务都失去了执行线程。
    """
    with SessionLocal() as session:
        stale = list(
            session.scalars(select(CollectionJob).where(CollectionJob.status.in_(ACTIVE_STATUSES)))
        )
        if not stale:
            return 0
        now = datetime.now(UTC)
        for job in stale:
            job.status = "failed"
            job.error = INTERRUPTED_JOB_ERROR
            job.finished_at = now
        session.commit()
        return len(stale)


def _execute_guarded(job_id: int) -> None:
    try:
        with SessionLocal() as session:
            run_collection_job(session, job_id)
    except Exception:  # noqa: BLE001 —— 后台线程异常只记日志，任务状态由执行体收尾
        logger.exception("采集任务 %s 执行异常", job_id)


def run_collection_job(session: Session, job_id: int) -> CollectionJob | None:
    """执行一个已入队的任务（测试可直接调用，避免依赖后台线程）。"""
    job = session.get(CollectionJob, job_id)
    if job is None or job.status != "queued":
        return job
    job.status = "running"
    job.started_at = datetime.now(UTC)
    job.total = 1 if job.kind == "single" else len(job.source_ids)
    session.commit()
    try:
        if job.kind == "single":
            _run_single(session, job)
        else:
            _run_all(session, job)
    except Exception as exc:  # noqa: BLE001 —— 兜底：任何遗漏异常都收敛为失败终态
        session.rollback()
        unfinished = session.get(CollectionJob, job_id)
        if unfinished is not None and unfinished.status == "running":
            unfinished.status = "failed"
            unfinished.error = f"任务执行异常：{exc}"
            unfinished.finished_at = datetime.now(UTC)
            session.commit()
        raise
    return job


def _run_single(session: Session, job: CollectionJob) -> None:
    source = session.get(DataSource, job.source_id) if job.source_id is not None else None
    if source is None:
        _finish_single(session, job, "failed", error="信息源不存在或已被删除")
        return
    if not source.enabled:
        _finish_single(session, job, "failed", error="信息源已停用")
        return
    try:
        adapter = _build_adapter(source)
        run = collect_source(session, source, adapter)
    except SourceNotCollectable as exc:
        _finish_single(session, job, "failed", error=str(exc))
        return
    except CollectionDeferred as exc:
        _finish_single(session, job, "deferred", error=str(exc))
        return
    except CollectionFailed as exc:
        _finish_single(session, job, "failed", error=str(exc))
        return
    except Exception as exc:  # noqa: BLE001 —— 未预期异常也必须收敛为失败终态
        session.rollback()
        _finish_single(session, job, "failed", error=f"采集任务异常：{exc}")
        return
    _finish_single(
        session,
        job,
        "succeeded",
        result={
            "run_id": run.id,
            "fetched_count": run.fetched_count,
            "created_count": run.created_count,
            "duplicate_count": run.duplicate_count,
        },
    )


def _run_all(session: Session, job: CollectionJob) -> None:
    items: list[RunAllSourcesItem] = []
    for source_id in job.source_ids:
        item = _run_all_item(session, job, source_id)
        items.append(item)
        job.completed += 1
        if item.status == "succeeded":
            job.succeeded += 1
        elif item.status in ("failed", "error"):
            job.failed += 1
        elif item.status == "deferred":
            job.deferred += 1
        else:
            job.skipped += 1
        session.commit()
    result = RunAllSourcesResult(
        total=len(items),
        succeeded=sum(1 for item in items if item.status == "succeeded"),
        failed=sum(1 for item in items if item.status in ("failed", "error")),
        deferred=sum(1 for item in items if item.status == "deferred"),
        skipped=sum(1 for item in items if item.status == "skipped"),
        items=items,
    )
    job.result = result.model_dump(mode="json")
    job.status = "succeeded" if result.failed == 0 and result.deferred == 0 else "partial"
    job.finished_at = datetime.now(UTC)
    session.commit()


def _run_all_item(session: Session, job: CollectionJob, source_id: int) -> RunAllSourcesItem:
    source = session.get(DataSource, source_id)
    if source is None:
        return RunAllSourcesItem(
            source_id=source_id,
            code=f"#{source_id}",
            status="skipped",
            reason="信息源不存在",
        )
    if not source.enabled:
        return RunAllSourcesItem(
            source_id=source.id,
            code=source.code,
            status="skipped",
            reason="信息源已停用",
        )
    if _has_active_single_job(session, source.id, exclude_job_id=job.id):
        return RunAllSourcesItem(
            source_id=source.id,
            code=source.code,
            status="skipped",
            reason="该信息源正在刷新",
        )
    recent_success = session.scalar(
        select(CollectionRun).where(
            CollectionRun.source_id == source.id,
            CollectionRun.status == "succeeded",
            CollectionRun.started_at >= datetime.now(UTC) - RECENT_SUCCESS_WINDOW,
        )
    )
    if recent_success is not None:
        return RunAllSourcesItem(
            source_id=source.id,
            code=source.code,
            status="skipped",
            reason="5 分钟内已成功采集",
        )
    try:
        adapter = _build_adapter(source)
        run = collect_source(session, source, adapter)
    except CollectionDeferred as exc:
        session.rollback()
        return RunAllSourcesItem(
            source_id=source.id,
            code=source.code,
            status="deferred",
            reason=str(exc)[:200],
        )
    except CollectionFailed as exc:
        return RunAllSourcesItem(
            source_id=source.id,
            code=source.code,
            status="failed",
            reason=str(exc)[:200],
        )
    except Exception as exc:  # noqa: BLE001 —— 单源失败不阻塞全量
        session.rollback()
        return RunAllSourcesItem(
            source_id=source.id,
            code=source.code,
            status="error",
            reason=str(exc)[:200],
        )
    return RunAllSourcesItem(
        source_id=source.id,
        code=source.code,
        status="succeeded",
        created_count=run.created_count,
    )


def _finish_single(
    session: Session,
    job: CollectionJob,
    status: str,
    *,
    error: str | None = None,
    result: dict[str, object] | None = None,
) -> None:
    job.status = status
    job.completed = 1
    job.succeeded = 1 if status == "succeeded" else 0
    job.failed = 1 if status == "failed" else 0
    job.deferred = 1 if status == "deferred" else 0
    job.error = error
    if result is not None:
        job.result = result
    job.finished_at = datetime.now(UTC)
    session.commit()


def _has_active_single_job(session: Session, source_id: int, *, exclude_job_id: int) -> bool:
    active = session.scalar(
        select(CollectionJob.id)
        .where(
            CollectionJob.kind == "single",
            CollectionJob.status.in_(ACTIVE_STATUSES),
            CollectionJob.source_id == source_id,
            CollectionJob.id != exclude_job_id,
        )
        .limit(1)
    )
    return active is not None


def _build_adapter(source: DataSource) -> PullSourceAdapter:
    # 延迟导入：router 在模块级导入本模块，避免循环依赖。
    from app.signals.router import build_pull_adapter

    return build_pull_adapter(source)
