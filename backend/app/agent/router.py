import asyncio
import json
import logging
from contextlib import suppress
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from app.agent.budget import get_tyc_usage
from app.agent.engine import AgentConfigurationError, AgentError, get_agent_llm
from app.agent.models import AgentRun, AgentRunStep, AgentSession, SourceOnboardingDraft
from app.agent.schemas import (
    AgentRunStepsRead,
    AgentSessionListResponse,
    AgentSessionRead,
    AgentStatusRead,
    AgentStepRead,
    ChatRequest,
    ChatResponse,
    SourceOnboardingDraftBoxItem,
    SourceOnboardingDraftBoxResponse,
)
from app.agent.service import (
    AgentSessionAccessError,
    chat,
    chat_source_onboarding,
    get_risk_session,
    list_risk_sessions,
)
from app.agent.turn_tracker import cancel_run, get_run
from app.auth.models import User
from app.auth.security import (
    PERM_RISK_QUERY_USE,
    PERM_SOURCE_AGENT_USE,
    require_permission,
    verify_csrf,
)
from app.config import AGENT_MAX_STEPS, get_ai_settings
from app.database import get_session
from app.signals.models import DataSource

router = APIRouter(prefix="/api/v1", tags=["风险查询助手"])
source_agent_router = APIRouter(prefix="/api/v1", tags=["信息源接入助手"])
logger = logging.getLogger(__name__)
SessionDependency = Annotated[Session, Depends(get_session)]
RiskQueryUser = Annotated[User, Depends(require_permission(PERM_RISK_QUERY_USE))]
SourceAgentUser = Annotated[User, Depends(require_permission(PERM_SOURCE_AGENT_USE))]
CsrfGuard = Annotated[None, Depends(verify_csrf)]


@router.post("/chat", response_model=ChatResponse)
async def chat_endpoint(
    payload: ChatRequest,
    session: SessionDependency,
    user: RiskQueryUser,
    _csrf: CsrfGuard,
) -> ChatResponse:
    try:
        return await chat(
            session,
            payload.question,
            session_id=payload.session_id,
            owner_user_id=user.id,
            run_token=payload.run_token,
        )
    except AgentSessionAccessError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except AgentConfigurationError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    except AgentError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"风险查询助手暂时不可用：{exc}",
        ) from exc


@router.post("/chat/stream")
async def chat_stream_endpoint(
    payload: ChatRequest,
    session: SessionDependency,
    user: RiskQueryUser,
    _csrf: CsrfGuard,
    request: Request,
) -> StreamingResponse:
    """SSE 流式风险查询：plan/step/token/done/error 事件。

    复用与 ``/chat`` 相同的服务编排、权限、运行记录与持久化；仅在客户端
    断开时取消后台任务，不额外写业务表或调用外部采集。
    """
    queue: asyncio.Queue[dict[str, object]] = asyncio.Queue()

    def sink(event: dict[str, object]) -> None:
        queue.put_nowait(event)

    async def run_chat() -> None:
        try:
            await chat(
                session,
                payload.question,
                session_id=payload.session_id,
                owner_user_id=user.id,
                run_token=payload.run_token,
                event_sink=sink,
            )
        except AgentSessionAccessError as exc:
            queue.put_nowait({"type": "error", "message": str(exc)})
        except AgentConfigurationError as exc:
            queue.put_nowait({"type": "error", "message": str(exc)})
        except AgentError as exc:
            queue.put_nowait(
                {"type": "error", "message": f"风险查询助手暂时不可用：{exc}"}
            )
        except Exception:  # noqa: BLE001
            logger.exception("风险查询助手流式运行失败")
            queue.put_nowait(
                {"type": "error", "message": "风险查询助手暂时不可用"}
            )
        finally:
            queue.put_nowait({"type": "__end__"})

    task = asyncio.create_task(run_chat())

    async def event_stream():
        try:
            while True:
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=15)
                except TimeoutError:
                    if await request.is_disconnected():
                        break
                    yield ": ping\n\n"
                    continue
                if event.get("type") == "__end__":
                    break
                if await request.is_disconnected():
                    break
                yield f"data: {json.dumps(event, ensure_ascii=False, default=str)}\n\n"
        finally:
            if not task.done():
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/chat/steps/{run_token}", response_model=AgentRunStepsRead)
async def chat_run_steps(
    run_token: str,
    session: SessionDependency,
    user: RiskQueryUser,
) -> AgentRunStepsRead:
    """查询某次运行的增量步骤；内存优先，结束后回落到持久化记录。

    内存快照必须在事件循环线程读取；DB 回落只在快照过期或进程重启后发生。
    """
    snapshot = get_run(run_token, user.id)
    if snapshot is not None:
        return snapshot
    run = session.scalar(
        select(AgentRun).where(
            AgentRun.run_token == run_token,
            AgentRun.owner_user_id == user.id,
        )
    )
    if run is None:
        return AgentRunStepsRead(run_token=run_token, status="unknown", steps=[])
    steps = list(
        session.scalars(
            select(AgentRunStep)
            .where(AgentRunStep.run_id == run.id)
            .order_by(AgentRunStep.index)
        )
    )
    return AgentRunStepsRead(
        run_token=run_token,
        status=run.status,
        steps=[
            AgentStepRead(
                index=step.index,
                kind=step.kind,
                tool=step.tool,
                detail=step.detail,
            )
            for step in steps
        ],
    )


@router.post(
    "/chat/runs/{run_token}/cancel",
    status_code=status.HTTP_202_ACCEPTED,
)
def cancel_chat_run(
    run_token: str,
    user: RiskQueryUser,
    _csrf: CsrfGuard,
) -> dict[str, str]:
    """请求停止一次在途运行；仅本人可取消，已结束/未知返回 404。"""
    if not cancel_run(run_token, user.id):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="运行不存在、已结束或无权停止",
        )
    return {"status": "cancelling"}


@router.get("/agent/sessions", response_model=AgentSessionListResponse)
def list_agent_sessions(
    session: SessionDependency,
    user: RiskQueryUser,
    limit: int = 50,
) -> AgentSessionListResponse:
    """列出当前用户的风险查询会话，按最近消息时间倒序。"""
    bounded = min(max(limit, 1), 100)
    return AgentSessionListResponse(
        items=list_risk_sessions(session, owner_user_id=user.id, limit=bounded)
    )


@router.get("/agent/sessions/{session_id}", response_model=AgentSessionRead)
def get_agent_session(
    session_id: int,
    session: SessionDependency,
    user: RiskQueryUser,
) -> AgentSessionRead:
    """读取本人的风险查询会话与全部消息。"""
    try:
        return get_risk_session(session, session_id=session_id, owner_user_id=user.id)
    except AgentSessionAccessError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc


@source_agent_router.post("/source-agent/chat", response_model=ChatResponse)
async def source_agent_chat_endpoint(
    payload: ChatRequest,
    session: SessionDependency,
    user: SourceAgentUser,
    _csrf: CsrfGuard,
) -> ChatResponse:
    try:
        return await chat_source_onboarding(
            session,
            payload.question,
            session_id=payload.session_id,
            draft_id=payload.draft_id,
            owner_user_id=user.id,
        )
    except AgentSessionAccessError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except AgentConfigurationError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    except AgentError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"信息源接入助手暂时不可用：{exc}",
        ) from exc


@source_agent_router.get(
    "/source-agent/drafts", response_model=SourceOnboardingDraftBoxResponse
)
def list_source_onboarding_drafts(
    session: SessionDependency,
    user: SourceAgentUser,
) -> SourceOnboardingDraftBoxResponse:
    """统一列出接入中草稿、待发布适配器和待启用信息源。"""
    in_progress = list(
        session.scalars(
            select(SourceOnboardingDraft)
            .join(
                AgentSession,
                SourceOnboardingDraft.agent_session_id == AgentSession.id,
            )
            .where(
                SourceOnboardingDraft.source_id.is_(None),
                AgentSession.owner_user_id == user.id,
            )
            .order_by(SourceOnboardingDraft.updated_at.desc())
        )
    )
    items = [
        SourceOnboardingDraftBoxItem(
            kind="in_progress",
            title=draft.answers.get("source_identity_schedule") or "未命名信息源接入",
            detail=f"接入进度：{_step_label(draft.current_step)}",
            draft_id=draft.id,
            session_id=draft.agent_session_id,
            current_step=draft.current_step,
            updated_at=draft.updated_at,
        )
        for draft in in_progress
    ]
    pending_sources = list(
        session.scalars(
            select(DataSource)
            .where(
                or_(
                    DataSource.adapter_status == "draft",
                    and_(
                        DataSource.adapter_status == "published",
                        DataSource.enabled.is_(False),
                    ),
                )
            )
            .order_by(DataSource.updated_at.desc())
        )
    )
    items.extend(
        SourceOnboardingDraftBoxItem(
            kind=(
                "adapter_draft"
                if source.adapter_status == "draft"
                else "pending_enable"
            ),
            title=source.name,
            detail=(
                "适配器草稿，尚未发布"
                if source.adapter_status == "draft"
                else "适配器已发布，等待管理员启用"
            ),
            source_id=source.id,
            source_code=source.code,
            updated_at=source.updated_at,
        )
        for source in pending_sources
    )
    return SourceOnboardingDraftBoxResponse(items=items)


@source_agent_router.delete(
    "/source-agent/drafts/{draft_id}", status_code=status.HTTP_204_NO_CONTENT
)
def delete_source_onboarding_draft(
    draft_id: int,
    session: SessionDependency,
    user: SourceAgentUser,
    _csrf: CsrfGuard,
) -> None:
    """删除接入中草稿；已生成正式信息源的草稿不允许删除。"""
    draft = session.scalar(
        select(SourceOnboardingDraft)
        .join(
            AgentSession,
            SourceOnboardingDraft.agent_session_id == AgentSession.id,
        )
        .where(
            SourceOnboardingDraft.id == draft_id,
            AgentSession.owner_user_id == user.id,
        )
    )
    if draft is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="接入草稿不存在"
        )
    if draft.source_id is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="该草稿已生成正式信息源，请在信息源管理页操作",
        )
    session.delete(draft)
    session.commit()


def _step_label(step: str) -> str:
    return {
        "source_url": "等待官方地址",
        "collection_goal": "等待采集字段与业务目标",
        "access_authorization": "等待授权条件",
        "source_identity_schedule": "等待名称、编码和周期",
        "generate_adapter": "等待探测与适配器预览",
    }.get(step, "处理中")


@router.get("/agent/status", response_model=AgentStatusRead)
def agent_status(
    session: SessionDependency, _user: RiskQueryUser
) -> AgentStatusRead:
    settings = get_ai_settings()
    llm = get_agent_llm(settings)
    configured = settings.provider != "fake"
    return AgentStatusRead(
        llm_configured=configured,
        model=llm.model,
        tyc_enabled=get_tyc_usage(session).enabled,
        max_steps=AGENT_MAX_STEPS,
    )
