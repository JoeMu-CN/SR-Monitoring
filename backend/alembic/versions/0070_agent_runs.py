"""Agent 运行记录与步骤快照。

Revision ID: 0070
Revises: 0069

背景：
- 运行步骤此前只存在进程内 dict，进程重启或多进程部署后无法查询，也缺少
  可审计的结束状态与失败原因。
- 运行记录只保存真实步骤类型、工具名和受限 detail，不保存模型隐藏思维链、
  原始工具结果全文或凭据。

upgrade 语义：
- 新增 ``agent_runs``：一次运行的 token、归属会话/用户、状态、任务类型、
  计划摘要、错误与起止时间。
- 新增 ``agent_run_steps``：按 ``index`` 唯一记录真实步骤。
- 两表随会话级联删除；用户删除后归属置空，保留审计行。

downgrade 语义：
- 删除两张表；既有会话与消息不受影响。
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0070"
down_revision: str | None = "0069"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "agent_runs",
        sa.Column("id", sa.BigInteger(), sa.Identity(), nullable=False),
        sa.Column("run_token", sa.Text(), nullable=False),
        sa.Column("session_id", sa.BigInteger(), nullable=False),
        sa.Column("owner_user_id", sa.BigInteger(), nullable=True),
        sa.Column(
            "status",
            sa.Text(),
            server_default=sa.text("'running'"),
            nullable=False,
        ),
        sa.Column("task_type", sa.Text(), nullable=True),
        sa.Column(
            "plan",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(
            ["session_id"], ["agent_sessions.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["owner_user_id"], ["users.id"], ondelete="SET NULL"
        ),
        sa.UniqueConstraint("run_token", name="uq_agent_runs_token"),
        sa.CheckConstraint(
            "status IN ('running','done','cancelled','failed')",
            name="ck_agent_runs_status",
        ),
    )
    op.create_index(
        "ix_agent_runs_session_started",
        "agent_runs",
        ["session_id", "started_at"],
    )

    op.create_table(
        "agent_run_steps",
        sa.Column("id", sa.BigInteger(), sa.Identity(), nullable=False),
        sa.Column("run_id", sa.BigInteger(), nullable=False),
        sa.Column("index", sa.Integer(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("tool", sa.Text(), nullable=True),
        sa.Column("detail", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["run_id"], ["agent_runs.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("run_id", "index", name="uq_agent_run_steps_index"),
    )
    op.create_index(
        "ix_agent_run_steps_run_index",
        "agent_run_steps",
        ["run_id", "index"],
    )


def downgrade() -> None:
    op.drop_index("ix_agent_run_steps_run_index", table_name="agent_run_steps")
    op.drop_table("agent_run_steps")
    op.drop_index("ix_agent_runs_session_started", table_name="agent_runs")
    op.drop_table("agent_runs")
