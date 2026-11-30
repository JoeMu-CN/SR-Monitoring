"""信息源手动采集任务表（异步入队 + 轮询）。

Revision ID: 0075
Revises: 0074

背景：
- 手动刷新（单源/全量）此前是同步 HTTP 请求，采集耗时直接绑定页面停留，
  切页/断连会让用户看不到结果，重复点击还会触发域名租约 409 的“假失败”。
- 新增 ``collection_jobs`` 作为任务载体：POST 只入队并立即返回 job id，
  采集在 API 进程后台线程执行，页面通过 GET 轮询状态与结果。

upgrade 语义：
- 新建 ``collection_jobs``，含状态/计数约束与两个部分唯一索引：
  同一来源最多一个活动的单源任务，全量任务最多一个活动实例。

downgrade 语义：
- 删除该表；已采集入库的 ``collection_runs`` / 信号不受影响。
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0075"
down_revision: str | None = "0074"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE_NAME = "collection_jobs"


def upgrade() -> None:
    op.create_table(
        TABLE_NAME,
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column(
            "source_id",
            sa.BigInteger(),
            sa.ForeignKey("data_sources.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column(
            "source_ids",
            postgresql.JSONB(),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("total", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("completed", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("succeeded", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("failed", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("skipped", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("deferred", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("result", postgresql.JSONB(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("kind IN ('single', 'all')", name="ck_collection_jobs_kind"),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'succeeded', 'failed', 'deferred', 'partial')",
            name="ck_collection_jobs_status",
        ),
        sa.CheckConstraint(
            "total >= 0 AND completed >= 0 AND succeeded >= 0 AND failed >= 0 "
            "AND skipped >= 0 AND deferred >= 0",
            name="ck_collection_jobs_counts",
        ),
    )
    op.create_index("ix_collection_jobs_created", TABLE_NAME, ["created_at"], unique=False)
    op.create_index(
        "ix_collection_jobs_status_source",
        TABLE_NAME,
        ["status", "source_id"],
        unique=False,
    )
    op.create_index(
        "uq_collection_jobs_active_single",
        TABLE_NAME,
        ["source_id"],
        unique=True,
        postgresql_where=sa.text(
            "kind = 'single' AND status IN ('queued', 'running') AND source_id IS NOT NULL"
        ),
    )
    op.create_index(
        "uq_collection_jobs_active_all",
        TABLE_NAME,
        ["kind"],
        unique=True,
        postgresql_where=sa.text("kind = 'all' AND status IN ('queued', 'running')"),
    )


def downgrade() -> None:
    op.drop_index("uq_collection_jobs_active_all", table_name=TABLE_NAME)
    op.drop_index("uq_collection_jobs_active_single", table_name=TABLE_NAME)
    op.drop_index("ix_collection_jobs_status_source", table_name=TABLE_NAME)
    op.drop_index("ix_collection_jobs_created", table_name=TABLE_NAME)
    op.drop_table(TABLE_NAME)
