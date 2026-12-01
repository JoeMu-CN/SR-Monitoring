import {useEffect, useRef, useState} from 'react';
import type {PointerEvent as ReactPointerEvent} from 'react';
import type {DashboardTrendPoint, DashboardWindowDays} from '../api';
import {useIsDarkTheme} from '../hooks/useIsDarkTheme';

/** 总览大屏趋势：按日新增提醒的连续折线。
 *
 * - 纵轴按窗口内峰值取整刻度，拖动时上限不跳动；
 * - 视口固定最多 14 天，超出部分可水平拖动查看往期；
 * - 悬停节点显示当日条数，拖动中不触发悬停。
 */

const MAX_VISIBLE_DAYS = 14;
const AXIS_WIDTH = 30;
const PLOT_PADDING = {top: 16, right: 10, bottom: 20};
const X_INSET = 8;
const TREND_WINDOWS = [7, 30, 90] as const;

const formatDay = (value: string): string => value.length >= 10 ? value.slice(5) : value;

/** 纵轴上限取整到 1/2/3/4/6/8 × 10^n，避免出现 7、13 这类怪刻度，也不把 6 抬到 10。 */
const niceMax = (value: number): number => {
  const target = Math.max(1, value);
  const magnitude = 10 ** Math.floor(Math.log10(target));
  const normalized = target / magnitude;
  const step = normalized <= 1 ? 1
    : normalized <= 2 ? 2
      : normalized <= 3 ? 3
        : normalized <= 4 ? 4
          : normalized <= 6 ? 6
            : normalized <= 8 ? 8
              : 10;
  return step * magnitude;
};

interface OverviewTrendProps {
  readonly points: readonly DashboardTrendPoint[];
  readonly loading?: boolean;
  /** 趋势窗口；控件已移入卡片标题栏，仍写回 URL。 */
  readonly days: DashboardWindowDays;
  readonly onDaysChange: (days: DashboardWindowDays) => void;
}

export const OverviewTrend = ({points, loading = false, days, onDaysChange}: OverviewTrendProps) => {
  const isDark = useIsDarkTheme();
  const palette = isDark
    ? {
      line: '#38bdf8',
      fill: '#38bdf8',
      node: '#7dd3fc',
      nodeHover: '#e0f2fe',
      grid: 'rgba(56,189,248,0.1)',
      crosshair: 'rgba(125,211,252,0.35)',
    }
    : {
      line: '#007aff',
      fill: '#007aff',
      node: '#007aff',
      nodeHover: '#ffffff',
      grid: 'rgba(148,163,184,0.22)',
      crosshair: 'rgba(0,122,255,0.3)',
    };
  const total = points.reduce((sum, point) => sum + point.count, 0);
  const peak = points.reduce((max, point) => Math.max(max, point.count), 0);
  const yMax = niceMax(peak);
  const yTicks = Array.from(new Set([0, Math.round(yMax / 2), yMax])).sort((left, right) => left - right);

  const plotRef = useRef<HTMLDivElement | null>(null);
  const dragRef = useRef<{startX: number; startOffset: number; pointerId: number | undefined} | null>(null);
  const [size, setSize] = useState({width: 600, height: 150});
  // null = 跟随最新一段；拖动后固定为某段起点，窗口变化再回到最新。
  const [offsetState, setOffsetState] = useState<number | null>(null);
  const [hover, setHover] = useState<number | null>(null);
  const [dragging, setDragging] = useState(false);

  // 按实际像素绘制：viewBox 与容器同尺寸，文字与圆点不会被拉伸成椭圆。
  useEffect(() => {
    const element = plotRef.current;
    if (element === null || typeof ResizeObserver === 'undefined') return;
    const observer = new ResizeObserver((entries) => {
      const entry = entries[0];
      if (entry === undefined) return;
      const {width, height} = entry.contentRect;
      setSize({width: Math.max(1, width), height: Math.max(1, height)});
    });
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  const visibleDays = Math.min(points.length, MAX_VISIBLE_DAYS);
  const maxOffset = Math.max(0, points.length - visibleDays);
  const offset = Math.min(offsetState ?? maxOffset, maxOffset);

  // 数据窗口变化时回到最新一段。
  useEffect(() => {
    setOffsetState(null);
    setHover(null);
  }, [points.length]);

  const plotWidth = Math.max(1, size.width);
  const plotHeight = Math.max(1, size.height - PLOT_PADDING.top - PLOT_PADDING.bottom);
  const step = visibleDays > 1 ? (plotWidth - X_INSET * 2) / (visibleDays - 1) : 0;
  const x = (index: number): number => visibleDays > 1 ? X_INSET + (index - offset) * step : plotWidth / 2;
  const y = (value: number): number => PLOT_PADDING.top + plotHeight - (value / yMax) * plotHeight;

  const visiblePoints = points.slice(offset, offset + visibleDays);
  const line = visiblePoints
    .map((point, index) => `${index === 0 ? 'M' : 'L'}${x(offset + index).toFixed(1)} ${y(point.count).toFixed(1)}`)
    .join(' ');
  const baseline = PLOT_PADDING.top + plotHeight;
  const area = visiblePoints.length > 0
    ? `${line} L${x(offset + visiblePoints.length - 1).toFixed(1)} ${baseline} L${x(offset).toFixed(1)} ${baseline} Z`
    : '';

  const axisIndexes = visibleDays > 3
    ? [offset, offset + Math.floor((visibleDays - 1) / 2), offset + visibleDays - 1]
    : Array.from({length: visibleDays}, (_value, index) => offset + index);

  const clampOffset = (value: number): number => Math.min(Math.max(0, value), maxOffset);
  const canDrag = maxOffset > 0;

  const handlePointerDown = (event: ReactPointerEvent<HTMLDivElement>) => {
    if (!canDrag) return;
    dragRef.current = {startX: event.clientX, startOffset: offset, pointerId: event.pointerId};
    event.currentTarget.setPointerCapture?.(event.pointerId);
    setDragging(true);
    setHover(null);
  };

  const handlePointerMove = (event: ReactPointerEvent<HTMLDivElement>) => {
    const rect = event.currentTarget.getBoundingClientRect();
    const drag = dragRef.current;
    if (drag !== null) {
      if (step > 0) {
        const shift = Math.round((drag.startX - event.clientX) / step);
        if (Number.isFinite(shift)) setOffsetState(clampOffset(drag.startOffset + shift));
      }
      return;
    }
    if (step <= 0) {
      setHover(null);
      return;
    }
    const localX = event.clientX - rect.left;
    const index = Math.round((localX - X_INSET) / step) + offset;
    setHover(index >= offset && index < offset + visibleDays && points[index] !== undefined ? index : null);
  };

  const endDrag = (event: ReactPointerEvent<HTMLDivElement>) => {
    if (dragRef.current === null) return;
    dragRef.current = null;
    setDragging(false);
    event.currentTarget.releasePointerCapture?.(event.pointerId);
  };

  const hoveredPoint = hover === null ? undefined : points[hover];
  const tooltipLeft = hover === null ? 0 : Math.min(Math.max(x(hover), 60), Math.max(60, plotWidth - 60));

  return (
    <section className="flex h-full min-h-0 flex-col rounded-xl border border-slate-200/80 bg-white shadow-sm dark:border-sky-400/15 dark:bg-transparent dark:bg-[linear-gradient(180deg,rgba(12,30,54,0.8),rgba(6,14,27,0.6))] dark:shadow-none">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 px-3.5 py-2 dark:border-sky-400/10">
        <div className="flex flex-wrap items-baseline gap-2">
          <h2 className="text-[13px] font-bold tracking-[0.1em] text-slate-900 dark:text-sky-100">风险新增趋势</h2>
          <span className="text-[9px] tracking-[0.16em] text-slate-400 dark:text-sky-500/70">DAILY NEW ALERTS</span>
          {canDrag && !loading && (
            <span className="font-mono text-[9px] text-slate-400 dark:text-sky-500/60">← 拖动查看往期 →</span>
          )}
        </div>
        <div className="flex items-center gap-2">
          <div className="flex items-center rounded-md border border-slate-200 bg-slate-50 p-0.5 text-[9px] font-semibold text-slate-500 dark:border-sky-400/15 dark:bg-sky-400/5 dark:text-sky-300/80">
            {TREND_WINDOWS.map((range) => (
              <button
                key={range}
                type="button"
                aria-pressed={days === range}
                onClick={() => onDaysChange(range)}
                className={`rounded px-2 py-0.5 transition ${days === range
                  ? 'bg-[#007aff] font-bold text-white shadow-sm dark:bg-sky-400 dark:text-[#04111f]'
                  : 'hover:text-slate-900 dark:hover:text-sky-100'}`}
              >
                {range} 天
              </button>
            ))}
          </div>
          <span className="w-[64px] whitespace-nowrap text-right font-mono text-[10px] text-slate-600 dark:text-sky-300/80">
            {loading ? '同步中…' : `合计 ${total.toLocaleString('zh-CN')} 条`}
          </span>
        </div>
      </div>

      <div className="flex min-h-[100px] flex-1 items-stretch px-2 pb-1.5 pt-2">
        {points.length === 0 ? (
          <div className="grid w-full place-items-center text-[12px] text-slate-400 dark:text-sky-300/60">
            {loading ? '正在加载趋势…' : '暂无按日趋势数据'}
          </div>
        ) : (
          <>
            <div data-testid="trend-y-axis" aria-hidden="true" className="relative w-[30px] shrink-0">
              {yTicks.map((tick) => (
                <span
                  key={tick}
                  className="absolute right-1.5 -translate-y-1/2 font-mono text-[9px] leading-none text-slate-400 dark:text-sky-500/70"
                  style={{top: y(tick)}}
                >
                  {tick}
                </span>
              ))}
            </div>

            <div
              ref={plotRef}
              data-testid="trend-plot"
              className={`relative min-w-0 flex-1 ${canDrag ? (dragging ? 'cursor-grabbing' : 'cursor-grab') : 'cursor-default'}`}
              style={{touchAction: 'pan-y'}}
              onPointerDown={handlePointerDown}
              onPointerMove={handlePointerMove}
              onPointerUp={endDrag}
              onPointerCancel={endDrag}
              onPointerLeave={() => { setHover(null); }}
            >
              <svg
                className="h-full w-full"
                viewBox={`0 0 ${plotWidth} ${size.height}`}
                preserveAspectRatio="none"
                role="img"
                aria-label={`近 ${points.length} 天新增提醒趋势，当前显示 ${visiblePoints.length} 天，合计 ${total} 条`}
              >
                <defs>
                  <linearGradient id="overview-trend-fill" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0%" stopColor={palette.fill} stopOpacity={isDark ? '0.36' : '0.18'} />
                    <stop offset="100%" stopColor={palette.fill} stopOpacity="0" />
                  </linearGradient>
                </defs>
                {yTicks.map((tick) => (
                  <line
                    key={tick}
                    x1={0}
                    y1={y(tick)}
                    x2={plotWidth}
                    y2={y(tick)}
                    stroke={palette.grid}
                    strokeDasharray={tick === 0 ? undefined : '2 4'}
                  />
                ))}
                <path d={area} fill="url(#overview-trend-fill)" />
                <path d={line} fill="none" stroke={palette.line} strokeWidth={1.8} strokeLinejoin="round" />
                {visiblePoints.map((point, index) => (
                  <circle
                    key={point.date}
                    data-testid={`trend-node-${point.date}`}
                    cx={x(offset + index)}
                    cy={y(point.count)}
                    r={hover === offset + index ? 4 : 2}
                    fill={hover === offset + index ? palette.nodeHover : palette.node}
                    stroke={hover === offset + index ? palette.line : 'none'}
                    strokeWidth={1.5}
                    onMouseEnter={() => setHover(offset + index)}
                  />
                ))}
                {hover !== null && hoveredPoint !== undefined && (
                  <line
                    x1={x(hover)}
                    y1={PLOT_PADDING.top}
                    x2={x(hover)}
                    y2={baseline}
                    stroke={palette.crosshair}
                    strokeDasharray="2 3"
                  />
                )}
              </svg>

              {hoveredPoint !== undefined && (
                <div
                  data-testid="trend-tooltip"
                  role="status"
                  className="pointer-events-none absolute z-10 -translate-x-1/2 -translate-y-full whitespace-nowrap rounded border border-slate-200 bg-white/95 px-2 py-1 text-[10px] leading-tight text-slate-700 shadow-lg dark:border-sky-400/30 dark:bg-[#08182b]/95 dark:text-sky-100 dark:shadow-[0_6px_18px_rgba(2,10,22,0.6)]"
                  style={{left: tooltipLeft, top: Math.max(30, y(hoveredPoint.count) - 8)}}
                >
                  <span className="font-mono text-slate-500 dark:text-sky-300/80">{hoveredPoint.date}</span>
                  <span className="ml-1.5 font-mono font-bold text-slate-900 dark:text-sky-100">{hoveredPoint.count} 条</span>
                </div>
              )}

              <div className="pointer-events-none absolute inset-x-0 bottom-0" style={{height: PLOT_PADDING.bottom}}>
                {axisIndexes.map((index) => {
                  const point = points[index];
                  if (point === undefined) return null;
                  return (
                    <span
                      key={point.date}
                      className="absolute top-1 -translate-x-1/2 whitespace-nowrap font-mono text-[9px] leading-none text-slate-400 dark:text-sky-500/70"
                      style={{left: Math.min(Math.max(x(index), 18), Math.max(18, plotWidth - 18))}}
                    >
                      {formatDay(point.date)}
                    </span>
                  );
                })}
              </div>
            </div>
          </>
        )}
      </div>
    </section>
  );
};
