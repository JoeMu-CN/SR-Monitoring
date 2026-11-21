import React, {useState} from 'react';
import {cleanup, fireEvent, render, screen, within} from '@testing-library/react';
import {afterEach, describe, expect, it, vi} from 'vitest';
import type {DimensionTraceSampleRead, ForcedRuleRead, RuleEngineOptions} from '../api';
import type {MonitoringDimension} from '../types';
import {RuleEngineRuleMatrix} from './RuleEngineRuleMatrix';
import type {RuleEngineRuleMatrixProps} from './RuleEngineRuleMatrix';
import {RuleEngineSampleSelector} from './RuleEngineSampleSelector';

afterEach(cleanup);

// —— 夹具：9 个事件类型（覆盖后端 _EVENT_TYPE_LABELS 的常用子集）——
const EVENT_TYPES: RuleEngineOptions['event_types'] = [
  {value: 'weather', label: '天气'},
  {value: 'geological', label: '地质灾害'},
  {value: 'logistics', label: '物流'},
  {value: 'trade_policy', label: '贸易政策'},
  {value: 'geopolitical', label: '地缘政治'},
  {value: 'corporate', label: '企业经营'},
  {value: 'judicial', label: '司法'},
  {value: 'compliance', label: '合规'},
  {value: 'other', label: '其他'},
];

const options = (): RuleEngineOptions => ({
  match_columns: ['entity', 'location', 'product', 'country', 'industry'],
  event_types: EVENT_TYPES.map((item) => ({...item})),
  event_subtypes: [],
});

const sanctionsRule: ForcedRuleRead = {
  name: 'sanctions_geopolitical_entity_hit',
  description: '地缘政治维度主体命中制裁',
  event_types: ['geopolitical'],
  event_subtypes: [],
  match_types: ['registry_no', 'legal_name', 'alias'],
  forced_level: 'P1',
  reason: '供应商主体直接命中制裁事件，强制提升为 P1',
};

const baseDimension = (overrides: Partial<MonitoringDimension>): MonitoringDimension => ({
  id: 'natural',
  name: '自然环境',
  icon: 'landscape',
  enabled: true,
  ruleId: 'natural-v1',
  // v1 分值字段仍随类型存在，但 v2 总表不得再读取它们
  severityScores: {critical: 35, high: 28, medium: 20, low: 10},
  associationScores: {registry_no: 30, legal_name: 25, alias: 18, site_distance: 20, site_text: 16, product: 12},
  thresholds: {p1: 85, p2: 65, p3: 40},
  matchColumns: ['entity', 'location', 'product'],
  eventTypes: ['weather', 'geological', 'logistics'],
  forcedRules: [],
  contentItems: [],
  dataSources: [
    {code: 'nmc-weather', name: '中央气象台', status: 'connected', linked: true, enabled: true, adapterStatus: 'builtin', lastCollectedAt: null, validSignalCount: 12},
    {code: 'usgs', name: 'USGS', status: 'planned', linked: false, enabled: null, adapterStatus: null, lastCollectedAt: null, validSignalCount: null},
  ],
  impactPolicies: [
    {mechanism: '气象灾害', band: 'critical', factor: '台风红色预警'},
    {mechanism: '气象灾害', band: 'high', factor: '暴雨橙色预警'},
    {mechanism: '地质灾害', band: 'high', factor: '滑坡 / 泥石流'},
    {mechanism: '物流中断', band: 'medium', factor: '港口封航'},
  ],
  impactMechanisms: {'气象灾害': 2, '物流中断': 0},
  certaintyCeilings: {entity_exact: 'P1', site_region: 'P3'},
  ...overrides,
});

/** 两个启用维度：自然环境（weather/geological/logistics）与地缘政治（geopolitical/trade_policy）。 */
const naturalDimension = () => baseDimension({});
const geopoliticalDimension = () =>
  baseDimension({
    id: 'geopolitical',
    name: '地缘政治与安全',
    ruleId: 'geopolitical-v1',
    eventTypes: ['geopolitical', 'trade_policy'],
    matchColumns: ['entity', 'location', 'product', 'country', 'industry'],
    forcedRules: [sanctionsRule],
    dataSources: [
      {code: 'ofac-sdn', name: 'OFAC SDN', status: 'connected', linked: true, enabled: true, adapterStatus: 'builtin', lastCollectedAt: null, validSignalCount: 3},
    ],
    impactPolicies: [
      {mechanism: '贸易摩擦', band: 'critical', factor: '全面制裁 / 禁运'},
      {mechanism: '贸易摩擦', band: 'high', factor: '出口管制 / 关税'},
      {mechanism: '地缘冲突', band: 'high', factor: '武装冲突'},
    ],
    impactMechanisms: {'贸易摩擦': 1},
  });

/** 第三个维度：已停用，声明了 corporate/judicial/compliance/other，但不得接管任何事件类型。 */
const disabledPolicyDimension = () =>
  baseDimension({
    id: 'policy',
    name: '政策法规',
    ruleId: 'policy-v1',
    enabled: false,
    eventTypes: ['corporate', 'judicial', 'compliance', 'other'],
    matchColumns: ['entity', 'country', 'industry'],
    dataSources: [],
    impactPolicies: [
      {mechanism: '监管政策', band: 'medium', factor: '行业监管新规'},
      {mechanism: '准入限制', band: 'critical', factor: '许可证吊销'},
    ],
    impactMechanisms: {},
  });

const samples: DimensionTraceSampleRead[] = [
  {id: 11, supplier_id: 1, supplier_name: '沿海科技', level: 'P2', event_summary: '沿岸强台风预警', updated_at: '2026-09-13T08:00:00Z'},
  {id: 12, supplier_id: 2, supplier_name: '北岭实业', level: 'P1', event_summary: '出口管制清单更新', updated_at: '2026-09-12T08:00:00Z'},
];

const defaultProps = (overrides: Partial<RuleEngineRuleMatrixProps> = {}): RuleEngineRuleMatrixProps => ({
  dimensions: [naturalDimension(), geopoliticalDimension()],
  options: options(),
  optionsError: '',
  samples: [],
  activeEventType: null,
  ...overrides,
});

const renderMatrix = (overrides: Partial<RuleEngineRuleMatrixProps> = {}) => {
  const props = defaultProps(overrides);
  return render(<RuleEngineRuleMatrix {...props} />);
};

/** 主表（规则总表）与事件类型归属小表都以 <table> 渲染，主表恒在第一位。 */
const rulesTable = (): HTMLElement => screen.getAllByRole('table')[0];
const eventTypeTable = (): HTMLElement => screen.getAllByRole('table')[1];

const row = (eventType: string) => screen.getByTestId(`rule-matrix-row-${eventType}`);

/**
 * 事件类型数据行 testid 精确匹配：排除同前缀的 `rule-matrix-row-toggle`（展开按钮）与
 * `rule-matrix-row-detail`（行内详情容器，折叠态仍在 DOM），避免前缀碰撞。
 */
const DATA_ROW_TESTID = /^rule-matrix-row-(?!toggle$|detail$).+$/;
const dataRows = () => screen.getAllByTestId(DATA_ROW_TESTID);

/** 行内详情行以 id（`rule-matrix-row-detail-${value}`）标识而非 testid；按事件类型精确定位。 */
const rowDetail = (eventType: string): HTMLElement => {
  const element = document.getElementById(`rule-matrix-row-detail-${eventType}`);
  if (!(element instanceof HTMLElement)) throw new Error(`未找到行内详情：rule-matrix-row-detail-${eventType}`);
  return element;
};

describe('规则总表：按维度列出全部影响机制（v2 双轴口径）', () => {
  it('主表行 = 维度 × 机制 × 档位，维度与机制按 rowspan 合并，命中按机制只出现一次', () => {
    renderMatrix();

    // 7 条机制规则（自然环境 4 + 地缘政治 3），维度与命中汇总都在标题行
    expect(screen.getAllByTestId('rule-matrix-rule-row')).toHaveLength(7);
    expect(screen.getByTestId('rule-matrix-summary')).toHaveTextContent('7 条机制规则 · 2 个维度');

    // 表头：维度 / 机制 / 档位 / 因子 / 命中
    const headers = within(rulesTable()).getAllByRole('columnheader').map((item) => item.textContent);
    expect(headers).toEqual(['维度', '机制', '档位', '因子', '命中']);

    // 维度列：显示维度名 + 该维度规则条数，rowspan 覆盖该维度全部行
    const naturalHeader = screen.getByTestId('rule-matrix-dimension-natural');
    expect(naturalHeader).toHaveAttribute('rowspan', '4');
    expect(within(naturalHeader).getByText('自然环境')).toBeInTheDocument();
    expect(within(naturalHeader).getByText('4 条')).toBeInTheDocument();
    const geopoliticalHeader = screen.getByTestId('rule-matrix-dimension-geopolitical');
    expect(geopoliticalHeader).toHaveAttribute('rowspan', '3');
    expect(within(geopoliticalHeader).getByText('地缘政治与安全')).toBeInTheDocument();
    expect(within(geopoliticalHeader).getByText('3 条')).toBeInTheDocument();

    // 生效状态徽标：启用维度用信息蓝
    expect(screen.getByTestId('rule-matrix-dimension-state-natural')).toHaveTextContent('启用');
    expect(screen.getByTestId('rule-matrix-dimension-state-geopolitical')).toHaveTextContent('启用');

    // 机制列：同一机制只出现一次（rowspan 覆盖它的多条档位行）
    expect(screen.getAllByText('气象灾害')).toHaveLength(1);
    expect(within(rulesTable()).getByText('气象灾害')).toHaveAttribute('rowspan', '2');

    // 命中数：来自 impactMechanisms，按机制只出现一次；未命中显示 0
    const weatherHits = screen.getByTestId('rule-matrix-hit-natural-气象灾害');
    expect(weatherHits).toHaveTextContent('2');
    expect(weatherHits).toHaveAttribute('rowspan', '2');
    expect(screen.getByTestId('rule-matrix-hit-natural-地质灾害')).toHaveTextContent('0');
    expect(screen.getByTestId('rule-matrix-hit-natural-物流中断')).toHaveTextContent('0');
    expect(screen.getByTestId('rule-matrix-hit-geopolitical-贸易摩擦')).toHaveTextContent('1');

    // 档位与因子逐条展开
    expect(within(rulesTable()).getAllByText('critical')).toHaveLength(2);
    expect(within(rulesTable()).getAllByText('high')).toHaveLength(4);
    expect(within(rulesTable()).getByText('台风红色预警')).toBeInTheDocument();
    expect(within(rulesTable()).getByText('港口封航')).toBeInTheDocument();
  });

  it('不再使用 v1 的 severityScores / associationScores / p1_min 字段', () => {
    renderMatrix();

    for (const removed of ['分值摘要', '严重程度分值', '关联类型分值', '分级阈值', '相关强制规则']) {
      expect(screen.queryByRole('columnheader', {name: removed})).not.toBeInTheDocument();
    }
    expect(screen.queryByTestId('rule-matrix-score-summary')).not.toBeInTheDocument();
    expect(screen.queryByTestId('rule-matrix-severity-scores')).not.toBeInTheDocument();
    expect(screen.queryByTestId('rule-matrix-association-scores')).not.toBeInTheDocument();
    expect(screen.queryByText('严重 35·28·20·10')).not.toBeInTheDocument();
    expect(screen.queryByText('关联最高 30')).not.toBeInTheDocument();
    expect(screen.queryByText('≥85')).not.toBeInTheDocument();
  });

  it('启用/停用维度都按各自声明出规则行：第三个维度追加 2 行、不合并进前两个维度', () => {
    renderMatrix({
      dimensions: [naturalDimension(), geopoliticalDimension(), disabledPolicyDimension()],
    });

    expect(screen.getAllByTestId('rule-matrix-rule-row')).toHaveLength(9);
    expect(screen.getByTestId('rule-matrix-summary')).toHaveTextContent('9 条机制规则 · 3 个维度');
    const policyHeader = screen.getByTestId('rule-matrix-dimension-policy');
    expect(policyHeader).toHaveAttribute('rowspan', '2');
    expect(within(policyHeader).getByText('政策法规')).toBeInTheDocument();
    expect(screen.getByTestId('rule-matrix-hit-policy-监管政策')).toHaveTextContent('0');

    // 已停用维度仍列全量规则，但必须带中性灰徽标，不能让读者以为它在生效
    const policyState = screen.getByTestId('rule-matrix-dimension-state-policy');
    expect(policyState).toHaveTextContent('已停用');
    expect(policyState.className).toContain('bg-slate-100');
    expect(policyState.className).not.toContain('red');
    expect(screen.getByTestId('rule-matrix-dimension-state-natural')).toHaveTextContent('启用');
  });

  it('没有维度声明影响机制时给出空态，而不是伪造规则行', () => {
    renderMatrix({
      dimensions: [baseDimension({impactPolicies: [], impactMechanisms: {}})],
    });

    expect(screen.queryAllByTestId('rule-matrix-rule-row')).toHaveLength(0);
    expect(screen.getByTestId('rule-matrix-summary')).toHaveTextContent('0 条机制规则 · 0 个维度');
    expect(within(rulesTable()).getByText('当前没有维度声明影响机制规则。')).toBeInTheDocument();
  });
});

describe('事件类型归属小表（主表下方）', () => {
  it('默认只渲染 5 个接管行，4 个无接管折叠进汇总行', () => {
    renderMatrix();

    expect(within(eventTypeTable()).getAllByRole('columnheader').map((item) => item.textContent)).toEqual([
      '事件类型',
      '接管维度',
      '信源可用性',
      '展开',
    ]);
    expect(screen.getByTestId('rule-matrix-event-type-summary')).toHaveTextContent('9 个事件类型 · 5 个已接管');

    expect(dataRows()).toHaveLength(5);
    for (const eventType of ['corporate', 'judicial', 'compliance', 'other']) {
      expect(screen.queryByTestId(`rule-matrix-row-${eventType}`)).not.toBeInTheDocument();
    }
    const unownedSummary = screen.getByTestId('rule-matrix-unowned-summary');
    expect(unownedSummary).toHaveAttribute('aria-expanded', 'false');
    expect(unownedSummary).toHaveTextContent(
      '另有 4 个事件类型当前无启用维度接管：企业经营、司法、合规、其他',
    );

    expect(within(row('weather')).getByText('自然环境')).toBeInTheDocument();
    expect(within(row('geopolitical')).getByText('地缘政治与安全')).toBeInTheDocument();

    // 展开汇总行后，无接管事件类型渲染数据行并明确标注
    fireEvent.click(within(unownedSummary).getByRole('button'));
    expect(screen.getByTestId('rule-matrix-unowned-summary')).toHaveAttribute('aria-expanded', 'true');
    for (const eventType of ['corporate', 'judicial', 'compliance', 'other']) {
      expect(within(row(eventType)).getByText('当前无启用维度接管')).toBeInTheDocument();
    }
    expect(dataRows()).toHaveLength(9);
  });

  it('已停用维度不接管事件类型：信源列以「—」占位', () => {
    renderMatrix({
      dimensions: [naturalDimension(), geopoliticalDimension(), disabledPolicyDimension()],
    });

    // policy 维度虽然声明了 compliance，但 enabled=false，不得接管；无接管行默认折叠在汇总行内
    const unownedSummary = screen.getByTestId('rule-matrix-unowned-summary');
    expect(screen.queryByTestId('rule-matrix-row-compliance')).not.toBeInTheDocument();
    fireEvent.click(within(unownedSummary).getByRole('button'));

    expect(within(row('compliance')).getByText('当前无启用维度接管')).toBeInTheDocument();
    expect(within(row('compliance')).queryByText('政策法规')).not.toBeInTheDocument();
    expect(within(row('compliance')).getAllByText('—')).toHaveLength(1);
    // 行内详情：启用匹配柱以「—」占位，强制规则为「无」
    const complianceDetail = rowDetail('compliance');
    expect(within(complianceDetail).getAllByText('—')).toHaveLength(1);
    expect(within(complianceDetail).getByText('无')).toBeInTheDocument();
  });

  it('信源可用性列反映接管维度口径：未声明信源 / 声明但均未接入', () => {
    renderMatrix({dimensions: [baseDimension({dataSources: []})]});
    expect(within(row('weather')).getByText('未声明信源')).toBeInTheDocument();
    cleanup();

    renderMatrix({
      dimensions: [
        baseDimension({
          dataSources: [
            {code: 'usgs', name: 'USGS', status: 'planned', linked: false, enabled: null, adapterStatus: null, lastCollectedAt: null, validSignalCount: null},
          ],
        }),
      ],
    });
    expect(within(row('weather')).getByText('无已接入信源')).toBeInTheDocument();
    expect(within(row('weather')).getByText('0/1 已接入')).toBeInTheDocument();
  });

  it('行内详情只保留 v2 仍有效的口径：启用匹配柱与相关强制规则', () => {
    renderMatrix();

    const weatherRow = row('weather');
    // 信源可用性：主文案 mono「N/M 已接入」+ 状态点
    expect(within(weatherRow).getByText('1/2 已接入')).toBeInTheDocument();
    const weatherSignalState = within(weatherRow).getByText('有信号');
    expect(weatherSignalState.querySelector('span[aria-hidden="true"]')).toHaveClass('bg-[#007aff]');

    // 行内详情默认折叠（hidden）不可见；点击该行「展开」后才可见
    expect(rowDetail('weather')).not.toBeVisible();
    fireEvent.click(within(weatherRow).getByTestId('rule-matrix-row-toggle'));
    expect(rowDetail('weather')).toBeVisible();

    const weatherDetail = within(rowDetail('weather'));
    expect(weatherDetail.getByText('启用匹配柱')).toBeInTheDocument();
    expect(weatherDetail.getByText('主体、地点、产品')).toBeInTheDocument();
    expect(weatherDetail.getByText('相关强制规则')).toBeInTheDocument();
    expect(weatherDetail.getByText('无')).toBeInTheDocument();
    // 分值与阈值细节已随 v2 移除
    expect(weatherDetail.queryByTestId('rule-matrix-severity-scores')).toBeNull();
    expect(weatherDetail.queryByTestId('rule-matrix-association-scores')).toBeNull();
    expect(weatherDetail.queryByText('分级阈值')).toBeNull();
    expect(weatherDetail.queryByText('分值明细')).toBeNull();

    // 地缘政治行的行内详情承载相关强制规则
    const geopoliticalRow = row('geopolitical');
    fireEvent.click(within(geopoliticalRow).getByTestId('rule-matrix-row-toggle'));
    expect(rowDetail('geopolitical')).toBeVisible();
    const forcedRuleItem = within(rowDetail('geopolitical')).getByTestId('rule-matrix-forced-sanctions_geopolitical_entity_hit');
    expect(forcedRuleItem).toHaveTextContent('sanctions_geopolitical_entity_hit');
    expect(forcedRuleItem).toHaveTextContent('P1');
    expect(within(geopoliticalRow).getByText('1/1 已接入')).toBeInTheDocument();
  });

  it('事件类型行来自接口选项；规则总表仍来自维度声明（两者数据源独立）', () => {
    renderMatrix({
      options: {
        match_columns: ['entity'],
        event_types: [
          {value: 'weather', label: '天气'},
          {value: 'trade_policy', label: '贸易政策'},
        ],
        event_subtypes: [],
      },
    });

    expect(dataRows()).toHaveLength(2);
    expect(screen.getByTestId('rule-matrix-row-weather')).toBeInTheDocument();
    expect(screen.getByTestId('rule-matrix-row-trade_policy')).toBeInTheDocument();
    expect(screen.queryByTestId('rule-matrix-row-geopolitical')).not.toBeInTheDocument();
    expect(screen.queryByTestId('rule-matrix-unowned-summary')).not.toBeInTheDocument();
    expect(screen.getByTestId('rule-matrix-event-type-summary')).toHaveTextContent('2 个事件类型 · 2 个已接管');
    // 事件类型选项变少不影响按维度声明的规则总表
    expect(screen.getAllByTestId('rule-matrix-rule-row')).toHaveLength(7);
  });
});

describe('样例驱动矩阵高亮（选择器 #17 已迁至证据卡，此处按壳组件接法组合验证）', () => {
  /**
   * 模拟壳组件：样例选择器与矩阵表并排挂载（真实壳中二者分别位于维度证据卡与全局 Tab），
   * 选择样例会重新加载轨迹，再把新的事件类型通过 activeEventType 回传给矩阵。
   */
  const Harness = ({
    onSelect,
    traceBySample,
  }: {
    onSelect: (sampleId: number | null) => void;
    traceBySample: Record<number, string>;
  }) => {
    const [selectedSampleId, setSelectedSampleId] = useState<number | null>(null);
    const activeEventType = selectedSampleId === null ? 'weather' : traceBySample[selectedSampleId] ?? null;
    return (
      <>
        <RuleEngineSampleSelector
          options={options()}
          samples={samples}
          selectedSampleId={selectedSampleId}
          onSelectSample={(sampleId) => {
            onSelect(sampleId);
            setSelectedSampleId(sampleId);
          }}
        />
        <RuleEngineRuleMatrix
          dimensions={[naturalDimension(), geopoliticalDimension()]}
          options={options()}
          optionsError=""
          samples={samples}
          activeEventType={activeEventType}
        />
      </>
    );
  };

  it('切换样例后高亮的事件类型随之变化（行 data-active 与选中态同步）', () => {
    const onSelect = vi.fn();
    render(<Harness onSelect={onSelect} traceBySample={{11: 'weather', 12: 'geopolitical'}} />);

    // 真实样例存在时不出现内置样例兜底
    expect(screen.queryByTestId('rule-matrix-sample-builtin')).not.toBeInTheDocument();
    // 默认「最近一条」样例：天气行高亮
    expect(screen.getByTestId('rule-matrix-sample-latest')).toHaveAttribute('aria-pressed', 'true');
    expect(row('weather')).toHaveAttribute('data-active', 'true');
    expect(within(row('weather')).getByText('当前样例')).toBeInTheDocument();
    expect(row('geopolitical')).toHaveAttribute('data-active', 'false');

    // 切换到第二条真实样例：高亮移动到地缘政治行
    fireEvent.click(screen.getByTestId('rule-matrix-sample-12'));
    expect(onSelect).toHaveBeenCalledWith(12);
    expect(screen.getByTestId('rule-matrix-sample-12')).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByTestId('rule-matrix-sample-latest')).toHaveAttribute('aria-pressed', 'false');
    expect(row('geopolitical')).toHaveAttribute('data-active', 'true');
    expect(within(row('geopolitical')).getByText('当前样例')).toBeInTheDocument();
    expect(row('weather')).toHaveAttribute('data-active', 'false');

    // 切回第一条：高亮回到天气行
    fireEvent.click(screen.getByTestId('rule-matrix-sample-11'));
    expect(onSelect).toHaveBeenLastCalledWith(11);
    expect(row('weather')).toHaveAttribute('data-active', 'true');
    expect(row('geopolitical')).toHaveAttribute('data-active', 'false');

    // 切回「最近一条」：回传 null
    fireEvent.click(screen.getByTestId('rule-matrix-sample-latest'));
    expect(onSelect).toHaveBeenLastCalledWith(null);
  });

  it('无真实样例时使用内置样例事件（沙箱字段结构）兜底并显式标注非真实数据', () => {
    const onSelect = vi.fn();
    render(
      <>
        <RuleEngineSampleSelector options={options()} samples={[]} selectedSampleId={null} onSelectSample={onSelect} />
        <RuleEngineRuleMatrix
          dimensions={[naturalDimension(), geopoliticalDimension()]}
          options={options()}
          optionsError=""
          samples={[]}
          activeEventType={null}
        />
      </>,
    );

    const builtinChip = screen.getByTestId('rule-matrix-sample-builtin');
    expect(builtinChip).toHaveAttribute('aria-pressed', 'true');
    expect(screen.queryByTestId('rule-matrix-sample-latest')).not.toBeInTheDocument();
    // 内置样例的默认事件类型是选项中的第一个（天气），并显式说明非真实数据
    expect(screen.getByText(/非真实数据/)).toBeInTheDocument();
    expect(screen.getByText(/事件类型「天气」/)).toBeInTheDocument();
    expect(row('weather')).toHaveAttribute('data-active', 'true');
    expect(within(row('weather')).getByText('内置样例')).toBeInTheDocument();
    expect(row('geopolitical')).toHaveAttribute('data-active', 'false');

    fireEvent.click(builtinChip);
    expect(onSelect).toHaveBeenCalledWith(null);
  });
});

describe('样例选择器位置契约（#17）', () => {
  it('矩阵卡不再内嵌任何样例选择控件（选择器已迁至证据卡）', () => {
    renderMatrix({samples, activeEventType: 'weather'});

    expect(screen.queryByTestId('rule-matrix-sample-latest')).not.toBeInTheDocument();
    expect(screen.queryByTestId('rule-matrix-sample-11')).not.toBeInTheDocument();
    expect(screen.queryByTestId('rule-matrix-sample-builtin')).not.toBeInTheDocument();
  });
});

describe('窄屏滚动与失败降级', () => {
  it('表格容器在窄屏可横向滚动且只有一层滚动容器（不嵌套）', () => {
    renderMatrix();

    const scroll = screen.getByTestId('rule-engine-rule-matrix-scroll');
    expect(scroll.className).toContain('overflow-x-auto');
    // 滚动容器内部不得再有滚动容器，两张表共用同一个滚动区
    expect(scroll.querySelectorAll('.overflow-x-auto')).toHaveLength(0);
    expect(screen.getByTestId('rule-engine-rule-matrix').querySelectorAll('.overflow-x-auto')).toHaveLength(1);

    // 两张表都固定布局并明确列宽，避免「命中」被挤到最右、左侧列挤成一团
    for (const table of screen.getAllByRole('table')) {
      expect(table.className).toContain('w-full');
      expect(table.className).toContain('table-fixed');
      expect(table.className).not.toContain('min-w-');
    }
    const ruleColumns = Array.from(rulesTable().querySelectorAll('colgroup > col'));
    expect(ruleColumns).toHaveLength(5);
    expect((ruleColumns[0] as HTMLElement).style.width).toBe('18%');
    expect((ruleColumns[4] as HTMLElement).style.width).toBe('9%');
    const eventColumns = Array.from(eventTypeTable().querySelectorAll('colgroup > col'));
    expect(eventColumns).toHaveLength(4);
  });

  it('选项接口失败时降级为可访问错误提示（role=alert），不渲染表格也不崩溃', () => {
    renderMatrix({
      options: {match_columns: [], event_types: [], event_subtypes: []},
      optionsError: 'HTTP 503：规则选项服务不可用',
      samples,
    });

    const alert = screen.getByRole('alert');
    expect(alert).toHaveTextContent('规则总表加载失败');
    expect(alert).toHaveTextContent('HTTP 503');
    expect(screen.queryByRole('table')).not.toBeInTheDocument();
    expect(screen.getByTestId('rule-engine-rule-matrix')).toBeInTheDocument();
    // #17：矩阵降级分支同样不再内嵌样例选择器（选择器已迁至证据卡，矩阵只负责表格本身）
    expect(screen.queryByTestId('rule-matrix-sample-11')).not.toBeInTheDocument();
    expect(screen.queryByTestId('rule-matrix-sample-latest')).not.toBeInTheDocument();
  });
});
