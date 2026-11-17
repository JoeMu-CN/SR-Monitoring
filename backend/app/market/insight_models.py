"""行情监控 LLM 解读表：一行对应一个启用指标的一份解读缓存。

与 ``risk_alerts`` / ``intelligence_reports`` 完全解耦：这里不引用事件、不产生
提醒、不写等级或评分，只保存「读数形态解读 + 采购动作建议」这一展示层缓存。

覆盖写与指纹
-------------
``indicator_code`` 唯一：同一指标只有一份最新解读，重新生成直接更新该行，
不保留历史版本（历史读数本身仍在 ``raw_signals``，不受影响）。

``input_fingerprint`` 是后端按快照算出的指纹（见 ``insight_service``）。生成前
比较指纹即可判断「读数是否变化」，避免为了判新旧而反复调用模型。

状态（status）
--------------
- ``ready``：生成并通过服务端数值护栏，``report_zh`` / ``suggestions`` 可用；
- ``failed``：模型调用失败或报告里出现输入中不存在的百分数；``error`` 记录原因。

失败行**不认领当前指纹**（保留旧指纹，新行为空串），因此它仍被判定为 stale，
冷却期结束后可以重试；冷却是按 ``generated_at`` 全局判断的，失败行同样受约束，
避免失败风暴。响应里的 ``pending`` 只表示「尚无解读行」，不落库。
"""

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    Identity,
    Index,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class MarketInsight(Base):
    __tablename__ = "market_insights"
    __table_args__ = (
        UniqueConstraint(
            "indicator_code", name="uq_market_insights_indicator_code"
        ),
        CheckConstraint(
            "status IN ('ready', 'failed')", name="ck_market_insights_status"
        ),
        Index("ix_market_insights_status_generated", "status", "generated_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    indicator_code: Mapped[str] = mapped_column(String(64))
    report_zh: Mapped[str | None] = mapped_column(Text)
    suggestions: Mapped[list[str]] = mapped_column(
        JSONB, server_default="'[]'::jsonb", nullable=False
    )
    provider: Mapped[str | None] = mapped_column(String(64))
    model: Mapped[str | None] = mapped_column(String(128))
    prompt_version: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16))
    error: Mapped[str | None] = mapped_column(Text)
    #: 生成时输入快照的 sha256；失败行保留旧指纹（新行为空串）以便冷却后重试。
    input_fingerprint: Mapped[str] = mapped_column(String(64))
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
