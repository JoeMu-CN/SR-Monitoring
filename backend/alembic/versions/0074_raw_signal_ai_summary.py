"""采集记录增加 AI 摘要列（列表/详情优先展示）。

Revision ID: 0074
Revises: 0073

背景：
- AI 分析本就产出 ``SignalAnalysisResult.summary_zh``，但此前只落入风险事件，
  采集记录列表仍显示由 raw_data/content 派生的机械摘要。
- 新增可空 ``ai_summary`` 承接该自然语言摘要；旧行保持 NULL，读取侧回退既有
  派生摘要，因此历史数据与未分析信号的行为不变。

upgrade 语义：
- 为 ``raw_signals`` 增加可空 ``ai_summary``（Text），不改动既有列与数据。

downgrade 语义：
- 删除 ``ai_summary``；回退后读取侧只走派生摘要，无其他数据丢失。
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0074"
down_revision: str | None = "0073"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE_NAME = "raw_signals"
COLUMN_NAME = "ai_summary"


def upgrade() -> None:
    op.add_column(TABLE_NAME, sa.Column(COLUMN_NAME, sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column(TABLE_NAME, COLUMN_NAME)
