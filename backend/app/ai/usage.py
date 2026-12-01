"""大模型调用次数与 token 用量：本地记录聚合。

官方只提供余额查询，没有账户级用量接口；调用次数按
``ai_analysis_records`` 逐次记录统计（排除 ``deterministic-*`` 规则判定），
token 仅研究报告任务有记录，其余调用历史上未采集。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Final
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session
from sqlalchemy.sql.elements import ColumnElement

from app.ai.models import AIAnalysisRecord
from app.research.models import ResearchTask

SHANGHAI_TZ: Final = ZoneInfo("Asia/Shanghai")
# 规则判定的记录与真实模型调用共用一张表，统计模型调用时必须排除。
NON_MODEL_PROVIDER_PREFIX: Final = "deterministic-"
TOKEN_SCOPE: Final = "research_only"


@dataclass(frozen=True)
class CallCounts:
    today: int
    today_succeeded: int
    total: int
    total_succeeded: int


@dataclass(frozen=True)
class TokenTotals:
    input_tokens: int
    output_tokens: int
    scope: str


@dataclass(frozen=True)
class LlmUsageSnapshot:
    calls: CallCounts
    tokens: TokenTotals
    as_of: datetime


def shanghai_day_start(now_utc: datetime) -> datetime:
    """当前时刻所在 Asia/Shanghai 自然日的零点（UTC 表示）。"""
    local = now_utc.astimezone(SHANGHAI_TZ)
    return local.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(UTC)


def _count(session: Session, *filters: ColumnElement[bool]) -> int:
    statement = select(func.count()).select_from(AIAnalysisRecord).where(*filters)
    return int(session.scalar(statement) or 0)


def build_llm_usage(
    session: Session, *, now_utc: datetime | None = None
) -> LlmUsageSnapshot:
    as_of = now_utc if now_utc is not None else datetime.now(UTC)
    today_start = shanghai_day_start(as_of)
    model_call = AIAnalysisRecord.provider.not_like(f"{NON_MODEL_PROVIDER_PREFIX}%")
    succeeded = AIAnalysisRecord.status == "succeeded"

    calls = CallCounts(
        today=_count(session, model_call, AIAnalysisRecord.started_at >= today_start),
        today_succeeded=_count(
            session, model_call, succeeded, AIAnalysisRecord.started_at >= today_start
        ),
        total=_count(session, model_call),
        total_succeeded=_count(session, model_call, succeeded),
    )

    input_tokens = int(
        session.scalar(select(func.coalesce(func.sum(ResearchTask.input_tokens_used), 0)))
        or 0
    )
    output_tokens = int(
        session.scalar(select(func.coalesce(func.sum(ResearchTask.output_tokens_used), 0)))
        or 0
    )
    tokens = TokenTotals(
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        scope=TOKEN_SCOPE,
    )
    return LlmUsageSnapshot(calls=calls, tokens=tokens, as_of=as_of)
