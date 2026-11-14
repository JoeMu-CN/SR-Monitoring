"""Agent 消息增加结构化研判结果。

Revision ID: 0071
Revises: 0070

背景：
- 自由文本回答无法稳定呈现“结论 / 证据引用 / 证据缺口 / 追问建议”。
- 结构化结果由一次独立的整理调用生成，解析失败时为空，不影响原始回答。

upgrade 语义：
- ``agent_messages`` 新增 ``answer_detail`` JSONB，旧行默认空对象。
- 只保存受限字段，不保存模型隐藏思维链或原始工具结果全文。

downgrade 语义：
- 删除该列；消息正文与工具调用记录不变。
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0071"
down_revision: str | None = "0070"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "agent_messages",
        sa.Column(
            "answer_detail",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_column("agent_messages", "answer_detail")
