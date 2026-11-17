"""天眼查人员快照表（阶段 2：跨期人员变化比对）。

Revision ID: 0072
Revises: 0071

背景：
- 基础工商报告已披露「参保人数 / 人员规模」，但此前只在报告信号里留作证据，
  无法跨期比较人员规模的收缩或扩张。
- 本表按核查时刻保存供应商人员快照，供阶段 2 确定性比对与阶段 3 研判引用；
  本阶段不写评分规则、不接 LLM。

upgrade 语义：
- 新增 ``supplier_personnel_snapshots``：供应商外键（随供应商删除级联）、冗余
  供应商编码、参保人数、人员规模、快照时刻、来源信号（信号删除后置空）、
  来源标识与创建时间。
- 新增 ``(supplier_id, captured_at)`` 组合索引，支撑「取上一条快照」。

downgrade 语义：
- 先删索引再删表；既有报告信号、供应商与计费数据不受影响。
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0072"
down_revision: str | None = "0071"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE_NAME = "supplier_personnel_snapshots"
INDEX_NAME = "ix_supplier_personnel_snapshots_supplier_captured"


def upgrade() -> None:
    op.create_table(
        TABLE_NAME,
        sa.Column("id", sa.BigInteger(), sa.Identity(), nullable=False),
        sa.Column("supplier_id", sa.BigInteger(), nullable=False),
        sa.Column("supplier_code", sa.Text(), nullable=False),
        sa.Column("insured_count", sa.Integer(), nullable=True),
        sa.Column("personnel_scale", sa.Text(), nullable=True),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("signal_id", sa.BigInteger(), nullable=True),
        sa.Column(
            "source",
            sa.Text(),
            server_default=sa.text("'tianyancha'"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(
            ["supplier_id"], ["suppliers.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["signal_id"], ["raw_signals.id"], ondelete="SET NULL"
        ),
    )
    op.create_index(
        INDEX_NAME,
        TABLE_NAME,
        ["supplier_id", "captured_at"],
    )


def downgrade() -> None:
    op.drop_index(INDEX_NAME, table_name=TABLE_NAME)
    op.drop_table(TABLE_NAME)
