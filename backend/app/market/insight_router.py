"""行情监控 LLM 解读 API（``/api/v1/market/insights``）。

- ``GET /insights``：只读快照 + 现有解读，**绝不触发模型**。返回所有启用指标，
  尚无解读行的指标状态为 ``pending``（仅响应态，不落库）；``stale_codes`` 指出
  哪些指标需要重新生成。
- ``POST /insights/generate``：幂等生成入口。前端打开页签且指纹过期时调用一次；
  指纹未变、冷却未到、当日额度耗尽或另一请求正在生成时都直接返回缓存。
  模型故障不抛 HTTP 错误，落 failed 行后照常 200（页面继续展示缓存与错误原因）。

两个接口都要求 ``PERM_RISK_VIEW``；写入口额外要求 CSRF（沿用 ``api.request``
的既有注入）。解读只由本入口按需触发，不进调度器。
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.auth.models import User
from app.auth.security import PERM_RISK_VIEW, require_permission, verify_csrf
from app.database import get_session
from app.market.insight_schemas import MarketInsightListResponse
from app.market.insight_service import generate_insights, insight_state

router = APIRouter(prefix="/api/v1/market", tags=["行情解读"])

SessionDependency = Annotated[Session, Depends(get_session)]
RiskView = Annotated[User, Depends(require_permission(PERM_RISK_VIEW))]
CsrfGuard = Annotated[None, Depends(verify_csrf)]


@router.get("/insights", response_model=MarketInsightListResponse)
def get_market_insights(
    session: SessionDependency, _user: RiskView
) -> MarketInsightListResponse:
    """只读：不调用模型、不写库。"""
    return insight_state(session)


@router.post("/insights/generate", response_model=MarketInsightListResponse)
def generate_market_insights(
    session: SessionDependency,
    _user: RiskView,
    _csrf: CsrfGuard,
) -> MarketInsightListResponse:
    """按需生成 stale 指标的解读；幂等且不因模型故障抛错。"""
    return generate_insights(session)
