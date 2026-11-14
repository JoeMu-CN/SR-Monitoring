"""Agent 工具白名单。

风险查询助手默认只加载 ``ReadOnlyVerifyCompanyTool``：清单内供应商返回最近一次
已采集证据并提示需在供应商页确认，清单外企业实时查询但不落库；``query_suppliers``
/ ``query_current_alerts`` / ``get_alert_detail`` / ``get_supplier_360`` /
``get_budget`` 均严格只读。已批准的 ``VerifyCompanyTool`` 仍保留给实时完整核查
流程（会写证据与正式告警），但不进入助手白名单。

其余写操作（加入监控、启停供应商等）仍必须由用户在前端确认后走既有 API。
"""

from datetime import UTC, datetime
from typing import Protocol

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.agent.budget import get_tyc_usage
from app.agent.insight_tools import (
    AnalyzeRegionImpactTool,
    GetMonitoringStatusTool,
    GetResearchReportTool,
    ListResearchReportsTool,
    QueryAlertTrendTool,
    QueryIntelligenceTool,
)
from app.agent.supplier_tyc import format_tyc_signal_result, latest_tyc_signals_for_supplier
from app.agent.tyc_gateway import TycGateway, build_tyc_gateway
from app.agent.tyc_quota import (
    NOT_CONFIGURED_MESSAGE,
    TycQuotaExecutionResult,
    TycQuotaOutcome,
    execute_tyc_tool_with_quota,
)
from app.risks.models import (
    EventEntity,
    EventLocation,
    RiskAlert,
    RiskEvent,
    RiskEventSignal,
    SupplierEventMatch,
)
from app.risks.query_validity import current_alert_condition
from app.signals.models import RawSignal
from app.suppliers.models import Supplier, SupplierAlias, SupplierProduct, SupplierSite

MAX_ALERT_RESULTS = 50
MAX_SUPPLIER_RESULTS = 50
RESULT_TEXT_LIMIT = 4000


class Tool(Protocol):
    name: str
    description: str
    parameters: dict[str, object]

    async def execute(
        self, arguments: dict[str, object], session: Session
    ) -> dict[str, object]: ...


class QuerySuppliersTool:
    name = "query_suppliers"
    description = (
        "查询监控清单内的供应商及其生产地点、供应产品。关键词可匹配供应商名称、"
        "编码、行业、别名、生产地点城市/名称/地址和产品名称。只读。"
    )
    parameters: dict[str, object] = {
        "type": "object",
        "properties": {
            "keyword": {
                "type": "string",
                "description": "供应商名称、地点、产品或行业关键词，可省略",
            },
            "limit": {"type": "integer", "minimum": 1, "maximum": MAX_SUPPLIER_RESULTS},
        },
    }

    async def execute(
        self, arguments: dict[str, object], session: Session
    ) -> dict[str, object]:
        keyword = str(arguments.get("keyword") or "").strip()
        limit = _bounded_int(arguments.get("limit"), 10, MAX_SUPPLIER_RESULTS)
        query = select(Supplier).where(Supplier.enabled.is_(True))
        if keyword:
            pattern = f"%{keyword}%"
            query = query.where(
                or_(
                    Supplier.legal_name.ilike(pattern),
                    Supplier.supplier_code.ilike(pattern),
                    Supplier.industry.ilike(pattern),
                    Supplier.sites.any(
                        or_(
                            SupplierSite.city.ilike(pattern),
                            SupplierSite.site_name.ilike(pattern),
                            SupplierSite.address.ilike(pattern),
                        )
                    ),
                    Supplier.products.any(SupplierProduct.name.ilike(pattern)),
                    Supplier.aliases.any(SupplierAlias.alias.ilike(pattern)),
                )
            )
        suppliers = list(session.scalars(query.order_by(Supplier.supplier_code).limit(limit)))
        return {
            "total": len(suppliers),
            "items": [
                {
                    "id": s.id,
                    "supplier_code": s.supplier_code,
                    "legal_name": s.legal_name,
                    "country_code": s.country_code,
                    "registry_no": s.registry_no,
                    "sites": [
                        {"site_name": site.site_name, "city": site.city, "address": site.address}
                        for site in _sites(session, s.id)
                    ],
                    "products": [
                        {"name": p.name, "keywords": p.keywords}
                        for p in _products(session, s.id)
                    ],
                }
                for s in suppliers
            ],
        }


class QueryCurrentAlertsTool:
    name = "query_current_alerts"
    description = "查询当前有效的 P1-P4 风险提醒，可按等级、供应商、城市和产品筛选。只读。"
    parameters: dict[str, object] = {
        "type": "object",
        "properties": {
            "level": {"type": "string", "enum": ["P1", "P2", "P3", "P4"]},
            "supplier_name": {"type": "string"},
            "city": {"type": "string"},
            "product": {"type": "string"},
            "limit": {"type": "integer", "minimum": 1, "maximum": MAX_ALERT_RESULTS},
        },
    }

    def __init__(self, *, now_utc: datetime | None = None) -> None:
        self.now_utc = now_utc

    async def execute(
        self, arguments: dict[str, object], session: Session
    ) -> dict[str, object]:
        now_utc = self.now_utc or datetime.now(UTC)
        filters = [current_alert_condition(now_utc)]
        if level := str(arguments.get("level") or "").strip():
            filters.append(RiskAlert.level == level)
        supplier_name = str(arguments.get("supplier_name") or "").strip()
        if supplier_name:
            filters.append(Supplier.legal_name.ilike(f"%{supplier_name}%"))
        city = str(arguments.get("city") or "").strip()
        if city:
            filters.append(SupplierSite.city.ilike(f"%{city}%"))
        product = str(arguments.get("product") or "").strip()
        if product:
            filters.append(SupplierProduct.name.ilike(f"%{product}%"))
        limit = _bounded_int(arguments.get("limit"), 20, MAX_ALERT_RESULTS)

        query = (
            select(RiskAlert, SupplierEventMatch, RiskEvent, Supplier)
            .join(SupplierEventMatch, RiskAlert.match_id == SupplierEventMatch.id)
            .join(RiskEvent, SupplierEventMatch.event_id == RiskEvent.id)
            .join(Supplier, SupplierEventMatch.supplier_id == Supplier.id)
        )
        if city:
            query = query.join(SupplierSite, SupplierSite.supplier_id == Supplier.id)
        if product:
            query = query.join(SupplierProduct, SupplierProduct.supplier_id == Supplier.id)
        rows = session.execute(
            query.where(*filters)
            .order_by(RiskAlert.level, RiskAlert.updated_at.desc(), RiskAlert.id.desc())
            .limit(limit)
        ).all()

        return {
            "total": len(rows),
            "items": [
                {
                    "alert_id": alert.id,
                    "level": alert.level,
                    "score": alert.score,
                    "status": alert.status,
                    "supplier_id": supplier.id,
                    "supplier_name": supplier.legal_name,
                    "event_id": event.id,
                    "event_type": event.event_type,
                    "event_summary": event.summary,
                    "match_reasons": match.reasons,
                    "match_evidence": match.evidence,
                    "expires_at": (
                        alert.expires_at.isoformat()
                        if alert.expires_at is not None
                        else None
                    ),
                    "expiry_kind": alert.expiry_kind,
                    "validity_state": event.validity_state,
                    "valid_until": (
                        event.valid_until.isoformat()
                        if event.valid_until is not None
                        else None
                    ),
                    "review_due_at": (
                        event.review_due_at.isoformat()
                        if event.review_due_at is not None
                        else None
                    ),
                    "validity_policy_version": event.validity_policy_version,
                    "validity_reason": event.validity_reason,
                    "updated_at": alert.updated_at.isoformat(),
                }
                for alert, match, event, supplier in rows
            ],
        }


class GetAlertDetailTool:
    """单条风险提醒的证据链：评分明细、匹配理由、事件、来源与地点。只读。"""

    name = "get_alert_detail"
    description = (
        "查询单条风险提醒的完整证据链：P 等级与评分明细、供应商匹配理由、"
        "事件摘要与有效期、原始来源链接、事件地点与企业实体。只读。"
    )
    parameters: dict[str, object] = {
        "type": "object",
        "properties": {
            "alert_id": {"type": "integer", "minimum": 1},
        },
        "required": ["alert_id"],
    }

    async def execute(
        self, arguments: dict[str, object], session: Session
    ) -> dict[str, object]:
        alert_id = _bounded_int(arguments.get("alert_id"), 0, 2**63 - 1)
        if alert_id < 1:
            return {"status": "error", "message": "alert_id 必须是正整数"}

        row = session.execute(
            select(RiskAlert, SupplierEventMatch, RiskEvent, Supplier)
            .join(SupplierEventMatch, RiskAlert.match_id == SupplierEventMatch.id)
            .join(RiskEvent, SupplierEventMatch.event_id == RiskEvent.id)
            .join(Supplier, SupplierEventMatch.supplier_id == Supplier.id)
            .where(RiskAlert.id == alert_id)
        ).first()
        if row is None:
            return {"status": "not_found", "message": "风险提醒不存在", "alert_id": alert_id}

        alert, match, event, supplier = row
        signal = session.scalar(
            select(RawSignal)
            .join(RiskEventSignal, RiskEventSignal.signal_id == RawSignal.id)
            .where(RiskEventSignal.event_id == event.id)
            .order_by(RawSignal.published_at.desc().nullslast(), RawSignal.id.desc())
            .limit(1)
        )
        locations = list(
            session.scalars(
                select(EventLocation)
                .where(EventLocation.event_id == event.id)
                .order_by(EventLocation.city, EventLocation.name)
            )
        )
        entities = list(
            session.scalars(
                select(EventEntity)
                .where(EventEntity.event_id == event.id)
                .order_by(EventEntity.name)
            )
        )
        return {
            "status": "success",
            "alert": {
                "id": alert.id,
                "level": alert.level,
                "score": alert.score,
                "score_detail": alert.score_detail,
                "status": alert.status,
                "expiry_kind": alert.expiry_kind,
                "expires_at": _iso(alert.expires_at),
                "updated_at": _iso(alert.updated_at),
            },
            "supplier": {
                "id": supplier.id,
                "supplier_code": supplier.supplier_code,
                "legal_name": supplier.legal_name,
                "country_code": supplier.country_code,
                "registry_no": supplier.registry_no,
                "industry": supplier.industry,
            },
            "match": {
                "type": match.match_type,
                "score": match.score,
                "reasons": match.reasons,
                "evidence": match.evidence,
            },
            "event": {
                "id": event.id,
                "event_type": event.event_type,
                "event_subtype": event.event_subtype,
                "severity": event.severity,
                "summary": event.summary,
                "start_at": _iso(event.start_at),
                "end_at": _iso(event.end_at),
                "confidence": event.confidence,
                "validity_state": event.validity_state,
                "valid_until": _iso(event.valid_until),
                "review_due_at": _iso(event.review_due_at),
                "validity_policy_version": event.validity_policy_version,
                "validity_reason": event.validity_reason,
                "facts": event.facts,
            },
            "source": (
                {
                    "title": signal.title,
                    "url": signal.url,
                    "published_at": _iso(signal.published_at),
                    "collected_at": _iso(signal.collected_at),
                }
                if signal is not None
                else None
            ),
            "locations": [
                {
                    "name": item.name,
                    "country_code": item.country_code,
                    "region": item.region,
                    "city": item.city,
                    "district": item.district,
                    "latitude": item.latitude,
                    "longitude": item.longitude,
                    "radius_km": item.radius_km,
                }
                for item in locations
            ],
            "entities": [
                {
                    "name": item.name,
                    "registry_no": item.registry_no,
                }
                for item in entities
            ],
        }


class GetSupplier360Tool:
    """供应商全景：档案、站点、产品、当前告警、近期事件与最近天眼查证据。只读。"""

    name = "get_supplier_360"
    description = (
        "查询单个供应商的完整档案：生产地点、供应产品、当前 P1-P4 告警、近期风险事件"
        "和最近一次已采集的天眼查证据。可用 supplier_id 或名称定位。只读。"
    )
    parameters: dict[str, object] = {
        "type": "object",
        "properties": {
            "supplier_id": {"type": "integer", "minimum": 1},
            "name": {"type": "string", "description": "供应商法人全称或名称片段"},
            "limit": {"type": "integer", "minimum": 1, "maximum": 20},
        },
    }

    def __init__(self, *, now_utc: datetime | None = None) -> None:
        self.now_utc = now_utc

    async def execute(
        self, arguments: dict[str, object], session: Session
    ) -> dict[str, object]:
        supplier = self._resolve_supplier(arguments, session)
        if supplier is None:
            return {
                "status": "not_found",
                "message": "未找到匹配的启用供应商",
            }

        limit = _bounded_int(arguments.get("limit"), 10, 20)
        alerts = await QueryCurrentAlertsTool(now_utc=self.now_utc).execute(
            {"supplier_name": supplier.legal_name, "limit": limit}, session
        )
        event_rows = session.execute(
            select(RiskEvent, SupplierEventMatch)
            .join(SupplierEventMatch, SupplierEventMatch.event_id == RiskEvent.id)
            .where(SupplierEventMatch.supplier_id == supplier.id)
            .order_by(RiskEvent.start_at.desc().nullslast(), RiskEvent.id.desc())
            .limit(5)
        ).all()
        try:
            tyc_signals = latest_tyc_signals_for_supplier(session, supplier, limit=1)
        except RuntimeError:
            tyc_signals = []
        return {
            "status": "success",
            "supplier": {
                "id": supplier.id,
                "supplier_code": supplier.supplier_code,
                "legal_name": supplier.legal_name,
                "country_code": supplier.country_code,
                "registry_no": supplier.registry_no,
                "industry": supplier.industry,
                "registration_address": supplier.registration_address,
                "raw_materials": supplier.raw_materials,
            },
            "sites": [
                {
                    "site_name": site.site_name,
                    "country_code": site.country_code,
                    "region": site.region,
                    "city": site.city,
                    "district": site.district,
                    "address": site.address,
                    "latitude": float(site.latitude) if site.latitude is not None else None,
                    "longitude": float(site.longitude) if site.longitude is not None else None,
                }
                for site in _sites(session, supplier.id)
            ],
            "products": [
                {"name": product.name, "keywords": product.keywords}
                for product in _products(session, supplier.id)
            ],
            "current_alerts": alerts.get("items", []),
            "current_alert_count": alerts.get("total", 0),
            "recent_events": [
                {
                    "event_id": event.id,
                    "event_type": event.event_type,
                    "event_subtype": event.event_subtype,
                    "severity": event.severity,
                    "summary": event.summary,
                    "start_at": _iso(event.start_at),
                    "end_at": _iso(event.end_at),
                    "validity_state": event.validity_state,
                    "match_type": match.match_type,
                    "match_reasons": match.reasons,
                }
                for event, match in event_rows
            ],
            "latest_tyc_evidence": (
                format_tyc_signal_result(tyc_signals[0]) if tyc_signals else None
            ),
        }

    def _resolve_supplier(
        self, arguments: dict[str, object], session: Session
    ) -> Supplier | None:
        raw_id = arguments.get("supplier_id")
        if raw_id is not None:
            supplier_id = _bounded_int(raw_id, 0, 2**63 - 1)
            if supplier_id > 0:
                return session.get(Supplier, supplier_id)
        name = str(arguments.get("name") or "").strip()
        if not name:
            return None
        exact = session.scalar(
            select(Supplier).where(
                Supplier.enabled.is_(True),
                Supplier.legal_name == name,
            )
        )
        if exact is not None:
            return exact
        return session.scalar(
            select(Supplier)
            .where(Supplier.enabled.is_(True), Supplier.legal_name.ilike(f"%{name}%"))
            .order_by(Supplier.supplier_code)
            .limit(1)
        )


class VerifyCompanyTool:
    """企业风险核查（受预算控制器管控）。

    路由规则：
    - 清单内（enabled 供应商）：**实时完整多维度核查**（不再回读历史报告替代实时
      结果）。新证据以显式手动观察身份入库，只对该新信号做 AI 解析与确定性规则
      判定，达到条件即创建或更新正式风险提醒（已批准副作用）；
    - 清单外企业：实时调用天眼查 MCP，经共享单工具额度执行器
      （``execute_tyc_tool_with_quota``）在额度锁内重读余额、执行调用、记账并独立提交，
      与批量路径共享同一日/月额度，调用事实不随 Agent 会话事务回滚；不落库、不生成
      告警，也不凭空创建供应商。
    """

    name = "verify_company"
    description = (
        "对任意企业做风险核查（工商、司法、经营异常）。清单内供应商执行实时完整核查："
        "写入一条核查证据信号并按规则引擎创建或更新正式风险提醒（受每日/每月调用额度"
        "限制）；额度耗尽、来源停用或网络/鉴权失败时返回未完成状态，不得解读为无风险。"
        "清单外企业仅实时查询、不落库不生成告警。"
    )
    parameters: dict[str, object] = {
        "type": "object",
        "properties": {"company_name": {"type": "string", "minLength": 1}},
        "required": ["company_name"],
    }

    def __init__(self, gateway: TycGateway | None = None) -> None:
        self.gateway = gateway

    async def execute(
        self, arguments: dict[str, object], session: Session
    ) -> dict[str, object]:
        name = str(arguments.get("company_name") or "").strip()
        if not name:
            return {"status": "error", "message": "company_name 不能为空"}

        # 按法人全称定位清单内启用供应商：命中走实时完整核查，未命中走一次性查询。
        supplier = session.scalar(
            select(Supplier).where(
                Supplier.enabled.is_(True),
                Supplier.legal_name == name,
            )
        )
        if supplier is not None:
            # 清单内供应商：实时完整核查（不再以历史报告替代实时结果）。
            from app.agent.tyc_manual_verification import verify_supplier_realtime

            result = await verify_supplier_realtime(
                session, supplier=supplier, gateway=self.gateway
            )
            return result.to_payload()

        # 清单外企业：实时调用（受预算控制器管控）
        return await self._verify_external(name, session)

    async def _verify_external(
        self, name: str, session: Session
    ) -> dict[str, object]:
        usage = get_tyc_usage(session)
        if not usage.enabled:
            return {
                "status": "not_configured",
                "message": NOT_CONFIGURED_MESSAGE,
                "usage": usage.to_dict(),
            }

        gateway = self.gateway or build_tyc_gateway(session=session)

        async def remote_call() -> dict[str, object]:
            return await gateway.verify(name)

        execution = await execute_tyc_tool_with_quota(self.name, name, remote_call)
        return _quota_execution_response(execution)


class ReadOnlyVerifyCompanyTool(VerifyCompanyTool):
    """助手只读核查：清单内返回已采集证据，清单外实时查询；不写业务表。

    ``VerifyCompanyTool`` 保留给已批准的实时完整核查流程（会写证据与告警）；
    风险查询助手加载本类，确保「只读 + 建议」边界。清单内实时完整核查会写入
    正式告警，因此这里只返回最近一次已采集证据并提示需在供应商页确认。
    """

    description = (
        "只读企业风险核查。清单内供应商返回最近一次已采集的天眼查证据与"
        "「需在供应商页确认」提示，不写库、不生成告警；清单外企业实时查询"
        "（受每日/每月调用额度限制），不落库不生成告警。额度耗尽、来源停用或"
        "网络/鉴权失败时返回未完成状态，不得解读为无风险。"
    )

    async def execute(
        self, arguments: dict[str, object], session: Session
    ) -> dict[str, object]:
        name = str(arguments.get("company_name") or "").strip()
        if not name:
            return {"status": "error", "message": "company_name 不能为空"}

        supplier = session.scalar(
            select(Supplier).where(
                Supplier.enabled.is_(True),
                Supplier.legal_name == name,
            )
        )
        if supplier is not None:
            return self._supplier_evidence(session, supplier)

        return await self._verify_external(name, session)

    def _supplier_evidence(
        self, session: Session, supplier: Supplier
    ) -> dict[str, object]:
        """清单内供应商：只读最近一次天眼查证据，明确提示写操作需另行确认。"""
        try:
            signals = latest_tyc_signals_for_supplier(session, supplier, limit=1)
        except RuntimeError:
            signals = []
        usage = get_tyc_usage(session).to_dict()
        confirmation = (
            "实时完整核查会写入核查证据并创建或更新正式告警；"
            "请在供应商页确认后执行。"
        )
        if not signals:
            return {
                "status": "not_found",
                "source": "database",
                "scope": "monitored_supplier",
                "supplier_id": supplier.id,
                "supplier_code": supplier.supplier_code,
                "company_name": supplier.legal_name,
                "message": f"暂无已采集的天眼查证据。{confirmation}",
                "requires_confirmation": True,
                "usage": usage,
            }
        payload = format_tyc_signal_result(signals[0])
        payload.update(
            {
                "scope": "monitored_supplier",
                "supplier_id": supplier.id,
                "supplier_code": supplier.supplier_code,
                "company_name": payload.get("company_name") or supplier.legal_name,
                "message": f"以下为最近一次已采集证据。{confirmation}",
                "requires_confirmation": True,
                "usage": usage,
            }
        )
        return payload


_RESPONSE_STATUS_BY_OUTCOME: dict[TycQuotaOutcome, str] = {
    TycQuotaOutcome.SUCCESS_WITH_RECORDS: "success",
    TycQuotaOutcome.EMPTY: "empty",
    TycQuotaOutcome.ERROR: "error",
    TycQuotaOutcome.QUOTA_EXHAUSTED: "quota_exhausted",
    TycQuotaOutcome.BUSY: "busy",
    TycQuotaOutcome.NOT_CONFIGURED: "not_configured",
}


def _quota_execution_response(execution: TycQuotaExecutionResult) -> dict[str, object]:
    """执行器结果 → VerifyCompanyTool 对外响应（保留 status/message/usage 合同）。

    远程正常返回时原样透出网关 payload（``status``/``company_name`` 等键不变）
    并补充执行器提交后的 ``usage`` 快照；远程异常、未启用（锁内撤销）、额度耗尽
    与额度繁忙返回结构化 ``status + message``。
    """
    usage = execution.usage.to_dict() if execution.usage is not None else None
    if execution.payload is not None:
        response = dict(execution.payload)
        response["usage"] = usage
        return response
    return {
        "status": _RESPONSE_STATUS_BY_OUTCOME[execution.outcome],
        "message": execution.message,
        "usage": usage,
    }


class GetBudgetTool:
    name = "get_budget"
    description = "查询 Agent 与天眼查调用的额度余量（真实计数）。只读。"
    parameters: dict[str, object] = {"type": "object", "properties": {}}

    async def execute(
        self, arguments: dict[str, object], session: Session
    ) -> dict[str, object]:
        return get_tyc_usage(session).to_dict()


def _bounded_int(value: object, default: int, maximum: int) -> int:
    if isinstance(value, int):
        parsed = value
    elif isinstance(value, str) and value.strip().lstrip("-").isdigit():
        parsed = int(value)
    else:
        return default
    if parsed < 1:
        return default
    return min(parsed, maximum)


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _sites(session: Session, supplier_id: int) -> list[SupplierSite]:
    return list(
        session.scalars(
            select(SupplierSite)
            .where(SupplierSite.supplier_id == supplier_id)
            .order_by(SupplierSite.site_name)
        )
    )


def _products(session: Session, supplier_id: int) -> list[SupplierProduct]:
    return list(
        session.scalars(
            select(SupplierProduct)
            .where(SupplierProduct.supplier_id == supplier_id)
            .order_by(SupplierProduct.name)
        )
    )


def build_tools(*, now_utc: datetime | None = None) -> list[Tool]:
    """风险查询 Agent 的工具白名单。

    助手默认加载 ``ReadOnlyVerifyCompanyTool``：清单内只读已采集证据并提示
    需在供应商页确认，清单外实时查询不落库；``VerifyCompanyTool`` 保留给
    已批准的实时完整核查流程，不进入助手白名单。
    """
    return [
        QuerySuppliersTool(),
        QueryCurrentAlertsTool(now_utc=now_utc),
        GetAlertDetailTool(),
        GetSupplier360Tool(now_utc=now_utc),
        QueryAlertTrendTool(now_utc=now_utc),
        GetMonitoringStatusTool(),
        QueryIntelligenceTool(),
        ListResearchReportsTool(),
        GetResearchReportTool(),
        AnalyzeRegionImpactTool(now_utc=now_utc),
        ReadOnlyVerifyCompanyTool(),
        GetBudgetTool(),
    ]


def build_tool_specs(tools: list[Tool]) -> list[dict[str, object]]:
    return [
        {
            "type": "function",
            "function": {
                "name": tool.name,
                "description": tool.description,
                "parameters": tool.parameters,
            },
        }
        for tool in tools
    ]
