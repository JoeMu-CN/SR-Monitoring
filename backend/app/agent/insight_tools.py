"""风险查询助手的 B2 只读工具。

本模块只读取业务库与既有只读聚合服务，不写业务表、不触发外部采集：
- ``query_alert_trend``：当前提醒按天/等级/事件类型/地区聚合；
- ``get_monitoring_status``：来源健康、待处理队列与调度器最近执行；
- ``query_intelligence``：已生成的政策/行业情报报告；
- ``list_research_reports`` / ``get_research_report``：研究报告草稿与引用；
- ``analyze_region_impact``：按行政区文本近似匹配事件地点与供应商站点。

区域影响明确是文本近似，不承诺半径精度；事件地点坐标覆盖率低时在 gaps 中说明。
"""

from __future__ import annotations

from collections import Counter
from datetime import UTC, datetime
from typing import Protocol

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.research.models import ResearchReport
from app.risks.dashboard import build_dashboard_analytics
from app.risks.grouping_queries import current_alert_rows
from app.risks.intelligence_models import IntelligenceReport
from app.risks.models import (
    EventLocation,
    RiskAlert,
    RiskEvent,
    SupplierEventMatch,
)
from app.risks.query_validity import current_alert_condition
from app.scheduler.health import build_monitoring_health
from app.suppliers.models import Supplier, SupplierSite

MAX_TREND_DAYS = 90
MAX_RESULTS = 20


class Tool(Protocol):
    name: str
    description: str
    parameters: dict[str, object]

    async def execute(
        self, arguments: dict[str, object], session: Session
    ) -> dict[str, object]: ...


class QueryAlertTrendTool:
    """当前有效提醒的窗口趋势与分布。只读。"""

    name = "query_alert_trend"
    description = (
        "查询最近 1-90 天当前有效风险提醒的趋势与分布：按天数量、P 等级、"
        "事件类型和事件地点地区。用于回答「最近风险变多还是变少」。只读。"
    )
    parameters: dict[str, object] = {
        "type": "object",
        "properties": {
            "days": {"type": "integer", "minimum": 1, "maximum": MAX_TREND_DAYS},
        },
    }

    def __init__(self, *, now_utc: datetime | None = None) -> None:
        self.now_utc = now_utc

    async def execute(
        self, arguments: dict[str, object], session: Session
    ) -> dict[str, object]:
        now = self.now_utc or datetime.now(UTC)
        days = _bounded_int(arguments.get("days"), 30, MAX_TREND_DAYS)
        analytics = build_dashboard_analytics(session, days=days, now_utc=now)
        rows = current_alert_rows(session, now_utc=now)
        by_level = Counter(alert.level for alert, _, _, _ in rows)
        by_event_type = Counter(event.event_type for _, _, event, _ in rows)
        event_ids = {event.id for _, _, event, _ in rows}
        locations = (
            list(
                session.scalars(
                    select(EventLocation).where(EventLocation.event_id.in_(event_ids))
                )
            )
            if event_ids
            else []
        )
        by_region = Counter(
            location.region or location.city or location.name for location in locations
        )
        return {
            "status": "success",
            "as_of": now.isoformat(),
            "window_days": days,
            "current_total": len(rows),
            "daily_trend": [
                {"date": point.date.isoformat(), "count": point.count}
                for point in analytics.trend
            ],
            "by_level": dict(sorted(by_level.items())),
            "by_event_type": dict(by_event_type.most_common(10)),
            "by_event_region": dict(by_region.most_common(10)),
        }


class GetMonitoringStatusTool:
    """监控运行状态：来源健康、待处理队列与调度器最近执行。只读。"""

    name = "get_monitoring_status"
    description = (
        "查询监控系统当前运行状态：整体健康、各信息源最近成功/失败、待处理信号"
        "队列和调度器最近执行。用于回答「今天为什么没有新提醒」「哪些源失败了」。只读。"
    )
    parameters: dict[str, object] = {"type": "object", "properties": {}}

    async def execute(
        self, arguments: dict[str, object], session: Session
    ) -> dict[str, object]:
        del arguments
        health = build_monitoring_health(session)
        payload = health.model_dump(mode="json")
        scheduler = payload.get("scheduler")
        if isinstance(scheduler, dict):
            runs = scheduler.get("recent_runs")
            if isinstance(runs, list):
                scheduler["recent_runs"] = runs[:3]
        sources = payload.get("sources")
        if isinstance(sources, list):
            payload["sources"] = sources[:30]
        return {"status": "success", **payload}


class QueryIntelligenceTool:
    """已生成的政策/行业情报报告。只读。"""

    name = "query_intelligence"
    description = (
        "查询已生成的政策/行业情报报告，可按分类和关键词筛选。情报报告是宏观"
        "参考材料，不是正式 P1-P4 风险提醒。只读。"
    )
    parameters: dict[str, object] = {
        "type": "object",
        "properties": {
            "category": {"type": "string", "enum": ["policy", "industry"]},
            "keyword": {"type": "string"},
            "limit": {"type": "integer", "minimum": 1, "maximum": MAX_RESULTS},
        },
    }

    async def execute(
        self, arguments: dict[str, object], session: Session
    ) -> dict[str, object]:
        limit = _bounded_int(arguments.get("limit"), 10, MAX_RESULTS)
        query = (
            select(IntelligenceReport, RiskEvent)
            .join(RiskEvent, IntelligenceReport.event_id == RiskEvent.id)
            .where(IntelligenceReport.status == "ready")
        )
        category = str(arguments.get("category") or "").strip()
        if category in {"policy", "industry"}:
            query = query.where(IntelligenceReport.category == category)
        keyword = str(arguments.get("keyword") or "").strip()
        if keyword:
            pattern = f"%{keyword}%"
            query = query.where(
                or_(
                    IntelligenceReport.report_zh.ilike(pattern),
                    RiskEvent.summary.ilike(pattern),
                )
            )
        rows = session.execute(
            query.order_by(
                IntelligenceReport.generated_at.desc().nullslast(),
                IntelligenceReport.id.desc(),
            ).limit(limit)
        ).all()
        return {
            "status": "success",
            "total": len(rows),
            "items": [
                {
                    "report_id": report.id,
                    "category": report.category,
                    "event_id": event.id,
                    "event_type": event.event_type,
                    "event_summary": event.summary,
                    "report_zh": _truncate(report.report_zh, 1200),
                    "suggestions": (report.suggestions or [])[:5],
                    "generated_at": _iso(report.generated_at),
                }
                for report, event in rows
            ],
        }


class ListResearchReportsTool:
    """研究报告草稿列表。只读。"""

    name = "list_research_reports"
    description = (
        "查询已有研究报告草稿，可按标题关键词筛选。研究报告仅供内部参考，不是"
        "正式风险提醒；需要引用细节时再调用 get_research_report。只读。"
    )
    parameters: dict[str, object] = {
        "type": "object",
        "properties": {
            "keyword": {"type": "string"},
            "limit": {"type": "integer", "minimum": 1, "maximum": MAX_RESULTS},
        },
    }

    async def execute(
        self, arguments: dict[str, object], session: Session
    ) -> dict[str, object]:
        limit = _bounded_int(arguments.get("limit"), 10, MAX_RESULTS)
        query = select(ResearchReport)
        keyword = str(arguments.get("keyword") or "").strip()
        if keyword:
            query = query.where(ResearchReport.title.ilike(f"%{keyword}%"))
        reports = list(
            session.scalars(
                query.order_by(ResearchReport.created_at.desc()).limit(limit)
            )
        )
        return {
            "status": "success",
            "total": len(reports),
            "items": [
                {
                    "report_id": report.id,
                    "title": report.title,
                    "status": report.status,
                    "review_status": report.review_status,
                    "created_at": _iso(report.created_at),
                    "fact_count": _payload_count(report.draft_payload, "facts"),
                    "citation_count": _payload_count(report.draft_payload, "citations"),
                }
                for report in reports
            ],
        }


class GetResearchReportTool:
    """单份研究报告的事实、推断、预测与引用。只读。"""

    name = "get_research_report"
    description = (
        "读取单份研究报告草稿的事实、推断、预测和引用片段。研究报告不是正式"
        "风险提醒，引用只能用于说明研究材料。只读。"
    )
    parameters: dict[str, object] = {
        "type": "object",
        "properties": {"report_id": {"type": "integer", "minimum": 1}},
        "required": ["report_id"],
    }

    async def execute(
        self, arguments: dict[str, object], session: Session
    ) -> dict[str, object]:
        report_id = _bounded_int(arguments.get("report_id"), 0, 2**63 - 1)
        if report_id < 1:
            return {"status": "error", "message": "report_id 必须是正整数"}
        report = session.get(ResearchReport, report_id)
        if report is None:
            return {"status": "not_found", "message": "研究报告不存在", "report_id": report_id}
        payload = report.draft_payload if isinstance(report.draft_payload, dict) else {}
        return {
            "status": "success",
            "report": {
                "report_id": report.id,
                "title": report.title,
                "status": report.status,
                "review_status": report.review_status,
                "created_at": _iso(report.created_at),
                "model_version": report.model_version,
            },
            "facts": _payload_list(payload, "facts", 8),
            "inferences": _payload_list(payload, "inferences", 8),
            "forecasts": _payload_list(payload, "forecasts", 5),
            "citations": _payload_list(payload, "citations", 8),
            "disclaimer": payload.get("disclaimer"),
        }


class AnalyzeRegionImpactTool:
    """按行政区文本近似匹配事件地点与供应商站点。只读。"""

    name = "analyze_region_impact"
    description = (
        "按地区名称（省/市/区县/地点）近似匹配事件地点与供应商生产站点，返回"
        "可能受影响的供应商、站点和当前告警。只做行政区文本匹配，不承诺半径精度；"
        "结果中的 coverage/gaps 必须如实呈现。只读。"
    )
    parameters: dict[str, object] = {
        "type": "object",
        "properties": {
            "region": {"type": "string", "minLength": 1},
            "event_type": {"type": "string"},
            "limit": {"type": "integer", "minimum": 1, "maximum": 10},
        },
        "required": ["region"],
    }

    def __init__(self, *, now_utc: datetime | None = None) -> None:
        self.now_utc = now_utc

    async def execute(
        self, arguments: dict[str, object], session: Session
    ) -> dict[str, object]:
        region = str(arguments.get("region") or "").strip()
        if not region:
            return {"status": "error", "message": "region 不能为空"}
        now = self.now_utc or datetime.now(UTC)
        limit = _bounded_int(arguments.get("limit"), 10, 10)
        pattern = f"%{region}%"
        location_filters = [
            or_(
                EventLocation.region.ilike(pattern),
                EventLocation.city.ilike(pattern),
                EventLocation.district.ilike(pattern),
                EventLocation.name.ilike(pattern),
            )
        ]
        event_type = str(arguments.get("event_type") or "").strip()
        if event_type:
            location_filters.append(RiskEvent.event_type == event_type)
        location_rows = session.execute(
            select(EventLocation, RiskEvent)
            .join(RiskEvent, EventLocation.event_id == RiskEvent.id)
            .where(*location_filters)
            .order_by(EventLocation.id)
            .limit(100)
        ).all()
        event_ids = {event.id for _, event in location_rows}
        alert_rows = (
            session.execute(
                select(RiskAlert, SupplierEventMatch, RiskEvent, Supplier)
                .join(SupplierEventMatch, RiskAlert.match_id == SupplierEventMatch.id)
                .join(RiskEvent, SupplierEventMatch.event_id == RiskEvent.id)
                .join(Supplier, SupplierEventMatch.supplier_id == Supplier.id)
                .where(
                    current_alert_condition(now),
                    SupplierEventMatch.event_id.in_(event_ids),
                )
            ).all()
            if event_ids
            else []
        )
        site_rows = session.execute(
            select(SupplierSite, Supplier)
            .join(Supplier, SupplierSite.supplier_id == Supplier.id)
            .where(
                Supplier.enabled.is_(True),
                or_(
                    SupplierSite.region.ilike(pattern),
                    SupplierSite.city.ilike(pattern),
                    SupplierSite.district.ilike(pattern),
                    SupplierSite.address.ilike(pattern),
                    SupplierSite.site_name.ilike(pattern),
                ),
            )
            .order_by(Supplier.supplier_code, SupplierSite.site_name)
            .limit(100)
        ).all()
        by_supplier: dict[int, dict[str, object]] = {}
        for site, supplier in site_rows:
            entry = by_supplier.setdefault(
                supplier.id,
                {
                    "supplier_id": supplier.id,
                    "supplier_code": supplier.supplier_code,
                    "legal_name": supplier.legal_name,
                    "sites": [],
                    "current_alerts": [],
                },
            )
            sites = entry["sites"]
            if isinstance(sites, list):
                sites.append(_site_payload(site))
        for alert, match, event, supplier in alert_rows:
            entry = by_supplier.setdefault(
                supplier.id,
                {
                    "supplier_id": supplier.id,
                    "supplier_code": supplier.supplier_code,
                    "legal_name": supplier.legal_name,
                    "sites": [],
                    "current_alerts": [],
                },
            )
            alerts = entry["current_alerts"]
            if isinstance(alerts, list):
                alerts.append(
                    {
                        "alert_id": alert.id,
                        "level": alert.level,
                        "score": alert.score,
                        "event_id": event.id,
                        "event_type": event.event_type,
                        "event_summary": event.summary,
                        "match_type": match.match_type,
                    }
                )
        suppliers = list(by_supplier.values())[:limit]
        total_locations = session.scalar(
            select(func.count()).select_from(EventLocation)
        ) or 0
        with_coords = session.scalar(
            select(func.count())
            .select_from(EventLocation)
            .where(EventLocation.latitude.is_not(None))
        ) or 0
        gaps: list[str] = []
        if not location_rows and not site_rows:
            gaps.append(f"未找到与「{region}」匹配的事件地点或供应商站点")
        if with_coords < total_locations:
            gaps.append(
                "事件地点坐标覆盖不完整，本次结果按行政区文本近似匹配，未做半径计算"
            )
        if any(
            not (site.district or site.city)
            for site, _ in site_rows
        ):
            gaps.append("部分供应商站点缺少城市/区县字段，可能漏配")
        return {
            "status": "success",
            "method": "region_text_match",
            "region": region,
            "matched_event_locations": [
                {
                    "event_id": event.id,
                    "event_type": event.event_type,
                    "event_summary": event.summary,
                    "name": location.name,
                    "region": location.region,
                    "city": location.city,
                    "district": location.district,
                    "latitude": location.latitude,
                    "longitude": location.longitude,
                }
                for location, event in location_rows[:20]
            ],
            "affected_suppliers": suppliers,
            "coverage": {
                "matched_event_locations": len(location_rows),
                "matched_sites": len(site_rows),
                "event_locations_total": total_locations,
                "event_locations_with_coords": with_coords,
            },
            "gaps": gaps,
        }


def _bounded_int(value: object, default: int, maximum: int) -> int:
    if isinstance(value, bool):
        return default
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


def _truncate(value: object, limit: int) -> str | None:
    if not isinstance(value, str):
        return None
    return value[:limit]


def _payload_count(payload: object, key: str) -> int:
    if not isinstance(payload, dict):
        return 0
    value = payload.get(key)
    return len(value) if isinstance(value, list) else 0


def _payload_list(payload: dict[str, object], key: str, limit: int) -> list[object]:
    value = payload.get(key)
    return value[:limit] if isinstance(value, list) else []


def _site_payload(site: SupplierSite) -> dict[str, object]:
    return {
        "site_name": site.site_name,
        "region": site.region,
        "city": site.city,
        "district": site.district,
        "address": site.address,
        "latitude": float(site.latitude) if site.latitude is not None else None,
        "longitude": float(site.longitude) if site.longitude is not None else None,
    }
