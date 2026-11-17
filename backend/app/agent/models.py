from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class AgentSession(Base):
    """一次多轮对话的会话容器。"""

    __tablename__ = "agent_sessions"
    __table_args__ = (
        CheckConstraint(
            "agent_kind IN ('risk_query', 'source_onboarding')",
            name="ck_agent_sessions_agent_kind",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    agent_kind: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'risk_query'")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    # 会话归属用户；为按用户隔离做准备（Phase 2 落地查询过滤）
    owner_user_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    messages: Mapped[list["AgentMessage"]] = relationship(
        back_populates="session", cascade="all, delete-orphan", passive_deletes=True
    )


class AgentMessage(Base):
    """对话消息，含工具调用审计记录。"""

    __tablename__ = "agent_messages"
    __table_args__ = (
        Index("ix_agent_messages_session_created", "session_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    session_id: Mapped[int] = mapped_column(
        ForeignKey("agent_sessions.id", ondelete="CASCADE")
    )
    role: Mapped[str] = mapped_column(Text)  # user / assistant
    content: Mapped[str] = mapped_column(Text)
    # 每条：{"name": str, "arguments": {...}, "result": {...}}
    tool_calls: Mapped[list[dict[str, object]]] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb")
    )
    # 结构化研判结果：summary/conclusions/evidence/gaps/next_questions。
    answer_detail: Mapped[dict[str, object]] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    session: Mapped[AgentSession] = relationship(back_populates="messages")


class AgentRun(Base):
    """一次 Agent 运行的持久化记录，用于审计、重启后查询与取消状态。"""

    __tablename__ = "agent_runs"
    __table_args__ = (
        UniqueConstraint("run_token", name="uq_agent_runs_token"),
        Index("ix_agent_runs_session_started", "session_id", "started_at"),
        CheckConstraint(
            "status IN ('running','done','cancelled','failed')",
            name="ck_agent_runs_status",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    run_token: Mapped[str] = mapped_column(Text)
    session_id: Mapped[int] = mapped_column(
        ForeignKey("agent_sessions.id", ondelete="CASCADE")
    )
    owner_user_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    status: Mapped[str] = mapped_column(
        Text, default="running", server_default=text("'running'")
    )
    task_type: Mapped[str | None] = mapped_column(Text)
    plan: Mapped[dict[str, object]] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb")
    )
    error: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    steps: Mapped[list["AgentRunStep"]] = relationship(
        back_populates="run",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="AgentRunStep.index",
    )


class AgentRunStep(Base):
    """一次运行中的真实步骤快照；只记录模型调用与工具执行，不保存隐藏思维链。"""

    __tablename__ = "agent_run_steps"
    __table_args__ = (
        UniqueConstraint("run_id", "index", name="uq_agent_run_steps_index"),
        Index("ix_agent_run_steps_run_index", "run_id", "index"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    run_id: Mapped[int] = mapped_column(
        ForeignKey("agent_runs.id", ondelete="CASCADE")
    )
    index: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(Text)
    tool: Mapped[str | None] = mapped_column(Text)
    detail: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    run: Mapped[AgentRun] = relationship(back_populates="steps")


class SourceOnboardingDraft(Base):
    """信息源接入过程中的可恢复草稿，不保存明文凭据。"""

    __tablename__ = "source_onboarding_drafts"
    __table_args__ = (
        UniqueConstraint("agent_session_id", name="uq_source_onboarding_drafts_session"),
        Index("ix_source_onboarding_drafts_updated", "updated_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    agent_session_id: Mapped[int | None] = mapped_column(
        ForeignKey("agent_sessions.id", ondelete="SET NULL")
    )
    source_id: Mapped[int | None] = mapped_column(
        ForeignKey("data_sources.id", ondelete="SET NULL")
    )
    actor_id: Mapped[str | None] = mapped_column(Text)
    current_step: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'source_url'")
    )
    answers: Mapped[dict[str, str]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class SupplierPersonnelSnapshot(Base):
    """天眼查「参保人数 / 人员规模」快照，用于跨期人员变化比对。

    每次核查只保存报告里明确披露的参保人数与人员规模；缺失参保人数的报告不写
    空快照。``captured_at`` 取报告 ``generated_at``，同一供应商按该时间排序即可
    找到上一条快照。变化结论（本次/上期/增减/百分比）由
    ``app.agent.tyc_personnel`` 确定性计算，本表只负责留痕。
    """

    __tablename__ = "supplier_personnel_snapshots"
    __table_args__ = (
        Index(
            "ix_supplier_personnel_snapshots_supplier_captured",
            "supplier_id",
            "captured_at",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    supplier_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("suppliers.id", ondelete="CASCADE"), nullable=False
    )
    # 冗余供应商编码：便于审计与按编码直接查询，不参与外键关系。
    supplier_code: Mapped[str] = mapped_column(Text, nullable=False)
    insured_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    personnel_scale: Mapped[str | None] = mapped_column(Text, nullable=True)
    captured_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    signal_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("raw_signals.id", ondelete="SET NULL"),
        nullable=True,
    )
    source: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'tianyancha'")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class TycUsageRecord(Base):
    """天眼查调用计费记录。

    计费口径（与天眼查 AI 平台一致）：成功且返回有效结果计 1 次；
    报错、全部无结果、系统异常和未配置计 0 次。
    """

    __tablename__ = "tyc_usage_records"
    __table_args__ = (
        Index("ix_tyc_usage_records_called_at", "called_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    tool_name: Mapped[str] = mapped_column(Text)
    company_name: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)  # success / empty / error / not_configured
    called_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
