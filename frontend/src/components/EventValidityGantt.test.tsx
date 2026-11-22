import {act, cleanup, render, screen} from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import {afterEach, describe, expect, it, vi} from 'vitest';
import {
  EventValidityGantt,
  buildGanttLayout,
  buildGanttTicks,
  dayColumnWidth,
  formatGanttRange,
  ganttLabelStep,
  riskItemMembers,
  type GanttMember,
} from './EventValidityGantt';
import type {RiskItem} from '../types';

/** 用本地自然日构造时间，避免断言受运行环境时区影响。 */
const day = (month: number, date: number, hour = 0): Date => new Date(2026, month - 1, date, hour);
const iso = (value: Date) => value.toISOString();
/** 轴起点 9/1 之后第 N 天的日期，跨月由 Date 自行归一。 */
const axisEnd = (dayCount: number): Date => new Date(2026, 8, 1 + dayCount);
/** 同上，返回 M/D 文案，用于断言抽稀后的标签。 */
const labelAtOffset = (offset: number): string => {
  const date = axisEnd(offset);
  return `${date.getMonth() + 1}/${date.getDate()}`;
};

const member = (overrides: Partial<GanttMember> = {}): GanttMember => ({
  alertId: 1,
  eventId: 101,
  summary: '港口罢工导致交付延迟',
  sourceTitle: '路透社',
  level: 'P2',
  startAt: iso(day(9, 1)),
  expiresAt: iso(day(9, 3)),
  status: 'current',
  ...overrides,
});

const now = day(9, 2, 12);

afterEach(cleanup);

describe('buildGanttLayout 按天对齐', () => {
  it('轴落在日边界：最早日 00:00 到最晚日的次日 00:00', () => {
    const members = [
      member({eventId: 101, startAt: iso(day(9, 1, 18)), expiresAt: iso(day(9, 2, 6))}),
      member({
        alertId: 2,
        eventId: 102,
        startAt: iso(day(9, 4, 12)),
        expiresAt: iso(day(9, 6, 18)),
      }),
    ];

    const layout = buildGanttLayout(members, now, 'full');

    expect(layout.axisStart?.getTime()).toBe(day(9, 1).getTime());
    expect(layout.axisEnd?.getTime()).toBe(day(9, 7).getTime());
    expect(layout.rows.every((row) => row.hasRange)).toBe(true);
    // 轴共 6 天：第一条覆盖 9/1–9/2（2 天），第二条覆盖 9/4–9/6（3 天）
    expect(layout.rows[0].leftPercent).toBe(0);
    expect(layout.rows[0].widthPercent).toBeCloseTo(33.333, 2);
    expect(layout.rows[0].days).toBe(2);
    expect(layout.rows[1].leftPercent).toBeCloseTo(50, 2);
    expect(layout.rows[1].widthPercent).toBeCloseTo(50, 2);
    expect(layout.rows[1].days).toBe(3);
  });

  it('单日事件宽度正好 1 天，不再套用最小百分比', () => {
    const members = [
      member({eventId: 201, startAt: iso(day(9, 1)), expiresAt: iso(day(9, 3))}),
      member({
        alertId: 2,
        eventId: 202,
        startAt: iso(day(9, 2, 9)),
        expiresAt: iso(day(9, 2, 23)),
      }),
    ];

    const layout = buildGanttLayout(members, now, 'full');

    // 轴 9/1–9/4 共 3 天；单日事件占 1/3，起点对齐 9/2 00:00
    expect(layout.axisStart?.getTime()).toBe(day(9, 1).getTime());
    expect(layout.axisEnd?.getTime()).toBe(day(9, 4).getTime());
    expect(layout.rows[1].leftPercent).toBeCloseTo(33.333, 2);
    expect(layout.rows[1].widthPercent).toBeCloseTo(33.333, 2);
    expect(layout.rows[1].days).toBe(1);
  });

  it('缺开始从轴起点画起，缺截止画到轴终点，两端都缺不画条', () => {
    const layout = buildGanttLayout([
      member({eventId: 301, startAt: iso(day(9, 1)), expiresAt: iso(day(9, 5))}),
      member({alertId: 2, eventId: 302, startAt: iso(day(9, 2)), expiresAt: null}),
      member({alertId: 3, eventId: 303, startAt: null, expiresAt: iso(day(9, 4))}),
      member({alertId: 4, eventId: 304, startAt: null, expiresAt: null}),
    ], now, 'full');

    // 轴 9/1–9/6 共 5 天
    const [anchor, openEnded, openStart, empty] = layout.rows;
    expect(anchor.hasRange).toBe(true);
    expect(anchor.days).toBe(5);

    expect(openEnded.leftPercent).toBeCloseTo(20, 2);
    expect(openEnded.leftPercent + openEnded.widthPercent).toBeCloseTo(100, 2);
    expect(openEnded.days).toBe(4);

    expect(openStart.leftPercent).toBe(0);
    expect(openStart.widthPercent).toBeCloseTo(80, 2);
    expect(openStart.days).toBe(4);

    expect(empty.hasRange).toBe(false);
    expect(empty.days).toBe(0);
  });

  it('完全没有时间字段时返回空轴且 hasRange=false', () => {
    const layout = buildGanttLayout([
      member({startAt: null, expiresAt: null}),
      member({alertId: 2, eventId: 102, startAt: null, expiresAt: null}),
    ], now, 'full');

    expect(layout.axisStart).toBeNull();
    expect(layout.axisEnd).toBeNull();
    expect(layout.rows.map((row) => row.hasRange)).toEqual([false, false]);

    render(<EventValidityGantt members={layout.rows.map((row) => row.member)} variant="full" now={now} />);
    expect(screen.getByText('暂无可展示的有效期')).toBeInTheDocument();
    expect(screen.queryAllByTestId('gantt-bar')).toHaveLength(0);
  });
});

describe('buildGanttTicks 每天一格', () => {
  it('每天一个 M/D 刻度，等宽分布', () => {
    const ticks = buildGanttTicks(day(9, 1), day(9, 5));

    expect(ticks.map((tick) => tick.label)).toEqual(['9/1', '9/2', '9/3', '9/4']);
    expect(ticks.map((tick) => tick.percent)).toEqual([0, 25, 50, 75]);
    expect(ticks.every((tick) => tick.isToday !== true)).toBe(true);
  });

  it('只在今天所在列标记 isToday，今天在轴外时一列都不标记', () => {
    const ticks = buildGanttTicks(day(9, 1), day(9, 5), day(9, 3, 15));

    expect(ticks.filter((tick) => tick.isToday === true)).toHaveLength(1);
    expect(ticks[2].isToday).toBe(true);
    expect(ticks[2].label).toBe('9/3');

    const outside = buildGanttTicks(day(9, 1), day(9, 5), day(9, 20));
    expect(outside.some((tick) => tick.isToday === true)).toBe(false);
  });
});

describe('dayColumnWidth 按跨度分档', () => {
  it('六个档位的边界值固定，不随容器变化', () => {
    expect([1, 7, 8, 14, 15, 30, 31, 90, 91, 180, 181, 365].map(dayColumnWidth))
      .toEqual([56, 56, 40, 40, 28, 28, 16, 16, 10, 10, 6, 6]);
  });
});

describe('固定列宽布局', () => {
  it('同一档位内 1 天条与 3 天条列宽相同，3 天条宽度正好是 3 倍', () => {
    const oneDay = member({startAt: iso(day(9, 1)), expiresAt: iso(day(9, 1, 23))});
    const threeDays = member({startAt: iso(day(9, 1)), expiresAt: iso(day(9, 3))});

    // 两个组的轴分别只有 1 天、3 天，落在同一档位（56px/天）。
    expect(dayColumnWidth(1)).toBe(dayColumnWidth(3));

    const {unmount} = render(<EventValidityGantt members={[oneDay]} variant="full" now={now} />);
    expect(screen.getByTestId('gantt-bar').style.width).toBe('56px');
    unmount();

    render(<EventValidityGantt members={[threeDays]} variant="full" now={now} />);
    expect(screen.getByTestId('gantt-bar').style.width).toBe('168px');
  });

  it('时间轴宽度等于 dayCount × 每天宽度，日期列不再拉伸铺满容器', () => {
    render(
      <EventValidityGantt
        members={[member({startAt: iso(day(9, 1)), expiresAt: iso(day(9, 15))})]}
        variant="full"
        now={now}
      />,
    );

    // 轴 9/1–9/16 共 15 天，落 28px 档：15 × 28 = 420。
    const timeline = screen.getByTestId('gantt-timeline');
    expect(timeline.style.width).toBe('420px');
    expect(timeline.className).not.toContain('flex-1');

    const columns = screen.getAllByTestId('gantt-day-column');
    expect(columns).toHaveLength(15);
    expect(new Set(columns.map((column) => column.style.width))).toEqual(new Set(['28px']));
  });
});

describe('日期标签按列宽抽稀', () => {
  const shownOffsets = (dayCount: number, today?: Date): number[] => {
    const ticks = buildGanttTicks(day(9, 1), axisEnd(dayCount), today);
    return ticks
      .filter((tick) => tick.showLabel)
      .map((tick) => Math.round((tick.at.getTime() - day(9, 1).getTime()) / (24 * 60 * 60 * 1000)));
  };

  it('抽稀间隔随每天列宽变化', () => {
    expect([56, 40, 28, 16, 10, 6].map(ganttLabelStep)).toEqual([1, 1, 2, 3, 7, 14]);
  });

  it('40px 每天：10 天全部显示 M/D', () => {
    expect(shownOffsets(10)).toEqual([0, 1, 2, 3, 4, 5, 6, 7, 8, 9]);
  });

  it('28px 每 2 天显示一次', () => {
    expect(shownOffsets(15)).toEqual([0, 2, 4, 6, 8, 10, 12, 14]);
  });

  it('16px 每 3 天显示一次', () => {
    expect(shownOffsets(31)).toEqual([0, 3, 6, 9, 12, 15, 18, 21, 24, 27, 30]);
  });

  it('10px 每 7 天显示一次，末日间距足够时保留', () => {
    const offsets = shownOffsets(91);
    expect(offsets.slice(0, 13)).toEqual([0, 7, 14, 21, 28, 35, 42, 49, 56, 63, 70, 77, 84]);
    expect(offsets.at(-1)).toBe(90);
  });

  it('6px 每 14 天显示一次，末日间距足够时保留', () => {
    const offsets = shownOffsets(181);
    expect(offsets.slice(0, 13)).toEqual([0, 14, 28, 42, 56, 70, 84, 98, 112, 126, 140, 154, 168]);
    expect(offsets.at(-1)).toBe(180);
  });

  it('今天标签始终显示，不受抽稀影响', () => {
    // 9/11 是第 10 天，不落在「每 3 天」的整点上。
    const ticks = buildGanttTicks(day(9, 1), axisEnd(31), day(9, 11));
    const today = ticks.find((tick) => tick.isToday === true);

    expect(today?.label).toBe(labelAtOffset(10));
    expect(today?.showLabel).toBe(true);
  });
});

const members = [
  member({
    alertId: 1,
    eventId: 101,
    summary: '港口罢工导致交付延迟',
    sourceTitle: '路透社',
    startAt: iso(day(9, 1)),
    expiresAt: iso(day(9, 3)),
  }),
  member({
    alertId: 2,
    eventId: 102,
    summary: '仓库积水停运',
    sourceTitle: '地方应急办',
    startAt: iso(day(9, 4)),
    expiresAt: iso(day(9, 4, 20)),
    status: 'expired',
  }),
  member({
    alertId: 3,
    eventId: 103,
    summary: '旧版通报被替代',
    sourceTitle: '气象台',
    startAt: iso(day(9, 5)),
    expiresAt: iso(day(9, 6)),
    status: 'expired',
    superseded: true,
  }),
];

describe('full 索引列与时间条', () => {
  it('索引列只展示序号与信源，不展示摘要', () => {
    render(<EventValidityGantt members={members} variant="full" now={now} />);

    expect(screen.getByRole('group', {name: '事件有效期甘特图'})).toBeInTheDocument();
    expect(screen.getAllByTestId('gantt-bar')).toHaveLength(3);

    const indexes = screen.getAllByTestId('gantt-index');
    expect(indexes).toHaveLength(3);
    expect(indexes[0]).toHaveTextContent('#1');
    expect(indexes[0]).toHaveTextContent('路透社');
    expect(indexes[1]).toHaveTextContent('#2');
    expect(indexes[1]).toHaveTextContent('地方应急办');
    expect(indexes[2]).toHaveTextContent('#3');
    expect(indexes[2]).toHaveTextContent('气象台');

    // 摘要只出现在 tooltip / 事件详情，不在索引列重复
    expect(screen.queryByText('港口罢工导致交付延迟')).not.toBeInTheDocument();
    expect(screen.queryByText('仓库积水停运')).not.toBeInTheDocument();
  });

  it('每条右侧给出整数天数跨度', () => {
    render(<EventValidityGantt members={members} variant="full" now={now} />);

    expect(screen.getAllByTestId('gantt-span').map((span) => span.textContent)).toEqual([
      '3 天',
      '1 天',
      '2 天',
    ]);
  });

  it('不再渲染图例、顶部提示与底部详情框', () => {
    render(<EventValidityGantt members={members} variant="full" now={now} />);

    expect(screen.queryByText('已被替代')).not.toBeInTheDocument();
    expect(screen.queryByText('已过期')).not.toBeInTheDocument();
    expect(screen.queryByText('今天在范围外')).not.toBeInTheDocument();
    expect(screen.queryByTestId('gantt-detail')).not.toBeInTheDocument();
  });

  it('今天在轴内时高亮今天列并画日边界红线，轴外不显示任何提示', () => {
    const {rerender} = render(<EventValidityGantt members={members} variant="full" now={now} />);

    expect(screen.getByText('今天')).toBeInTheDocument();
    expect(screen.getByTestId('gantt-today-column')).toBeInTheDocument();
    expect(screen.getByTestId('gantt-today-line')).toBeInTheDocument();

    rerender(<EventValidityGantt members={members} variant="full" now={day(9, 20)} />);

    expect(screen.queryByText('今天')).not.toBeInTheDocument();
    expect(screen.queryByTestId('gantt-today-column')).not.toBeInTheDocument();
    expect(screen.queryByTestId('gantt-today-line')).not.toBeInTheDocument();
    expect(screen.queryByText('今天在范围外')).not.toBeInTheDocument();
  });
});

describe('full 悬停、键盘与点击', () => {
  it('悬停左侧索引展示 tooltip，悬停时间条不展示', async () => {
    const user = userEvent.setup();
    render(<EventValidityGantt members={members} variant="full" now={now} />);

    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument();

    // 时间条只负责点击进入详情，不再弹 tooltip
    const bars = screen.getAllByTestId('gantt-bar');
    await user.hover(bars[0]);
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument();
    await user.unhover(bars[0]);

    const indexes = screen.getAllByTestId('gantt-index');
    await user.hover(indexes[0]);

    const tooltip = screen.getByRole('tooltip');
    expect(tooltip).toHaveTextContent('港口罢工导致交付延迟');
    expect(tooltip).toHaveTextContent('路透社');
    expect(tooltip).toHaveTextContent('9/1 – 9/3');
    expect(tooltip).toHaveTextContent('有效');

    await user.unhover(indexes[0]);
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument();
  });

  it('键盘聚焦索引同样展示 tooltip', async () => {
    render(<EventValidityGantt members={members} variant="full" now={now} />);

    const indexes = screen.getAllByTestId('gantt-index');
    act(() => indexes[1].focus());
    const tooltip = screen.getByRole('tooltip');
    expect(tooltip).toHaveTextContent('仓库积水停运');
    expect(tooltip).toHaveTextContent('9/4 – 9/4');
    expect(tooltip).toHaveTextContent('已过期');
  });

  it('条与索引列都可点击，aria-label 含序号、信源、起止与状态', async () => {
    const user = userEvent.setup();
    const onSelectEvent = vi.fn();
    render(<EventValidityGantt members={members} variant="full" now={now} onSelectEvent={onSelectEvent} />);

    const bars = screen.getAllByTestId('gantt-bar');
    const label = bars[1].getAttribute('aria-label') ?? '';
    expect(label).toContain('#2');
    expect(label).toContain('地方应急办');
    expect(label).toContain('开始 9/4');
    expect(label).toContain('截止 9/4');
    expect(label).toContain('状态：已过期');

    await user.click(bars[1]);
    expect(onSelectEvent).toHaveBeenCalledWith(102);

    onSelectEvent.mockClear();
    await user.click(screen.getByRole('button', {name: '#3 气象台'}));
    expect(onSelectEvent).toHaveBeenCalledWith(103);
  });
});

describe('mini 兼容', () => {
  it('保留概览条与今天线，不渲染索引列', () => {
    render(<EventValidityGantt members={members} variant="mini" now={now} />);

    expect(screen.getByRole('group', {name: '事件有效期概览，共 3 个事件'})).toBeInTheDocument();
    expect(screen.getAllByTestId('gantt-bar')).toHaveLength(3);
    expect(screen.queryAllByTestId('gantt-index')).toHaveLength(0);
    expect(screen.getByTestId('gantt-today-line')).toBeInTheDocument();
  });
});

describe('formatGanttRange', () => {
  it('两端齐全用 ~ 连接，只有一端时降级为自/至，两端都没有返回 null', () => {
    const start = day(9, 1);
    const end = day(9, 2, 2);

    const both = formatGanttRange(start, end) ?? '';
    expect(both).toContain('~');
    expect(formatGanttRange(start, null)).toMatch(/^自 /);
    expect(formatGanttRange(null, end)).toMatch(/^至 /);
    expect(formatGanttRange(null, null)).toBeNull();
  });
});

describe('riskItemMembers 有效期起点', () => {
  it('单事件卡使用 eventStartAt 作为起点，不再只画截止日一天', () => {
    const item = {
      id: '1',
      companyName: '测试供应商',
      level: 'P2',
      levelName: '高风险',
      riskType: '司法风险',
      eventType: 'judicial',
      summary: '核查摘要',
      aiConfidence: 90,
      updatedTime: '2026-11-17 21:45',
      source: '天眼查',
      status: 'valid',
      eventStartAt: '2026-11-17T13:45:00Z',
      validUntil: '2026-12-17T13:45:00Z',
    } as RiskItem;

    const members = riskItemMembers(item);

    expect(members).toHaveLength(1);
    expect(members[0].startAt).toBe('2026-11-17T13:45:00Z');
    const layout = buildGanttLayout(members, new Date('2026-11-22T00:00:00Z'), 'full');
    expect(layout.rows[0].days).toBe(31);
  });
});
