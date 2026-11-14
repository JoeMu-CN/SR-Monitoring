from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    session_id: int | None = None
    draft_id: int | None = None
    run_token: str | None = Field(
        default=None,
        max_length=64,
        pattern=r"^[A-Za-z0-9_-]+$",
    )


class AgentStepRead(BaseModel):
    """单条真实执行步骤（只记录模型调用与工具执行，不含模型隐藏思维链）。"""

    index: int
    kind: str
    tool: str | None = None
    detail: str | None = None


class AgentRunStepsRead(BaseModel):
    """一次运行的步骤快照，供前端轮询展示。"""

    run_token: str
    status: str
    steps: list[AgentStepRead]


class AgentPlanRead(BaseModel):
    """本轮回调给前端的任务计划；只含任务框架，不含模型隐藏思维链。"""

    task_type: str
    entities: list[str] = Field(default_factory=list)
    time_window: str | None = None
    steps: list[str] = Field(default_factory=list)
    clarification: str | None = None


class AgentConclusionRead(BaseModel):
    text: str
    kind: Literal["fact", "inference", "prediction"] = "inference"
    evidence_refs: list[str] = Field(default_factory=list)


class AgentEvidenceRead(BaseModel):
    id: str
    type: str
    title: str
    source: str | None = None
    url: str | None = None
    summary: str | None = None


class AgentProposedActionRead(BaseModel):
    type: Literal["navigate", "suggest_query", "open_verify"] = "suggest_query"
    label: str
    payload: dict[str, object] = Field(default_factory=dict)


class AgentAnswerRead(BaseModel):
    """结构化研判结果；summary 与自由文本回答并存，旧客户端可继续读 answer。"""

    summary: str
    conclusions: list[AgentConclusionRead] = Field(default_factory=list)
    evidence: list[AgentEvidenceRead] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)
    next_questions: list[str] = Field(default_factory=list)
    proposed_actions: list[AgentProposedActionRead] = Field(default_factory=list)


class AgentSessionListItem(BaseModel):
    id: int
    title: str
    agent_kind: str
    message_count: int
    updated_at: datetime


class AgentSessionListResponse(BaseModel):
    items: list[AgentSessionListItem]


class AgentMessageRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    role: str
    content: str
    tool_calls: list[dict[str, object]]
    answer_detail: dict[str, object] = Field(default_factory=dict)
    created_at: datetime


class AgentSessionRead(BaseModel):
    id: int
    title: str
    agent_kind: str
    messages: list[AgentMessageRead]


class ToolCallInfo(BaseModel):
    name: str
    arguments: dict[str, object]
    result: dict[str, object]


class SourceOnboardingDraftRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    agent_session_id: int | None
    source_id: int | None
    actor_id: str | None
    current_step: str
    answers: dict[str, str]
    created_at: datetime
    updated_at: datetime


class SourceOnboardingDraftBoxItem(BaseModel):
    kind: str
    title: str
    detail: str
    draft_id: int | None = None
    session_id: int | None = None
    source_id: int | None = None
    source_code: str | None = None
    current_step: str | None = None
    updated_at: datetime


class SourceOnboardingDraftBoxResponse(BaseModel):
    items: list[SourceOnboardingDraftBoxItem]


class ChatResponse(BaseModel):
    session_id: int
    answer: str
    tool_calls: list[ToolCallInfo]
    onboarding_draft: SourceOnboardingDraftRead | None = None
    plan: AgentPlanRead | None = None
    answer_detail: AgentAnswerRead | None = None


class AgentStatusRead(BaseModel):
    llm_configured: bool
    model: str
    tyc_enabled: bool
    max_steps: int
