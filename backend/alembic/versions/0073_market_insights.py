"""行情监控 LLM 解读表（一行一指标，覆盖写）。

Revision ID: 0073
Revises: 0072

背景：
- 「情报聚合 → 行情监控」页签需要为每条行情指标展示「简要解读 + 对策建议」。
- 一期只讲读数形态与采购传导：不喂 thresholds / tripped 状态，避免判定语义
  从后门回到行情模块（行情模块的口径是「只做记录」）。
- 解读内容只是展示层的缓存，按指标唯一；指纹未变或未过冷却期时直接复用，
  不重复消耗模型额度。

upgrade 语义：
- 新增 ``market_insights``：指标代码唯一（覆盖写）、报告正文、建议数组、
  provider/model、提示词版本、状态（ready/failed）、错误原因、输入指纹与生成时间。
- 新增 ``(status, generated_at)`` 组合索引，支撑「定位最近一次成功生成」。

downgrade 语义：
- 先删索引再删表；行情读数、指标注册表与提醒链路不受影响（本表不引用它们）。
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0073"
down_revision: str | None = "0072"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE_NAME = "market_insights"
INDEX_NAME = "ix_market_insights_status_generated"


def upgrade() -> None:
    op.create_table(
        TABLE_NAME,
        sa.Column("id", sa.BigInteger(), sa.Identity(), nullable=False),
        sa.Column("indicator_code", sa.String(length=64), nullable=False),
        sa.Column("report_zh", sa.Text(), nullable=True),
        sa.Column(
            "suggestions",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("provider", sa.String(length=64), nullable=True),
        sa.Column("model", sa.String(length=128), nullable=True),
        sa.Column("prompt_version", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("input_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("generated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "indicator_code", name="uq_market_insights_indicator_code"
        ),
        sa.CheckConstraint(
            "status IN ('ready', 'failed')", name="ck_market_insights_status"
        ),
    )
    op.create_index(INDEX_NAME, TABLE_NAME, ["status", "generated_at"])


def downgrade() -> None:
    op.drop_index(INDEX_NAME, table_name=TABLE_NAME)
    op.drop_table(TABLE_NAME)
