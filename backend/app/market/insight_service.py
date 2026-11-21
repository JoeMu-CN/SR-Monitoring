"""行情监控 LLM 解读的生成与读取服务。

输入快照全部由后端算好
----------------------
每个启用指标一条快照，数值只用 :func:`app.market.evaluation.compute_stats` 的
结果；**不读取 evaluate_series 的 status**，也不把 thresholds / tripped / normal
放进快照——行情模块口径是「只做记录」，判定语义不得从后门回到解读里。

幂等与成本控制
--------------
``input_fingerprint`` 由「code + 最新观察时间/数值 + 观察点数 + 累计变动 +
单日最大变动」算出（数值先 round 6，序列化稳定）。GET 只读、永不触发模型；
POST 在以下任一情况下直接返回缓存：模块关闭、无 stale 指标、距上次生成不足
``MARKET_INSIGHT_MIN_INTERVAL_MINUTES``、当日调用次数达上限、进程内生成锁被占用。
失败行同样计入冷却，避免模型故障时反复重试形成失败风暴。

服务端幻觉护栏
--------------
生成后逐条提取报告里的百分数（``[-+]?\\d+(?:\\.\\d+)?\\s*%``），与输入快照
出现过的百分数（累计变动 / 单日最大变动 / 最新单日变动）比对，容差 0.05；
出现任一无法匹配的百分数即判该条 failed，不落 ready 文本。单条失败不影响同批
其他指标。

并发假设
--------
``_GENERATE_LOCK`` 是非阻塞的单进程锁，与 ``risks/intelligence_batch.py`` 的
``_batch_lock`` 同一取舍：多 worker 部署时各进程独立计数与加锁，靠指纹与冷却
兜底，而不是引入分布式锁。
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import re
import threading
from collections import deque
from datetime import UTC, date, datetime, timedelta
from typing import Final, cast

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.market_insight_providers import (
    MarketInsightProvider,
    build_market_insight_provider,
    market_insight_provider_meta,
)
from app.ai.providers import AIProviderError
from app.config import (
    MARKET_INSIGHT_ENABLED,
    MARKET_INSIGHT_MAX_CALLS_PER_DAY,
    MARKET_INSIGHT_MIN_INTERVAL_MINUTES,
    get_ai_settings,
)
from app.market.config_store import load_market_config
from app.market.evaluation import Observation, compute_stats, load_series
from app.market.insight_models import MarketInsight
from app.market.insight_schemas import (
    MARKET_INSIGHT_PROMPT_VERSION,
    InsightContext,
    InsightItemStatus,
    InsightLatest,
    InsightWindow,
    MarketInsightCategory,
    MarketInsightInput,
    MarketInsightInputItem,
    MarketInsightItemRead,
    MarketInsightListResponse,
    MarketInsightOutput,
    MarketInsightOutputItem,
)
from app.market.registry import IndicatorSpec
from app.signals.models import DataSource

logger = logging.getLogger(__name__)

#: 信源代码 → 指标类别；未登记信源归入「其他」。
_CATEGORY_BY_SOURCE: Final[dict[str, MarketInsightCategory]] = {
    "commodity-futures": "大宗商品",
    "fx-rates": "汇率",
    "semiconductor-index": "半导体",
}
_DEFAULT_CATEGORY: Final[MarketInsightCategory] = "其他"

#: 幻觉护栏：报告中提取百分数并与输入快照比对，容差按展示精度设定。
_PERCENT_RE: Final = re.compile(r"[-+]?\d+(?:\.\d+)?\s*%")
_PERCENT_TOLERANCE: Final = 0.05
_HALLUCINATION_ERROR: Final = "报告包含输入数据中不存在的百分数"

#: 单进程生成锁（非阻塞）；注释见模块 docstring 的「并发假设」。
_GENERATE_LOCK: Final = threading.Lock()

#: 当日（UTC）成功调用日期；跨天自动清理，不需要持久化。
_CALL_LOG: Final[deque[date]] = deque()
_CALL_LOG_LOCK: Final = threading.Lock()


# ---- 输入快照 --------------------------------------------------------


def _category(source_code: str) -> MarketInsightCategory:
    return _CATEGORY_BY_SOURCE.get(source_code, _DEFAULT_CATEGORY)


def _source_ids(session: Session, codes: set[str]) -> dict[str, int]:
    """信源代码 → id；库中缺失的代码不在结果里（视作无信源、无读数）。"""
    if not codes:
        return {}
    rows = session.execute(
        select(DataSource.id, DataSource.code).where(
            DataSource.code.in_(sorted(codes))
        )
    )
    return {code: source_id for source_id, code in rows}


def build_snapshot(
    session: Session, *, now: datetime | None = None
) -> list[MarketInsightInputItem]:
    """为每个启用指标构建一条快照（按注册表顺序）。"""
    specs = load_market_config(session).enabled_specs()
    sources = _source_ids(session, {spec.source_code for spec in specs})
    items: list[MarketInsightInputItem] = []
    for spec in specs:
        source_id = sources.get(spec.source_code)
        series: tuple[Observation, ...] = (
            load_series(session, spec, source_id=source_id, now=now)
            if source_id is not None
            else ()
        )
        items.append(_snapshot_item(spec, series))
    return items


def _window_points(
    series: tuple[Observation, ...], cum_window: int
) -> tuple[Observation, ...]:
    """累计窗口（含基准点）内的观察点；窗口不可算时退回整条序列。"""
    if cum_window >= 1:
        return series[-cum_window:]
    return series


def _snapshot_item(
    spec: IndicatorSpec, series: tuple[Observation, ...]
) -> MarketInsightInputItem:
    """单指标快照：统计来自 compute_stats，极值取累计窗口内的首/末次出现。"""
    stats = compute_stats(spec, series)
    window_points = _window_points(series, stats.cum_window)
    category = _category(spec.source_code)
    base = (
        window_points[0]
        if stats.cum_window >= 1 and window_points
        else None
    )
    low = min(window_points, key=lambda point: point.value) if window_points else None
    high = max(window_points, key=lambda point: point.value) if window_points else None
    latest = series[-1] if series else None
    return MarketInsightInputItem(
        code=spec.code,
        label=spec.label,
        category=category,
        unit=spec.unit,
        direction=spec.direction,
        latest=InsightLatest(
            value=_round_value(latest.value, category) if latest is not None else None,
            observed_at=latest.collected_at if latest is not None else None,
            change_pct=_round_pct(latest.change_pct) if latest is not None else None,
        ),
        window=InsightWindow(
            observations=stats.observations,
            start_at=base.collected_at if base is not None else None,
            end_at=latest.collected_at if latest is not None else None,
            start_value=_round_value(stats.base_value, category),
            cum_pct=_round_pct(stats.cum_pct),
            cum_window=stats.cum_window,
            max_day_pct=_round_pct(stats.max_day_pct),
            min_value=_round_value(low.value, category) if low is not None else None,
            max_value=_round_value(high.value, category) if high is not None else None,
            min_at=low.collected_at if low is not None else None,
            max_at=high.collected_at if high is not None else None,
        ),
        context=InsightContext(
            industries=list(spec.affected_industries),
            currencies=list(spec.affected_currencies),
        ),
    )


def _number_text(value: float | None) -> str:
    """稳定数值序列化：round 6 后定长格式化，保证同一快照指纹一致。"""
    return "null" if value is None else f"{round(value, 6):.6f}"


def _round_pct(value: float | None) -> float | None:
    """百分数统一保留两位小数。

    模型会把输入里的浮点原样抄进报告（``-0.2151886688017246%``），而展示层只到
    两位；在快照这一层就收敛，比在提示词里要求「保留两位」更确定。
    """
    return None if value is None else round(value, 2)


def _round_value(value: float | None, category: MarketInsightCategory) -> float | None:
    """读数按量级保留小数位：汇率到三位，其余到两位。

    汇率读数是 0.6~150 的小数量级，浮点会带出 ``23.646186982108446`` 这种尾巴；
    期货价格与指数到两位足够。与前端卡片展示精度保持一致，避免「界面三位、
    解读十二位」。
    """
    if value is None:
        return None
    return round(value, 3 if category == "汇率" else 2)


def input_fingerprint(item: MarketInsightInputItem) -> str:
    """快照指纹：只含能反映读数变化的字段，序列化顺序固定。

    提示词版本也参与指纹：口径变化后历史解读必须重新生成，而不是因为读数没变
    就永远停留在旧口径上。
    """
    observed = (
        item.latest.observed_at.astimezone(UTC).isoformat()
        if item.latest.observed_at is not None
        else "null"
    )
    payload = "|".join(
        (
            MARKET_INSIGHT_PROMPT_VERSION,
            item.code,
            observed,
            _number_text(item.latest.value),
            str(item.window.observations),
            _number_text(item.window.cum_pct),
            _number_text(item.window.max_day_pct),
        )
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


# ---- 读模型 ----------------------------------------------------------


def _rows_by_code(
    session: Session, codes: set[str]
) -> dict[str, MarketInsight]:
    if not codes:
        return {}
    rows = session.scalars(
        select(MarketInsight).where(MarketInsight.indicator_code.in_(sorted(codes)))
    )
    return {row.indicator_code: row for row in rows}


def _is_fresh(item: MarketInsightInputItem, row: MarketInsight | None) -> bool:
    if row is None:
        return False
    return row.input_fingerprint == input_fingerprint(item)


def _item_read(
    item: MarketInsightInputItem, row: MarketInsight | None
) -> MarketInsightItemRead:
    if row is None:
        # pending 只存在于响应：尚无解读行，不是失败。
        return MarketInsightItemRead(
            code=item.code, label=item.label, status="pending"
        )
    return MarketInsightItemRead(
        code=item.code,
        label=item.label,
        status=cast(InsightItemStatus, row.status),
        report_zh=row.report_zh,
        suggestions=list(row.suggestions),
        generated_at=row.generated_at,
        error=row.error,
    )


def _assemble(
    snapshot: list[MarketInsightInputItem],
    rows: dict[str, MarketInsight],
    *,
    enabled: bool,
    provider: str,
    model: str,
) -> MarketInsightListResponse:
    stale_codes: list[str] = []
    items: list[MarketInsightItemRead] = []
    for item in snapshot:
        row = rows.get(item.code)
        if not _is_fresh(item, row):
            stale_codes.append(item.code)
        items.append(_item_read(item, row))
    generated_at = max(
        (row.generated_at for row in rows.values()), default=None
    )
    return MarketInsightListResponse(
        enabled=enabled,
        provider=provider,
        model=model,
        prompt_version=MARKET_INSIGHT_PROMPT_VERSION,
        generated_at=generated_at,
        stale_codes=stale_codes,
        items=items,
    )


def insight_state(session: Session) -> MarketInsightListResponse:
    """只读状态：绝不调用模型，也不写库。"""
    snapshot = build_snapshot(session)
    rows = _rows_by_code(session, {item.code for item in snapshot})
    provider, model = market_insight_provider_meta(get_ai_settings())
    return _assemble(
        snapshot,
        rows,
        enabled=MARKET_INSIGHT_ENABLED,
        provider=provider,
        model=model,
    )


# ---- 生成 ------------------------------------------------------------


def _ensure_utc(value: datetime) -> datetime:
    """DB/测试可能给出 naive 时间；统一按 UTC 解释，避免冷却判断抛错。"""
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _cooldown_active(rows: dict[str, MarketInsight], now: datetime) -> bool:
    """距最近一次生成（含失败）不足最小间隔时视为冷却中。"""
    latest = max((_ensure_utc(row.generated_at) for row in rows.values()), default=None)
    if latest is None:
        return False
    return _ensure_utc(now) - latest < timedelta(
        minutes=MARKET_INSIGHT_MIN_INTERVAL_MINUTES
    )


def _calls_today(now: datetime) -> int:
    today = _ensure_utc(now).date()
    with _CALL_LOG_LOCK:
        while _CALL_LOG and _CALL_LOG[0] < today:
            _CALL_LOG.popleft()
        return sum(1 for day in _CALL_LOG if day == today)


def _record_call(now: datetime) -> None:
    """模型调用成功后才计数；失败重试不受当日额度惩罚。"""
    with _CALL_LOG_LOCK:
        _CALL_LOG.append(_ensure_utc(now).date())


def _ensure_row(
    session: Session,
    row: MarketInsight | None,
    item: MarketInsightInputItem,
    *,
    provider: str,
    model: str,
    now: datetime,
) -> MarketInsight:
    if row is not None:
        return row
    created = MarketInsight(
        indicator_code=item.code,
        report_zh=None,
        suggestions=[],
        provider=provider,
        model=model,
        prompt_version=MARKET_INSIGHT_PROMPT_VERSION,
        status="failed",
        error=None,
        # 失败/未完成的行不认领当前指纹，冷却后仍会被判为 stale。
        input_fingerprint="",
        generated_at=now,
    )
    session.add(created)
    session.flush()
    return created


def _write_ready(
    session: Session,
    row: MarketInsight | None,
    item: MarketInsightInputItem,
    output: MarketInsightOutputItem,
    *,
    provider: str,
    model: str,
    now: datetime,
) -> None:
    target = _ensure_row(
        session, row, item, provider=provider, model=model, now=now
    )
    target.status = "ready"
    target.report_zh = output.report_zh
    target.suggestions = list(output.suggestions)
    target.error = None
    target.prompt_version = MARKET_INSIGHT_PROMPT_VERSION
    target.input_fingerprint = input_fingerprint(item)
    target.generated_at = now


def _write_failed(
    session: Session,
    row: MarketInsight | None,
    item: MarketInsightInputItem,
    *,
    provider: str,
    model: str,
    error: str,
    now: datetime,
) -> None:
    target = _ensure_row(
        session, row, item, provider=provider, model=model, now=now
    )
    target.status = "failed"
    # 失败即清空旧文本：页面上不应继续展示与当前读数无关的旧解读。
    target.report_zh = None
    target.suggestions = []
    target.error = error[:2000]
    target.prompt_version = MARKET_INSIGHT_PROMPT_VERSION
    target.generated_at = now


# ---- 幻觉护栏 --------------------------------------------------------


def _percent_values(text: str) -> list[float]:
    values: list[float] = []
    for match in _PERCENT_RE.finditer(text):
        raw = match.group().replace("%", "").strip()
        try:
            values.append(float(raw))
        except ValueError:
            continue
    return values


def _allowed_percent_values(item: MarketInsightInputItem) -> list[float]:
    candidates = (
        item.latest.change_pct,
        item.window.cum_pct,
        item.window.max_day_pct,
    )
    return [value for value in candidates if value is not None]


def has_unlisted_percent(report: str, item: MarketInsightInputItem) -> bool:
    """报告里是否出现输入快照中不存在的百分数（容差 0.05）。"""
    allowed = _allowed_percent_values(item)
    for value in _percent_values(report):
        if not any(abs(value - expected) <= _PERCENT_TOLERANCE for expected in allowed):
            return True
    return False


def _apply_result(
    session: Session,
    stale: list[MarketInsightInputItem],
    rows: dict[str, MarketInsight],
    result: MarketInsightOutput,
    *,
    provider: MarketInsightProvider,
    now: datetime,
) -> None:
    """把模型结果写回 stale 行；多余 code 丢弃，缺失 code 保留原行不动。"""
    by_code = {item.code: item for item in result.items}
    for item in stale:
        output = by_code.get(item.code)
        if output is None:
            # 模型漏掉的指标保持 stale（不写行、不更新指纹），冷却后可重试。
            continue
        if has_unlisted_percent(output.report_zh, item):
            _write_failed(
                session,
                rows.get(item.code),
                item,
                provider=provider.provider_name,
                model=provider.model,
                error=_HALLUCINATION_ERROR,
                now=now,
            )
            logger.warning(
                "行情解读百分数护栏拦截: code=%s report=%s", item.code, output.report_zh
            )
            continue
        _write_ready(
            session,
            rows.get(item.code),
            item,
            output,
            provider=provider.provider_name,
            model=provider.model,
            now=now,
        )


def generate_insights(
    session: Session, *, now: datetime | None = None
) -> MarketInsightListResponse:
    """按需生成 stale 指标的解读；幂等，且永不因模型故障返回 HTTP 错误。"""
    if not MARKET_INSIGHT_ENABLED:
        return insight_state(session)

    current = now or datetime.now(UTC)
    snapshot = build_snapshot(session, now=current)
    codes = {item.code for item in snapshot}
    rows = _rows_by_code(session, codes)
    provider_name, model_name = market_insight_provider_meta(get_ai_settings())
    stale = [item for item in snapshot if not _is_fresh(item, rows.get(item.code))]

    def cached() -> MarketInsightListResponse:
        return _assemble(
            snapshot,
            _rows_by_code(session, codes),
            enabled=True,
            provider=provider_name,
            model=model_name,
        )

    if not stale:
        return cached()
    if _cooldown_active(rows, current):
        logger.info("行情解读冷却中，返回缓存")
        return cached()
    if _calls_today(current) >= MARKET_INSIGHT_MAX_CALLS_PER_DAY:
        logger.info("行情解读当日调用次数已达上限，返回缓存")
        return cached()
    if not _GENERATE_LOCK.acquire(blocking=False):
        # 单进程假设：另一请求正在生成，本次直接返回缓存（见模块 docstring）。
        logger.info("已有行情解读生成任务运行，跳过本次重复生成")
        return cached()

    try:
        try:
            provider = build_market_insight_provider(get_ai_settings())
            result = asyncio.run(
                provider.generate_market_insights(MarketInsightInput(items=stale))
            )
        except AIProviderError as exc:
            # AIConfigurationError 是 AIProviderError 子类：配置缺失与模型失败
            # 同样落 failed，不向上抛 HTTP 错误，页面继续展示缓存。
            for item in stale:
                _write_failed(
                    session,
                    rows.get(item.code),
                    item,
                    provider=provider_name,
                    model=model_name,
                    error=str(exc),
                    now=current,
                )
            session.commit()
            logger.warning("行情解读生成失败: %s", exc)
        else:
            _record_call(current)
            _apply_result(session, stale, rows, result, provider=provider, now=current)
            session.commit()
    finally:
        _GENERATE_LOCK.release()

    return cached()
