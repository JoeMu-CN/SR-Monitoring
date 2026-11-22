"""事件事实时间与「历史事件」判定。

口径：
- 事实时间取事件 ``end_at`` 与 ``start_at`` 中较晚的非空值：持续事件按结束
  时间计算；两者异常倒序（end 早于 start）时取较晚者，避免把持续中的事件
  误判为历史。
- 事实时间为空（事件没有任何时间事实）时无法判断，保守放行。
- 事实时间在未来（来源时间填写异常）时同样放行，不因未来时间丢弃事件。
- 只有早于 ``now - 阈值`` 才判定为历史事件；阈值按事件类型分档，未知类型
  回退 ``DEFAULT_MAX_AGE_DAYS``。

历史事件仍会入库并保留信号证据（可审计），只是不再创建供应商匹配与当前
提醒，避免旧闻在重新采集时变成新告警。
"""

from datetime import UTC, datetime, timedelta

from app.risks.models import RiskEvent

# 按事件类型分档的最大事实时间天数；集中在此便于按业务反馈调整。
EVENT_MAX_AGE_DAYS_BY_TYPE: dict[str, int] = {
    "weather": 7,
    "earthquake": 30,
    "judicial": 365,
    "sanction": 365,
    "compliance": 365,
    "corporate": 180,
    "policy": 180,
}

# 未声明类型（含空值）的兜底阈值。
DEFAULT_MAX_AGE_DAYS = 365


def event_max_age_days(event_type: str) -> int:
    """按事件类型返回最大事实时间天数；未知类型回退默认阈值。"""
    key = (event_type or "").strip().lower()
    return EVENT_MAX_AGE_DAYS_BY_TYPE.get(key, DEFAULT_MAX_AGE_DAYS)


def event_fact_time(event: RiskEvent) -> datetime | None:
    """事件事实时间：``end_at`` 与 ``start_at`` 中较晚的非空值。"""
    values = [value for value in (event.end_at, event.start_at) if value is not None]
    return max(values) if values else None


def _as_utc(value: datetime) -> datetime:
    """缺失时区的历史数据按 UTC 处理，避免与注入时钟比较时抛 TypeError。"""
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def is_event_stale(event: RiskEvent, *, now_utc: datetime) -> bool:
    """判断事件是否已超出该类型的事实时间阈值（历史事件）。"""
    fact_time = event_fact_time(event)
    if fact_time is None:
        return False
    fact = _as_utc(fact_time)
    now = _as_utc(now_utc)
    if fact > now:
        return False
    return fact < now - timedelta(days=event_max_age_days(event.event_type))
