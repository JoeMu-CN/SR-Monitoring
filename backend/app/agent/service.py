"""两类 Agent 的独立会话编排。"""

import json
import logging
import re
from collections.abc import Callable
from datetime import UTC, datetime
from typing import cast

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.agent.answer import compose_answer
from app.agent.engine import (
    AGENT_SYSTEM_PROMPT,
    AgentCancelled,
    AgentError,
    AgentLLM,
    StepCallback,
    get_agent_llm,
    run_agent,
)
from app.agent.models import (
    AgentMessage,
    AgentRun,
    AgentRunStep,
    AgentSession,
    SourceOnboardingDraft,
)
from app.agent.planner import AgentTaskPlan, plan_task
from app.agent.schemas import (
    AgentMessageRead,
    AgentPlanRead,
    AgentSessionListItem,
    AgentSessionRead,
    ChatResponse,
    SourceOnboardingDraftRead,
)
from app.agent.source_skill import ONBOARDING_STEPS, STEP_QUESTIONS, build_source_onboarding_skill
from app.agent.source_tools import build_source_onboarding_tools
from app.agent.tools import Tool, build_tools
from app.agent.turn_tracker import (
    finish_run,
    get_run,
    is_cancelled,
    record_step,
    start_run,
)
from app.config import AGENT_COMPOSE_ENABLED, AGENT_PLANNER_ENABLED

logger = logging.getLogger(__name__)

EventSink = Callable[[dict[str, object]], None]

HISTORY_WINDOW = 8
RISK_QUERY = "risk_query"
SOURCE_ONBOARDING = "source_onboarding"
START_ONBOARDING = "开始新的信息源接入"
RESUME_ONBOARDING = "继续当前信息源接入"
_HTTPS_URL = re.compile(r"https://[^\s<>\"']+", re.IGNORECASE)
_SENSITIVE_TEXT = re.compile(
    r"(?i)(bearer\s+|token\s*[=:]\s*|api[_-]?key\s*[=:]\s*|password\s*[=:]\s*|"
    r"secret\s*[=:]\s*)([^\s,;，；]+)"
)


class AgentSessionAccessError(AgentError):
    """会话或草稿不存在，或不属于当前用户。"""


async def chat(
    session: Session,
    question: str,
    *,
    session_id: int | None = None,
    llm: AgentLLM | None = None,
    owner_user_id: int,
    run_token: str | None = None,
    event_sink: EventSink | None = None,
) -> ChatResponse:
    """风险查询 Agent：只加载只读工具；清单内核查只读已采集证据。

    ``run_token`` 存在时，会把真实执行步骤记录到进程内追踪表供前端轮询；
    ``event_sink`` 存在时，把计划、步骤、token 和最终响应以事件形式推送。
    """
    return await _chat(
        session,
        question,
        session_id=session_id,
        owner_user_id=owner_user_id,
        llm=llm,
        agent_kind=RISK_QUERY,
        tools=build_tools(now_utc=datetime.now(UTC)),
        system_prompt=AGENT_SYSTEM_PROMPT,
        run_token=run_token,
        event_sink=event_sink,
    )


async def chat_source_onboarding(
    session: Session,
    question: str,
    *,
    session_id: int | None = None,
    draft_id: int | None = None,
    llm: AgentLLM | None = None,
    owner_user_id: int,
) -> ChatResponse:
    """信息源接入 Agent：仅加载接入工具，发布和采集需要当前消息确认。"""
    active_session, draft = _load_or_create_onboarding_draft(
        session,
        session_id=session_id,
        draft_id=draft_id,
        owner_user_id=owner_user_id,
    )
    if question.strip() == START_ONBOARDING and not draft.answers:
        return _record_onboarding_prompt(
            session,
            active_session,
            draft,
            question,
            STEP_QUESTIONS["source_url"],
        )
    if question.strip() == RESUME_ONBOARDING:
        return _record_onboarding_prompt(
            session,
            active_session,
            draft,
            question,
            STEP_QUESTIONS.get(draft.current_step, "请继续当前接入配置。"),
        )
    if not _save_onboarding_answer(draft, question):
        return _record_onboarding_prompt(
            session,
            active_session,
            draft,
            question,
            STEP_QUESTIONS[draft.current_step],
        )
    tools = cast(
        list[Tool],
        build_source_onboarding_tools(
            actor_id=str(owner_user_id),
            allow_publish="确认发布" in question,
            allow_run="立即采集" in question,
            onboarding_draft_id=draft.id,
            allow_create=draft.current_step == "generate_adapter",
        ),
    )
    response = await _chat(
        session,
        question,
        session_id=active_session.id,
        owner_user_id=owner_user_id,
        llm=llm,
        agent_kind=SOURCE_ONBOARDING,
        tools=tools,
        system_prompt=build_source_onboarding_skill(
            current_step=draft.current_step,
            answers=draft.answers,
        ),
        persisted_question=_redact_sensitive_text(question),
    )
    session.refresh(draft)
    return response.model_copy(
        update={"onboarding_draft": SourceOnboardingDraftRead.model_validate(draft)}
    )


async def _chat(
    session: Session,
    question: str,
    *,
    session_id: int | None,
    owner_user_id: int,
    llm: AgentLLM | None,
    agent_kind: str,
    tools: list[Tool],
    system_prompt: str,
    persisted_question: str | None = None,
    run_token: str | None = None,
    event_sink: EventSink | None = None,
) -> ChatResponse:
    active_session = _load_or_create_session(
        session, session_id, agent_kind, owner_user_id
    )
    # 先取历史、再落当前问题：否则当前问题会同时出现在 history 和 question 中，
    # 模型同一轮看到两遍同一句话。
    history = _recent_history(session, active_session.id)
    session.add(
        AgentMessage(
            session_id=active_session.id,
            role="user",
            content=persisted_question or question,
        )
    )
    session.commit()

    active_llm = llm or get_agent_llm()

    def emit(event: dict[str, object]) -> None:
        if event_sink is not None:
            event_sink(event)

    def finish(response: ChatResponse) -> ChatResponse:
        emit({"type": "done", "response": response.model_dump(mode="json")})
        return response

    async def on_token(text: str) -> None:
        emit({"type": "token", "text": text})

    on_step: StepCallback | None = None
    if run_token is not None:
        start_run(run_token, owner_user_id)
        on_step = _step_recorder(run_token, event_sink)

    plan: AgentTaskPlan | None = None
    effective_prompt = system_prompt
    if agent_kind == RISK_QUERY and AGENT_PLANNER_ENABLED:
        plan = await _safe_plan(active_llm, question, history)
        plan_read = _plan_read(plan)
        emit(
            {
                "type": "plan",
                "plan": plan_read.model_dump(mode="json") if plan_read else None,
            }
        )
        if (
            plan is not None
            and plan.clarification
            and not (run_token is not None and is_cancelled(run_token))
        ):
            # 规划器判断缺少关键对象/时间窗：只问一个最关键的问题，不执行工具。
            answer = _redact_sensitive_text(plan.clarification)
            session.add(
                AgentMessage(
                    session_id=active_session.id,
                    role="assistant",
                    content=answer,
                )
            )
            session.commit()
            if run_token is not None:
                finish_run(run_token)
                _persist_run(
                    session,
                    active_session=active_session,
                    run_token=run_token,
                    owner_user_id=owner_user_id,
                    status="done",
                    error=None,
                    plan=plan,
                )
            return finish(
                ChatResponse(
                    session_id=active_session.id,
                    answer=answer,
                    tool_calls=[],
                    plan=plan_read,
                )
            )
        if plan is not None:
            effective_prompt = f"{system_prompt}\n\n【本轮任务计划】\n{plan.to_prompt()}"

    status = "done"
    error: str | None = None
    cancelled = False
    try:
        result = await run_agent(
            session,
            question,
            history,
            llm=active_llm,
            tools=tools,
            system_prompt=effective_prompt,
            on_step=on_step,
            cancel_check=(lambda: is_cancelled(run_token)) if run_token else None,
            on_token=on_token if event_sink is not None else None,
        )
    except AgentCancelled:
        cancelled = True
        result = None
        status = "cancelled"
    except Exception as exc:
        status = "failed"
        error = _redact_sensitive_text(str(exc)[:500])
        raise
    finally:
        if run_token is not None:
            finish_run(run_token, failed=(status == "failed"))
            _persist_run(
                session,
                active_session=active_session,
                run_token=run_token,
                owner_user_id=owner_user_id,
                status=status,
                error=error,
                plan=plan,
            )

    if cancelled or result is None:
        answer = "已停止本次查询。"
        session.add(
            AgentMessage(
                session_id=active_session.id,
                role="assistant",
                content=answer,
            )
        )
        session.commit()
        return finish(
            ChatResponse(
                session_id=active_session.id,
                answer=answer,
                tool_calls=[],
                plan=_plan_read(plan),
            )
        )

    tool_records = [
        {
            "name": call.name,
            "arguments": call.arguments,
            "result": call.result,
        }
        for call in result.tool_calls
    ]
    answer_detail = None
    if result.tool_calls and AGENT_COMPOSE_ENABLED:
        try:
            answer_detail = await compose_answer(
                active_llm,
                question=question,
                free_answer=result.answer,
                tool_calls=result.tool_calls,
            )
        except Exception:  # noqa: BLE001
            # 结构化整理是增强能力，失败不得改写已经完成的工具查询与原始回答。
            logger.exception("Agent 结构化回答整理失败，保留原始回答")
    session.add(
        AgentMessage(
            session_id=active_session.id,
            role="assistant",
            content=_redact_sensitive_text(result.answer),
            tool_calls=tool_records,
            answer_detail=(
                answer_detail.model_dump() if answer_detail is not None else {}
            ),
        )
    )
    session.commit()
    return finish(
        ChatResponse(
            session_id=active_session.id,
            answer=_redact_sensitive_text(result.answer),
            tool_calls=result.tool_calls,
            plan=_plan_read(plan),
            answer_detail=answer_detail,
        )
    )


async def _safe_plan(
    llm: AgentLLM, question: str, history: list[dict[str, str]]
) -> AgentTaskPlan | None:
    """规划失败只降级为无计划，绝不阻塞主对话。"""
    try:
        return await plan_task(llm, question, history)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Agent 任务规划失败，降级为无计划：%s", exc)
        return None


def _plan_read(plan: AgentTaskPlan | None) -> AgentPlanRead | None:
    if plan is None:
        return None
    return AgentPlanRead(
        task_type=plan.task_type,
        entities=list(plan.entities),
        time_window=plan.time_window,
        steps=list(plan.steps),
        clarification=plan.clarification,
    )


def _persist_run(
    session: Session,
    *,
    active_session: AgentSession,
    run_token: str,
    owner_user_id: int,
    status: str,
    error: str | None,
    plan: AgentTaskPlan | None,
) -> None:
    """把本次运行与步骤写入数据库；失败只记日志，不影响主回答。"""
    snapshot = get_run(run_token, owner_user_id)
    try:
        run = session.scalar(
            select(AgentRun).where(AgentRun.run_token == run_token)
        )
        if run is None:
            run = AgentRun(
                run_token=run_token,
                session_id=active_session.id,
                owner_user_id=owner_user_id,
            )
            session.add(run)
            session.flush()
        run.status = status
        run.task_type = plan.task_type if plan is not None else None
        run.plan = plan.to_dict() if plan is not None else {}
        run.error = error
        run.finished_at = datetime.now(UTC)
        session.execute(delete(AgentRunStep).where(AgentRunStep.run_id == run.id))
        if snapshot is not None:
            session.add_all(
                [
                    AgentRunStep(
                        run_id=run.id,
                        index=step.index,
                        kind=step.kind,
                        tool=step.tool,
                        detail=step.detail,
                    )
                    for step in snapshot.steps
                ]
            )
        session.commit()
    except Exception:  # noqa: BLE001
        session.rollback()
        logger.exception("Agent 运行记录落库失败：token=%s", run_token)


def _step_recorder(
    run_token: str, event_sink: EventSink | None = None
) -> StepCallback:
    """构造绑定 run_token 的步骤回调，避免在 ReAct 循环内反复捕获上下文。"""

    def record(kind: str, tool: str | None) -> None:
        record_step(run_token, kind, tool)
        if event_sink is not None:
            event_sink({"type": "step", "kind": kind, "tool": tool})

    return record


def list_risk_sessions(
    session: Session, *, owner_user_id: int, limit: int = 50
) -> list[AgentSessionListItem]:
    """列出当前用户的风险查询会话，按最近消息时间倒序。"""
    message_count = (
        select(func.count(AgentMessage.id))
        .where(AgentMessage.session_id == AgentSession.id)
        .scalar_subquery()
    )
    first_user = (
        select(AgentMessage.content)
        .where(
            AgentMessage.session_id == AgentSession.id,
            AgentMessage.role == "user",
        )
        .order_by(AgentMessage.id)
        .limit(1)
        .scalar_subquery()
    )
    last_message_at = (
        select(func.max(AgentMessage.created_at))
        .where(AgentMessage.session_id == AgentSession.id)
        .scalar_subquery()
    )
    rows = session.execute(
        select(AgentSession, message_count, first_user, last_message_at)
        .where(
            AgentSession.owner_user_id == owner_user_id,
            AgentSession.agent_kind == RISK_QUERY,
        )
        .order_by(
            func.coalesce(last_message_at, AgentSession.created_at).desc(),
            AgentSession.id.desc(),
        )
        .limit(limit)
    ).all()
    return [
        AgentSessionListItem(
            id=item.id,
            title=_session_title(title),
            agent_kind=item.agent_kind,
            message_count=int(count or 0),
            updated_at=last_at or item.updated_at,
        )
        for item, count, title, last_at in rows
    ]


def get_risk_session(
    session: Session, *, session_id: int, owner_user_id: int
) -> AgentSessionRead:
    """读取本人的风险查询会话与全部消息；不存在或越权返回 404 语义。"""
    active_session = session.scalar(
        select(AgentSession).where(
            AgentSession.id == session_id,
            AgentSession.owner_user_id == owner_user_id,
            AgentSession.agent_kind == RISK_QUERY,
        )
    )
    if active_session is None:
        raise AgentSessionAccessError("会话不存在或无权访问")
    messages = list(
        session.scalars(
            select(AgentMessage)
            .where(AgentMessage.session_id == active_session.id)
            .order_by(AgentMessage.id)
        )
    )
    title = next(
        (message.content for message in messages if message.role == "user"),
        None,
    )
    return AgentSessionRead(
        id=active_session.id,
        title=_session_title(title),
        agent_kind=active_session.agent_kind,
        messages=[
            AgentMessageRead(
                id=message.id,
                role=message.role,
                content=message.content,
                tool_calls=message.tool_calls or [],
                answer_detail=message.answer_detail or {},
                created_at=message.created_at,
            )
            for message in messages
        ],
    )


def _session_title(content: str | None) -> str:
    text = " ".join((content or "").split())
    return text[:80] if text else "新对话"


def _load_or_create_session(
    session: Session, session_id: int | None, agent_kind: str, owner_user_id: int
) -> AgentSession:
    if session_id is not None:
        existing = session.scalar(
            select(AgentSession).where(
                AgentSession.id == session_id,
                AgentSession.owner_user_id == owner_user_id,
            )
        )
        if existing is None:
            raise AgentSessionAccessError("会话不存在或无权访问")
        if existing.agent_kind != agent_kind:
            raise AgentError("会话属于另一 Agent，不能跨类型复用")
        return existing
    created = AgentSession(agent_kind=agent_kind, owner_user_id=owner_user_id)
    session.add(created)
    session.commit()
    session.refresh(created)
    return created


def _recent_history(session: Session, session_id: int) -> list[dict[str, str]]:
    rows = session.scalars(
        select(AgentMessage)
        .where(AgentMessage.session_id == session_id)
        .order_by(AgentMessage.id.desc())
        .limit(HISTORY_WINDOW)
    ).all()
    return [
        {"role": message.role, "content": _history_content(message)}
        for message in reversed(rows)
    ]


def _history_content(message: AgentMessage) -> str:
    """assistant 历史附带紧凑工具证据摘要，让追问能引用上一轮结果。

    只回放摘要（状态/计数/前三条/关键 ID），不回放原始大 JSON，避免上下文膨胀。
    """
    if message.role != "assistant" or not message.tool_calls:
        return message.content
    digest = _tool_evidence_digest(message.tool_calls)
    if not digest:
        return message.content
    return f"{message.content}\n\n[上一轮工具证据摘要]\n{digest}"


def _tool_evidence_digest(tool_calls: list[dict[str, object]]) -> str:
    lines: list[str] = []
    for call in tool_calls:
        name = str(call.get("name") or "")
        result = call.get("result")
        if not isinstance(result, dict):
            continue
        summary: dict[str, object] = {
            key: result[key]
            for key in (
                "status",
                "total",
                "alert_ids",
                "supplier_id",
                "supplier_code",
                "company_name",
                "event_id",
                "current_alert_count",
            )
            if key in result
        }
        items = result.get("items")
        if isinstance(items, list) and items:
            summary["items"] = items[:3]
        text = json.dumps(summary, ensure_ascii=False, default=str)
        lines.append(f"- {name}: {text[:600]}")
    return "\n".join(lines)[:2400]


def _load_or_create_onboarding_draft(
    session: Session,
    *,
    session_id: int | None,
    draft_id: int | None,
    owner_user_id: int,
) -> tuple[AgentSession, SourceOnboardingDraft]:
    if draft_id is not None:
        draft = session.scalar(
            select(SourceOnboardingDraft)
            .join(
                AgentSession,
                SourceOnboardingDraft.agent_session_id == AgentSession.id,
            )
            .where(
                SourceOnboardingDraft.id == draft_id,
                AgentSession.owner_user_id == owner_user_id,
            )
        )
        if draft is None:
            raise AgentSessionAccessError("信息源接入草稿不存在或无权访问")
        if draft.source_id is not None:
            raise AgentError("该草稿已生成正式信息源，请在信息源管理页继续操作")
        if session_id is not None and session_id != draft.agent_session_id:
            raise AgentError("草稿与会话不匹配")
        return (
            _load_or_create_session(
                session, draft.agent_session_id, SOURCE_ONBOARDING, owner_user_id
            ),
            draft,
        )

    active_session = _load_or_create_session(
        session, session_id, SOURCE_ONBOARDING, owner_user_id
    )
    draft = session.scalar(
        select(SourceOnboardingDraft).where(
            SourceOnboardingDraft.agent_session_id == active_session.id
        )
    )
    if draft is None:
        draft = SourceOnboardingDraft(
            agent_session_id=active_session.id,
            actor_id=str(owner_user_id),
            current_step="source_url",
            answers={},
        )
        session.add(draft)
        session.commit()
        session.refresh(draft)
    return active_session, draft


def _save_onboarding_answer(draft: SourceOnboardingDraft, question: str) -> bool:
    if draft.current_step not in ONBOARDING_STEPS or draft.current_step == "generate_adapter":
        return True
    cleaned = _onboarding_answer(draft.current_step, question)
    if not cleaned:
        return False
    answers = dict(draft.answers)
    answers[draft.current_step] = cleaned
    draft.answers = answers
    draft.current_step = ONBOARDING_STEPS[
        ONBOARDING_STEPS.index(draft.current_step) + 1
    ]
    return True


def _onboarding_answer(step: str, question: str) -> str | None:
    text = _redact_sensitive_text(question).strip()
    if step == "source_url":
        match = _HTTPS_URL.search(question)
        return match.group(0).rstrip("。；，,.)]") if match else None
    return text or None


def _record_onboarding_prompt(
    session: Session,
    active_session: AgentSession,
    draft: SourceOnboardingDraft,
    question: str,
    answer: str,
) -> ChatResponse:
    session.add_all(
        [
            AgentMessage(
                session_id=active_session.id,
                role="user",
                content=_redact_sensitive_text(question),
            ),
            AgentMessage(
                session_id=active_session.id,
                role="assistant",
                content=answer,
            ),
        ]
    )
    session.commit()
    session.refresh(draft)
    return ChatResponse(
        session_id=active_session.id,
        answer=answer,
        tool_calls=[],
        onboarding_draft=SourceOnboardingDraftRead.model_validate(draft),
    )


def _redact_sensitive_text(text: str) -> str:
    return _SENSITIVE_TEXT.sub(lambda match: f"{match.group(1)}***", text)
