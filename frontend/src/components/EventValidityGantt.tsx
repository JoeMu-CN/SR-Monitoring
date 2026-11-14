import {useMemo, useState} from 'react';
import type {RiskItem} from '../types';

const HOUR_MS = 60 * 60 * 1000;
const DAY_MS = 24 * HOUR_MS;
/** 全量模式下甘特图内层容器的最小总宽度：短跨度右侧留白，不拉伸日期列。 */
const FULL_MIN_WIDTH = 560;
/** 索引列在桌面端的固定宽度，用于约束内层最小宽度（移动端为 150px）。 */
export const INDEX_COLUMN_WIDTH = 180;
const ROW_HEIGHT_PX = 28;
const HEADER_HEIGHT_PX = 32;
const TOOLTIP_ESTIMATED_HEIGHT_PX = 76;
/** 抽稀后末日标签与上一个标签的最小像素间距，低于它视为文字会重叠。 */
const LABEL_MIN_GAP_PX = 24;

const pad2 = (value: number) => String(value).padStart(2, '0');
const round = (value: number) => Math.round(value * 1000) / 1000;

/** 本地自然日序号：用 UTC 编码年月日，避免夏令时导致的跨天误差。 */
const dayStamp = (value: Date): number => Date.UTC(value.getFullYear(), value.getMonth(), value.getDate());
const startOfDay = (value: Date): Date => new Date(value.getFullYear(), value.getMonth(), value.getDate());
const addDays = (value: Date, days: number): Date => {
  const next = new Date(value);
  next.setDate(next.getDate() + days);
  return next;
};
const dayDifference = (from: Date, to: Date): number => Math.round((dayStamp(to) - dayStamp(from)) / DAY_MS);

/** 组内单个事件的展示模型，字段与后端 merged_events 解耦，缺失时一律降级。 */
export interface GanttMember {
  alertId: number;
  eventId: number;
  summary: string;
  sourceTitle: string;
  level: string;
  /** 优先事件开始时间，回退发布时间。 */
  startAt: string | null;
  /** 提醒有效期截止时间。 */
  expiresAt: string | null;
  status: 'current' | 'expired';
  superseded?: boolean;
  /** 事件影响的供应商数；字段未落地时为 undefined。 */
  affectedSupplierCount?: number | null;
}

export type GanttVariant = 'mini' | 'full';

export interface EventValidityGanttProps {
  readonly members: readonly GanttMember[];
  readonly variant?: GanttVariant;
  readonly now?: Date;
  readonly onSelectEvent?: (eventId: number) => void;
}

export interface GanttRow {
  member: GanttMember;
  leftPercent: number;
  widthPercent: number;
  /** 条在轴上的起始日期索引（0 起），用于按固定列宽换算像素位置。 */
  startIndex: number;
  hasRange: boolean;
  /** 按自然日计算的跨度天数（含首尾日），无区间时为 0。 */
  days: number;
}

export interface GanttLayout {
  axisStart: Date | null;
  axisEnd: Date | null;
  rows: GanttRow[];
}

export interface GanttTick {
  at: Date;
  percent: number;
  label: string;
  /** 抽稀后是否渲染 M/D 标签；该列为今天时为 true。 */
  showLabel: boolean;
  /** 该列是否为今天；轴内最多一列。 */
  isToday?: boolean;
}

export type GanttGroupStatus = 'active' | 'partial' | 'expired';

export interface GanttGroupSummary {
  memberCount: number;
  sourceCount: number;
  earliestStart: Date | null;
  latestExpires: Date | null;
  status: GanttGroupStatus;
}

export type GanttDisplayStatus = 'current' | 'expired' | 'superseded';

/* ── 时间解析与格式化 ─────────────────────────────────────────────────────── */

export function parseGanttTime(value: string | Date | null | undefined): Date | null {
  if (!value) return null;
  const date = value instanceof Date ? value : new Date(value);
  return Number.isNaN(date.getTime()) ? null : date;
}

/** 简洁时间：9/1 08:00；带年份用于悬停详情，避免跨年误读。 */
export function formatGanttMoment(value: string | Date | null | undefined, withYear = false): string {
  const date = parseGanttTime(value);
  if (date === null) return '时间未知';
  const monthDay = `${date.getMonth() + 1}/${date.getDate()}`;
  const time = `${pad2(date.getHours())}:${pad2(date.getMinutes())}`;
  return withYear ? `${date.getFullYear()}/${monthDay} ${time}` : `${monthDay} ${time}`;
}

/** 轴端点与悬停日期的统一格式：只到天，M/D。 */
export function formatGanttDayLabel(value: string | Date | null | undefined): string {
  const date = parseGanttTime(value);
  if (date === null) return '未标注';
  return `${date.getMonth() + 1}/${date.getDate()}`;
}

/** 轴端点标签：按天粒度只给日期，不再出现小时分钟。 */
export function formatGanttAxisLabel(value: Date, _spanMs?: number): string {
  return formatGanttDayLabel(value);
}

/** min ~ max 区间文案；只有一端时降级为「自 …」或「至 …」，两端都没有返回 null。 */
export function formatGanttRange(start: Date | null, end: Date | null, withYear = false): string | null {
  if (start !== null && end !== null) {
    if (start.getTime() === end.getTime()) return formatGanttMoment(start, withYear);
    return `${formatGanttMoment(start, withYear)} ~ ${formatGanttMoment(end, withYear)}`;
  }
  if (start !== null) return `自 ${formatGanttMoment(start, withYear)}`;
  if (end !== null) return `至 ${formatGanttMoment(end, withYear)}`;
  return null;
}

export function displayStatus(member: GanttMember): GanttDisplayStatus {
  if (member.superseded) return 'superseded';
  return member.status === 'expired' ? 'expired' : 'current';
}

export const GANTT_STATUS_LABEL: Record<GanttDisplayStatus, string> = {
  current: '有效',
  expired: '已过期',
  superseded: '已被替代',
};

/* ── 布局计算 ─────────────────────────────────────────────────────────────── */

/**
 * 时间轴分档：按轴包含的自然日数决定每天列宽（像素）。
 * 固定列宽保证同一档位内「1 天条」明显短于「3 天条」，短跨度组不再被拉伸铺满容器。
 */
export function dayColumnWidth(dayCount: number): number {
  if (dayCount <= 7) return 56;
  if (dayCount <= 14) return 40;
  if (dayCount <= 30) return 28;
  if (dayCount <= 90) return 16;
  if (dayCount <= 180) return 10;
  return 6;
}

/** 日期标签抽稀间隔：按每天列宽决定每隔几天显示一个 M/D，避免文字重叠。 */
export function ganttLabelStep(dayWidth: number): number {
  if (dayWidth >= 40) return 1;
  if (dayWidth >= 28) return 2;
  if (dayWidth >= 16) return 3;
  if (dayWidth >= 10) return 7;
  return 14;
}

/**
 * 单列是否显示 M/D 标签：首日、抽稀间隔整点、今天始终显示；
 * 末日尽量保留，但与上一个标签的像素间距不足时隐藏，避免文字重叠。
 */
export function shouldShowTickLabel(index: number, dayCount: number, dayWidth: number): boolean {
  if (index === 0) return true;
  const step = ganttLabelStep(dayWidth);
  if (index % step === 0) return true;
  if (index === dayCount - 1) {
    const previousLabelIndex = index - (index % step);
    return (index - previousLabelIndex) * dayWidth >= LABEL_MIN_GAP_PX;
  }
  return false;
}

/**
 * 轴范围取组内最早日期的 00:00 到最晚日期的次日 00:00，端点落在日边界，无额外留白。
 * 条同样按自然日对齐：开始日 00:00 起，截止日次日 00:00 止；单日事件宽度正好 1 天。
 * 缺开始按轴起点、缺截止按轴终点；两端都缺的成员 hasRange=false，不画条。
 */
export function buildGanttLayout(
  members: readonly GanttMember[],
  _now: Date,
  _variant: GanttVariant,
): GanttLayout {
  const prepared = members.map((member) => ({
    member,
    start: parseGanttTime(member.startAt),
    end: parseGanttTime(member.expiresAt),
  }));

  let earliestDay: Date | null = null;
  let latestDay: Date | null = null;
  for (const item of prepared) {
    for (const value of [item.start, item.end]) {
      if (value === null) continue;
      const day = startOfDay(value);
      if (earliestDay === null || dayStamp(day) < dayStamp(earliestDay)) earliestDay = day;
      if (latestDay === null || dayStamp(day) > dayStamp(latestDay)) latestDay = day;
    }
  }

  if (earliestDay === null || latestDay === null) {
    return {
      axisStart: null,
      axisEnd: null,
      rows: members.map((member) => ({member, leftPercent: 0, widthPercent: 0, startIndex: 0, hasRange: false, days: 0})),
    };
  }

  const axisStart = earliestDay;
  const axisEnd = addDays(latestDay, 1);
  const dayCount = Math.max(1, dayDifference(axisStart, axisEnd));

  const rows = prepared.map(({member, start, end}) => {
    if (start === null && end === null) {
      return {member, leftPercent: 0, widthPercent: 0, startIndex: 0, hasRange: false, days: 0};
    }
    const rawStartIndex = start !== null ? dayDifference(axisStart, startOfDay(start)) : 0;
    const rawEndIndex = end !== null ? dayDifference(axisStart, startOfDay(end)) + 1 : dayCount;
    const startIndex = Math.min(Math.max(rawStartIndex, 0), dayCount - 1);
    const endIndex = Math.min(Math.max(rawEndIndex, startIndex + 1), dayCount);
    const days = Math.max(1, endIndex - startIndex);
    return {
      member,
      leftPercent: round((startIndex / dayCount) * 100),
      widthPercent: round((days / dayCount) * 100),
      startIndex,
      hasRange: true,
      days,
    };
  });

  return {axisStart, axisEnd, rows};
}

/**
 * 顶部刻度：每天一格，标签 M/D 按列宽抽稀；传入 now 时标出今天所在列。
 * 今天列不参与抽稀，始终带标签。
 */
export function buildGanttTicks(axisStart: Date, axisEnd: Date, now?: Date): GanttTick[] {
  const dayCount = dayDifference(startOfDay(axisStart), startOfDay(axisEnd));
  if (dayCount <= 0) return [];
  const todayStamp = now ? dayStamp(startOfDay(now)) : null;
  const dayWidth = dayColumnWidth(dayCount);
  const ticks: GanttTick[] = [];

  for (let index = 0; index < dayCount; index += 1) {
    const at = addDays(startOfDay(axisStart), index);
    const isToday = todayStamp !== null && dayStamp(at) === todayStamp;
    ticks.push({
      at,
      percent: round((index / dayCount) * 100),
      label: `${at.getMonth() + 1}/${at.getDate()}`,
      showLabel: isToday || shouldShowTickLabel(index, dayCount, dayWidth),
      ...(isToday ? {isToday: true} : {}),
    });
  }
  return ticks;
}

/** 后端组级状态（active|partially_expired|expired）归一到徽标口径；无法识别时返回 null。 */
export function normalizeGroupStatus(raw: unknown): GanttGroupStatus | null {
  if (raw === 'active') return 'active';
  if (raw === 'partially_expired' || raw === 'partial') return 'partial';
  if (raw === 'expired') return 'expired';
  return null;
}

export function summarizeGanttGroup(members: readonly GanttMember[]): GanttGroupSummary {
  const sources = new Set<string>();
  const starts: number[] = [];
  const ends: number[] = [];
  let expiredCount = 0;

  for (const member of members) {
    if (member.sourceTitle) sources.add(member.sourceTitle);
    const start = parseGanttTime(member.startAt);
    const end = parseGanttTime(member.expiresAt);
    if (start !== null) starts.push(start.getTime());
    if (end !== null) ends.push(end.getTime());
    if (member.status === 'expired' || member.superseded) expiredCount += 1;
  }

  // 字段全缺失时回退 active，不把未知状态误报成失效。
  const status: GanttGroupStatus = expiredCount === 0
    ? 'active'
    : expiredCount === members.length ? 'expired' : 'partial';

  return {
    memberCount: members.length,
    sourceCount: sources.size,
    earliestStart: starts.length > 0 ? new Date(Math.min(...starts)) : null,
    latestExpires: ends.length > 0 ? new Date(Math.max(...ends)) : null,
    status,
  };
}

/* ── 兼容层：把尚未落地的组内事件字段归一成 GanttMember ──────────────────── */

const readField = (raw: Record<string, unknown>, keys: readonly string[]): unknown => {
  for (const key of keys) {
    const value = raw[key];
    if (value !== undefined && value !== null && value !== '') return value;
  }
  return undefined;
};

const readText = (raw: Record<string, unknown>, keys: readonly string[]): string => {
  const value = readField(raw, keys);
  return typeof value === 'string' ? value : '';
};

const readNumber = (raw: Record<string, unknown>, keys: readonly string[]): number | null => {
  const value = readField(raw, keys);
  const parsed = typeof value === 'number' ? value : Number(value);
  return Number.isFinite(parsed) ? parsed : null;
};

const readTime = (raw: Record<string, unknown>, keys: readonly string[]): string | null => {
  const value = readField(raw, keys);
  if (typeof value === 'string') return parseGanttTime(value) !== null ? value : null;
  if (value instanceof Date) return value.toISOString();
  return null;
};

/**
 * 组内事件字段尚未全部进入 api.ts：这里同时接受 camelCase 与 snake_case，
 * 未知或缺失字段一律降级，保证不依赖未落地的类型也能渲染。
 */
export function toGanttMember(
  raw: unknown,
  fallback: Partial<GanttMember> = {},
  now: Date = new Date(),
): GanttMember | null {
  if (raw === null || typeof raw !== 'object') return null;
  const bucket = raw as Record<string, unknown>;

  const statusRaw = readText(bucket, ['status', 'alertStatus', 'alert_status', 'validityState', 'validity_state']).toLowerCase();
  const supersededFlag = readField(bucket, ['superseded', 'versionSuperseded', 'version_superseded', 'supersededBy', 'superseded_by']);
  const superseded = statusRaw === 'superseded' || Boolean(supersededFlag);
  const expiresAt = readTime(bucket, ['expiresAt', 'expires_at', 'validUntil', 'valid_until']) ?? fallback.expiresAt ?? null;

  let status: 'current' | 'expired' = 'current';
  if (['expired', 'invalid', 'revoked', 'legacy', 'irrelevant', 'conflicted', 'superseded'].includes(statusRaw)) {
    status = 'expired';
  } else if (['current', 'valid', 'active'].includes(statusRaw)) {
    status = 'current';
  } else if (fallback.status !== undefined) {
    status = fallback.status;
  } else {
    // 状态字段缺失时按截止时间判断，避免把早已过期的事件画成有效。
    const expiry = parseGanttTime(expiresAt);
    status = expiry !== null && expiry.getTime() < now.getTime() ? 'expired' : 'current';
  }

  return {
    alertId: readNumber(bucket, ['alertId', 'alert_id', 'id']) ?? fallback.alertId ?? 0,
    eventId: readNumber(bucket, ['eventId', 'event_id']) ?? fallback.eventId ?? 0,
    summary: readText(bucket, ['summary', 'eventSummary', 'event_summary']) || fallback.summary || '未提供事件摘要',
    sourceTitle: readText(bucket, ['sourceTitle', 'source_title', 'source']) || fallback.sourceTitle || '来源未披露',
    level: readText(bucket, ['level', 'severity']) || fallback.level || 'P4',
    startAt: readTime(bucket, ['startAt', 'validFrom', 'start_at', 'valid_from', 'eventStartAt', 'event_start_at', 'publishedAt', 'published_at'])
      ?? fallback.startAt
      ?? null,
    expiresAt,
    status,
    superseded: superseded || Boolean(fallback.superseded),
    affectedSupplierCount: readNumber(bucket, ['affectedSupplierCount', 'affected_supplier_count', 'supplierCount', 'supplier_count'])
      ?? fallback.affectedSupplierCount
      ?? null,
  };
}

/**
 * 从列表项还原组内事件：mergedEvents 缺失时用当前卡片自身的 validUntil 画单条，
 * 存在且包含代表事件时以映射数据为准，不重复出现代表事件。
 */
export function riskItemMembers(item: RiskItem): GanttMember[] {
  const bucket = item as unknown as Record<string, unknown>;
  const mergedRaw = Array.isArray(bucket.mergedEvents)
    ? bucket.mergedEvents
    : Array.isArray(bucket.merged_events) ? bucket.merged_events : [];
  const selfAlertId = Number(item.id);
  const selfMember: GanttMember = {
    alertId: Number.isFinite(selfAlertId) ? selfAlertId : 0,
    eventId: readNumber(bucket, ['eventId', 'event_id']) ?? 0,
    summary: item.summary,
    sourceTitle: item.source ?? '来源未披露',
    level: item.level,
    startAt: readTime(bucket, ['eventStartAt', 'event_start_at']),
    expiresAt: item.validUntil ?? null,
    status: item.status === 'invalid' ? 'expired' : 'current',
    superseded: item.validityState === 'superseded',
  };

  const members: GanttMember[] = [];
  for (const raw of mergedRaw) {
    const member = toGanttMember(raw, {level: item.level});
    if (member !== null) members.push(member);
  }

  const selfIndex = members.findIndex((member) => selfMember.alertId > 0 && member.alertId === selfMember.alertId);
  if (selfIndex >= 0) {
    // 映射层已包含代表事件：补齐列表项才知道的字段，避免重复一条。
    const mergedSelf = members[selfIndex];
    members[selfIndex] = {
      ...mergedSelf,
      summary: mergedSelf.summary || selfMember.summary,
      sourceTitle: mergedSelf.sourceTitle === '来源未披露' ? selfMember.sourceTitle : mergedSelf.sourceTitle,
      level: mergedSelf.level || selfMember.level,
      startAt: mergedSelf.startAt ?? selfMember.startAt,
      expiresAt: mergedSelf.expiresAt ?? selfMember.expiresAt,
      status: mergedSelf.status,
    };
    return members;
  }
  return [selfMember, ...members];
}

/* ── 组件 ─────────────────────────────────────────────────────────────────── */

const TONE_CLASS: Record<GanttDisplayStatus, string> = {
  current: 'bg-[#185fa5]',
  expired: 'bg-slate-400 dark:bg-slate-600',
  superseded: 'border border-dashed border-amber-500 bg-amber-500/30',
};

/** 跨度标签落在条内时的文字颜色：深色条用白字，琥珀虚线用深色字。 */
const TONE_TEXT_CLASS: Record<GanttDisplayStatus, string> = {
  current: 'text-white',
  expired: 'text-white',
  superseded: 'text-amber-900 dark:text-amber-100',
};

const rowKey = (member: GanttMember, index: number) => `${member.alertId}-${member.eventId}-${index}`;

/** 条与索引列的读屏文案：序号、信源、起止日与状态；摘要交给 tooltip。 */
const barLabel = (member: GanttMember, index: number): string => (
  `#${index + 1} ${member.sourceTitle}；开始 ${formatGanttDayLabel(member.startAt)}；截止 ${formatGanttDayLabel(member.expiresAt)}；状态：${GANTT_STATUS_LABEL[displayStatus(member)]}`
);

const dayRangeLabel = (member: GanttMember): string => (
  `${formatGanttDayLabel(member.startAt)} – ${formatGanttDayLabel(member.expiresAt)}`
);

export const EventValidityGantt = ({members, variant = 'full', now, onSelectEvent}: EventValidityGanttProps) => {
  const fallbackNow = useMemo(() => new Date(), []);
  const reference = now ?? fallbackNow;
  const layout = useMemo(
    () => buildGanttLayout(members, reference, variant),
    [members, reference, variant],
  );

  if (layout.axisStart === null || layout.axisEnd === null) {
    return (
      <p className="rounded-lg border border-dashed border-slate-200 px-3 py-2 text-[11px] text-slate-400 dark:border-slate-700 dark:text-slate-500">
        暂无可展示的有效期
      </p>
    );
  }

  const shared = {axisStart: layout.axisStart, axisEnd: layout.axisEnd, rows: layout.rows, now: reference, onSelectEvent};
  return variant === 'mini'
    ? <MiniTimeline {...shared} />
    : <FullTimeline {...shared} />;
};

interface TimelineProps {
  axisStart: Date;
  axisEnd: Date;
  rows: readonly GanttRow[];
  now: Date;
  onSelectEvent?: (eventId: number) => void;
}

const nowPosition = (axisStart: Date, axisEnd: Date, now: Date): number | null => {
  const total = axisEnd.getTime() - axisStart.getTime();
  if (total <= 0) return null;
  if (now.getTime() < axisStart.getTime() || now.getTime() > axisEnd.getTime()) return null;
  return round(((now.getTime() - axisStart.getTime()) / total) * 100);
};

const Bar = ({row, index, variant, dayWidth, onSelectEvent}: {
  row: GanttRow;
  index: number;
  variant: GanttVariant;
  /** full 模式下的每天列宽；传入时用像素定位，保证 3 天条正好是 1 天的 3 倍。 */
  dayWidth?: number;
  onSelectEvent?: (eventId: number) => void;
}) => {
  const label = barLabel(row.member, index);
  const key = rowKey(row.member, index);
  const position = dayWidth === undefined
    ? {left: `${row.leftPercent}%`, width: `${row.widthPercent}%`}
    : {left: `${row.startIndex * dayWidth}px`, width: `${row.days * dayWidth}px`};
  const shellClass = `group absolute top-1/2 z-10 flex ${variant === 'mini' ? 'h-2.5' : 'h-6'} -translate-y-1/2 items-center rounded-full transition focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#185fa5]`;

  return (
    <button
      type="button"
      data-testid="gantt-bar"
      aria-label={label}
      title={variant === 'mini' ? label : undefined}
      className={shellClass}
      style={position}
      onClick={(event) => {
        event.stopPropagation();
        onSelectEvent?.(row.member.eventId);
      }}
    >
      <span
        aria-hidden
        className={`block w-full rounded-full transition group-hover:brightness-110 ${variant === 'mini' ? 'h-1' : 'h-2.5'} ${TONE_CLASS[displayStatus(row.member)]}`}
      />
    </button>
  );
};

/** 跨度天数贴在条右侧；靠近轴末端时向左翻转，条占满全宽时落在条内。 */
const SpanLabel = ({row}: {row: GanttRow}) => {
  const status = displayStatus(row.member);
  const rightPercent = row.leftPercent + row.widthPercent;
  const text = `${Math.max(1, row.days)} 天`;
  const base = 'pointer-events-none absolute top-1/2 z-10 whitespace-nowrap font-mono text-[10px] leading-none';
  const outside = `${base} -translate-y-1/2 text-slate-400 dark:text-slate-500`;

  if (rightPercent <= 88) {
    return (
      <span
        data-testid="gantt-span"
        className={outside}
        style={{left: `calc(${rightPercent}% + 0.375rem)`}}
      >
        {text}
      </span>
    );
  }
  if (row.leftPercent >= 10) {
    return (
      <span
        data-testid="gantt-span"
        className={outside}
        style={{right: `calc(${100 - row.leftPercent}% + 0.375rem)`}}
      >
        {text}
      </span>
    );
  }
  if (row.widthPercent >= 20) {
    return (
      <span
        data-testid="gantt-span"
        className={`${base} ${TONE_TEXT_CLASS[status]}`}
        style={{left: `calc(${rightPercent}% - 0.375rem)`, transform: 'translate(-100%, -50%)'}}
      >
        {text}
      </span>
    );
  }
  return null;
};

const MiniTimeline = ({axisStart, axisEnd, rows, now, onSelectEvent}: TimelineProps) => {
  const span = axisEnd.getTime() - axisStart.getTime();
  const nowPercent = nowPosition(axisStart, axisEnd, now);

  return (
    <div role="group" aria-label={`事件有效期概览，共 ${rows.length} 个事件`} className="w-full">
      <div className="relative">
        {rows.map((row, index) => (
          <div key={rowKey(row.member, index)} className="relative h-2.5">
            <span aria-hidden className="absolute inset-x-0 top-1/2 h-1 -translate-y-1/2 rounded-full bg-slate-100 dark:bg-slate-800/80" />
            {row.hasRange && (
              <Bar row={row} index={index} variant="mini" onSelectEvent={onSelectEvent} />
            )}
          </div>
        ))}
        {nowPercent !== null && (
          <>
            <span
              data-testid="gantt-today-line"
              aria-hidden
              className="pointer-events-none absolute inset-y-0 w-px border-l border-dashed border-red-500/80"
              style={{left: `${nowPercent}%`}}
            />
            <span
              data-testid="gantt-today-dot"
              aria-hidden
              className="pointer-events-none absolute -bottom-1 h-1.5 w-1.5 -translate-x-1/2 rounded-full bg-red-500"
              style={{left: `${nowPercent}%`}}
            />
          </>
        )}
      </div>
      <div className="mt-1 flex items-center justify-between gap-2 font-mono text-[10px] text-slate-400 dark:text-slate-500">
        <span>{formatGanttAxisLabel(axisStart, span)}</span>
        {nowPercent === null && <span className="font-sans font-semibold text-red-500">今天在范围外</span>}
        <span>{formatGanttAxisLabel(axisEnd, span)}</span>
      </div>
    </div>
  );
};

const FullTimeline = ({axisStart, axisEnd, rows, now, onSelectEvent}: TimelineProps) => {
  const ticks = useMemo(() => buildGanttTicks(axisStart, axisEnd, now), [axisStart, axisEnd, now]);
  const [activeKey, setActiveKey] = useState<string | null>(null);
  const activeIndex = rows.findIndex((row, index) => rowKey(row.member, index) === activeKey);
  const activeRow = activeIndex >= 0 ? rows[activeIndex] : null;
  const todayTick = ticks.find((tick) => tick.isToday) ?? null;
  const dayCount = ticks.length;
  const columnWidthPercent = dayCount > 0 ? 100 / dayCount : 0;
  // 每天固定像素宽度：同一档位内 1 天条与 3 天条严格成比例，不再随容器拉伸。
  const dayWidth = dayColumnWidth(dayCount);
  const timelineWidth = dayCount * dayWidth;
  // 外层最小宽度只用于窄屏横向滚动，不参与日期列宽计算。
  const minWidth = Math.max(FULL_MIN_WIDTH, INDEX_COLUMN_WIDTH + timelineWidth);
  const tooltipTop = Math.max(
    4,
    HEADER_HEIGHT_PX + activeIndex * ROW_HEIGHT_PX + ROW_HEIGHT_PX / 2 - 8 - TOOLTIP_ESTIMATED_HEIGHT_PX,
  );
  const tooltipStyle = activeRow === null ? undefined : {top: tooltipTop};

  return (
    <div role="group" aria-label="事件有效期甘特图" className="relative w-full">
      <div className="overflow-x-auto pb-1">
        {/* 内层宽度 = 索引列 + 时间轴；短跨度右侧留白，不压缩或拉伸日期列。 */}
        <div className="flex w-max" style={{minWidth}}>
          {/* 左侧索引列：固定宽度、横向滚动时 sticky，点击与条一致。 */}
          <div className="sticky left-0 z-20 w-[150px] shrink-0 border-r border-slate-200/80 bg-white dark:border-slate-700/60 dark:bg-slate-800 sm:w-[180px]">
            <div aria-hidden className="h-8 border-b border-slate-200/80 dark:border-slate-700/60" />
            {rows.map((row, index) => (
              <div key={rowKey(row.member, index)} className="h-7 border-b border-slate-100/70 dark:border-slate-800/60">
                <button
                  type="button"
                  data-testid="gantt-index"
                  aria-label={`#${index + 1} ${row.member.sourceTitle}`}
                  title={row.member.sourceTitle}
                  onClick={() => onSelectEvent?.(row.member.eventId)}
                  onMouseEnter={() => setActiveKey(rowKey(row.member, index))}
                  onMouseLeave={() => setActiveKey(null)}
                  onFocus={() => setActiveKey(rowKey(row.member, index))}
                  onBlur={() => setActiveKey(null)}
                  className="flex h-full w-full items-center gap-1.5 pr-2 text-left focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-[-2px] focus-visible:outline-[#185fa5]"
                >
                  <span aria-hidden className="w-6 shrink-0 text-right font-mono text-[10px] text-slate-400 dark:text-slate-500">
                    #{index + 1}
                  </span>
                  <span className="line-clamp-1 min-w-0 text-[12px] font-medium text-slate-700 dark:text-slate-200">
                    {row.member.sourceTitle}
                  </span>
                </button>
              </div>
            ))}
          </div>

          {/* 时间轴：宽度由分档列宽决定，每列固定像素、严格等宽。 */}
          <div
            data-testid="gantt-timeline"
            className="relative shrink-0"
            style={{width: `${timelineWidth}px`}}
          >
            <div aria-hidden className="pointer-events-none absolute inset-0 z-0 flex">
              {ticks.map((tick, index) => (
                <div
                  key={tick.at.getTime()}
                  data-testid="gantt-day-column"
                  className={`h-full shrink-0 ${index % 2 === 0 ? 'bg-slate-50/60 dark:bg-slate-800/30' : ''} ${index > 0 ? 'border-l border-slate-200/60 dark:border-slate-700/50' : ''}`}
                  style={{width: `${dayWidth}px`}}
                />
              ))}
            </div>

            {todayTick !== null && (
              <div
                aria-hidden
                data-testid="gantt-today-column"
                className="pointer-events-none absolute bottom-0 top-0 z-0 bg-red-500/5 dark:bg-red-400/5"
                style={{left: `${todayTick.percent}%`, width: `${columnWidthPercent}%`}}
              />
            )}

            <div className="sticky top-0 z-10 h-8 border-b border-slate-200/80 bg-white/95 backdrop-blur-sm dark:border-slate-700/60 dark:bg-slate-800/95">
              {ticks.map((tick, index) => (
                <div
                  key={tick.at.getTime()}
                  className={`absolute inset-y-0 flex flex-col justify-center gap-0.5 ${dayWidth < 40 && index === 0 ? 'items-start' : dayWidth < 40 && index === dayCount - 1 ? 'items-end' : 'items-center'} ${index > 0 ? 'border-l border-slate-200/60 dark:border-slate-700/50' : ''} ${tick.isToday === true ? 'bg-red-500/5' : ''}`}
                  style={{left: `${tick.percent}%`, width: `${columnWidthPercent}%`}}
                >
                  {tick.isToday === true && (
                    <span className="rounded-sm bg-red-500/10 px-1 text-[9px] font-semibold leading-none text-red-600 dark:text-red-400">今天</span>
                  )}
                  {tick.showLabel && (
                    <span className={`whitespace-nowrap font-mono text-[10px] leading-none ${tick.isToday === true ? 'text-red-600 dark:text-red-400' : 'text-slate-400 dark:text-slate-500'}`}>
                      {tick.label}
                    </span>
                  )}
                </div>
              ))}
            </div>

            {rows.map((row, index) => (
              <div key={rowKey(row.member, index)} className="relative h-7 border-b border-slate-100/70 dark:border-slate-800/60">
                <span aria-hidden className="absolute inset-x-0 top-1/2 h-2.5 -translate-y-1/2 rounded-full bg-slate-100/70 dark:bg-slate-800/50" />
                {row.hasRange && (
                  <Bar row={row} index={index} variant="full" dayWidth={dayWidth} onSelectEvent={onSelectEvent} />
                )}
                {row.hasRange && <SpanLabel row={row} />}
              </div>
            ))}

            {todayTick !== null && (
              <span
                aria-hidden
                data-testid="gantt-today-line"
                className="pointer-events-none absolute bottom-0 top-0 z-[5] border-l border-red-500/80"
                style={{left: `${todayTick.percent}%`}}
              />
            )}

          </div>
        </div>
      </div>
      {/* tooltip 锚定左侧索引行，悬停/聚焦索引时出现；放在滚动容器外，避免被横向裁切。 */}
      {activeRow !== null && tooltipStyle !== undefined && (
        <div
          role="tooltip"
          data-testid="gantt-tooltip"
          className="pointer-events-none absolute left-[154px] top-0 z-40 w-48 rounded-xl border border-slate-200/80 bg-white/95 p-2 text-left shadow-lg backdrop-blur-sm sm:left-[184px] dark:border-slate-700/70 dark:bg-slate-800/95"
          style={tooltipStyle}
        >
          <p className="line-clamp-2 text-[11px] font-semibold leading-snug text-slate-700 dark:text-slate-100">
            {activeRow.member.summary}
          </p>
          <p className="mt-1 truncate font-mono text-[10px] text-slate-500 dark:text-slate-400">
            {activeRow.member.sourceTitle}
          </p>
          <p className="mt-0.5 flex items-center gap-1.5 text-[10px] text-slate-500 dark:text-slate-400">
            <span className="font-mono">{dayRangeLabel(activeRow.member)}</span>
            <span aria-hidden>·</span>
            <span>{GANTT_STATUS_LABEL[displayStatus(activeRow.member)]}</span>
          </p>
        </div>
      )}
    </div>
  );
};
