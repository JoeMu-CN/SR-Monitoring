import React from 'react';
import {cleanup, fireEvent, render, screen, within} from '@testing-library/react';
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import {MemoryRouter} from 'react-router-dom';
import {api} from '../api';
import type {MonitoringDimension} from '../types';
import {DEFAULT_ASSOCIATION_SCORES, DEFAULT_SEVERITY_SCORES} from './RuleEngineContext';
import {RuleEngineExplainers} from './RuleEngineExplainers';
import {RuleEngineView} from './RuleEngineView';
import {SignalFilterSection} from './SignalFilterSection';
import {
  LEVEL_CAP_RULES,
  RULE_ENGINE_EXPLAINERS,
  SIGNAL_FILTER_EXPLAINER_COPY,
  TOTAL_SCORE_FORMULA,
} from './ruleEngineExplainerCopy';

const FILTER_CONFIG = {
  high_impact: ['cbam'],
  priority_countries: ['JP'],
  list_sources: ['ofac-sdn'],
  source: 'default' as const,
};

/**
 * 关键词候选池镜像（显式硬编码，不引用生产常量）：
 * 必须与 backend/app/signals/relevance.py 的 `_HIGH_IMPACT_KEYWORDS` 默认值逐项一致。
 * 候选只做配置态「可加入」的可发现性提示，是否已选一律以 API 数组为准。
 */
const EXPECTED_HIGH_IMPACT_CANDIDATES: readonly string[] = [
  '制裁', 'sanction', '出口管制', 'export control', '实体清单', 'entity list', '不可靠实体', '出口管制实体',
  'carbon border', 'cbam', 'due diligence', '尽职调查', 'forced labour', 'forced labor', '强迫劳动', 'uflpa', '涉疆',
  '供应中断', '供应链中断', 'supply disruption', 'supply chain disruption',
  'lpr', '贷款市场报价', '利率调整', '采购经理指数', '采购经理', 'pmi', '货币政策',
  '环评', '环境影响评价', '督察', '排污', '黑名单', '突发环境事件', '专项整治', '涉刑',
  '停产', '停工', '重大事故',
  '重大灾害', '台风', '地震', '洪水', '海啸', '火山',
  '司法', '失信被执行', '刑事立案',
];

/** 国家候选池镜像：约定的主要制造经济体 ISO alpha-2 短名单，GB 为英国官方码。 */
const EXPECTED_COUNTRY_CANDIDATES: readonly string[] = [
  'CN', 'US', 'DE', 'JP', 'KR', 'IN', 'MX', 'VN', 'IT', 'FR', 'GB', 'BR', 'ID', 'TR', 'TH', 'TW',
];

/** 空配置夹具：候选池全部可见，且不得反推为已选。 */
const EMPTY_FILTER_CONFIG = {
  high_impact: [] as string[],
  priority_countries: [] as string[],
  list_sources: [] as string[],
  source: 'default' as const,
};

/**
 * v2 必需的六个说明模块（ID 与标题独立硬编码，不依赖生产数组枚举）。
 * 缺模块、改 ID 或标题漂移都会先在这里失败；生产数组须与本清单互为镜像。
 */
const REQUIRED_EXPLAINERS: ReadonlyArray<{id: string; title: string}> = [
  {id: 'match-columns', title: '匹配柱'},
  {id: 'event-types', title: '事件类型'},
  {id: 'impact-band', title: '影响强度'},
  {id: 'certainty', title: '关联确定性'},
  {id: 'dimension-exceptions', title: '维度例外'},
  {id: 'signal-filter', title: '信号过滤规则'},
];

/** v2 五档确定性上限镜像（独立硬编码，防止文案与后端默认上限漂移）。 */
const REQUIRED_CEILINGS: ReadonlyArray<{id: string; title: string; cap: string}> = [
  {id: 'entity-exact', title: '主体精确', cap: '上限 P1'},
  {id: 'site-district', title: '区县精确', cap: '上限 P2'},
  {id: 'site-region', title: '省市', cap: '上限 P3'},
  {id: 'product-industry', title: '产品 / 行业', cap: '上限 P3'},
  {id: 'macro', title: '国家 / 币种', cap: '上限 P4'},
];

/** v1 五项加法评分的标志性字样：v2 说明层中一项都不许残留。 */
const V1_COPY_MARKERS: readonly string[] = [
  '严重程度分值',
  '关联类型分值',
  '分级阈值',
  '总分 = 严重程度',
  '上限 100 分',
  '85',
  '65',
  '40',
];

/** viewer 壳路径渲染用的最小维度夹具（观察态数据全部由 mock 提供）。 */
const viewerDimension = (): MonitoringDimension => ({
  id: 'natural',
  name: '自然环境',
  icon: 'landscape',
  enabled: true,
  ruleId: 'natural-v1',
  severityScores: {...DEFAULT_SEVERITY_SCORES},
  associationScores: {...DEFAULT_ASSOCIATION_SCORES},
  thresholds: {p1: 85, p2: 65, p3: 40},
  matchColumns: ['entity', 'location', 'product'],
  eventTypes: ['weather'],
  forcedRules: [],
  contentItems: ['地震', '台风'],
  dataSources: [],
  impactPolicies: [
    {mechanism: '气象灾害', band: 'critical', factor: '台风红色预警'},
    {mechanism: '地质灾害', band: 'high', factor: '滑坡 / 泥石流'},
  ],
  impactMechanisms: {'气象灾害': 1},
  certaintyCeilings: {entity_exact: 'P1', site_region: 'P3'},
});

beforeEach(() => {
  vi.spyOn(api.filterConfig, 'get').mockResolvedValue(FILTER_CONFIG);
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  // todo 18 迁移：切换到全局 Tab 会经 writeTabToHash 写 `#global`（history.replaceState）。
  // jsdom 的 location 在同一测试文件内共享，必须复位，避免污染后续用例的初始 Tab。
  window.history.replaceState(null, '', '/');
});

describe('规则引擎配置项语义说明层（v2 双轴口径）', () => {
  it('六个必需说明模块全部渲染：ID/标题独立核对，每卡含定义、例子与当前值', () => {
    render(<RuleEngineExplainers mode="observation" />);

    // 独立清单逐项核验：缺模块/改 ID/改标题都会在此失败，而不是靠生产数组自证
    expect(REQUIRED_EXPLAINERS).toHaveLength(6);
    for (const {id, title} of REQUIRED_EXPLAINERS) {
      const card = screen.getByTestId(`rule-engine-explainer-${id}`);
      expect(within(card).getByText(title)).toBeInTheDocument();
      expect(within(card).getByText(/^例：/)).toBeInTheDocument();
      expect(within(card).getByText(/^当前值：/)).toBeInTheDocument();
    }

    // 生产数组与独立清单互为镜像：既不许缺失，也不许出现计划外的第七项
    const productionPairs = RULE_ENGINE_EXPLAINERS.map((entry) => `${entry.id}:${entry.title}`).sort();
    const requiredPairs = REQUIRED_EXPLAINERS.map((entry) => `${entry.id}:${entry.title}`).sort();
    expect(productionPairs).toEqual(requiredPairs);
  });

  it('说明层不再残留 v1 五项加法评分的分值/阈值字样', () => {
    render(<RuleEngineExplainers mode="observation" />);

    const text = screen.getByTestId('rule-engine-explainers').textContent ?? '';
    for (const marker of V1_COPY_MARKERS) {
      expect(text, `v2 说明层不得再出现 v1 字样「${marker}」`).not.toContain(marker);
    }
  });

  it('影响强度、关联确定性、维度例外三张卡承载 v2 双轴语义', () => {
    render(<RuleEngineExplainers mode="observation" />);

    const impact = screen.getByTestId('rule-engine-explainer-impact-band');
    expect(within(impact).getByText(/失信 \/ 被执行 → critical/)).toBeInTheDocument();
    expect(impact).toHaveTextContent('开庭 / 法院公告 → high');
    expect(impact).toHaveTextContent('critical → high → medium → low');

    const certainty = screen.getByTestId('rule-engine-explainer-certainty');
    expect(certainty).toHaveTextContent('主体精确（上限 P1）');
    expect(certainty).toHaveTextContent('产品 / 行业（上限 P3）');
    expect(certainty).toHaveTextContent('可在配置态调整');

    const exceptions = screen.getByTestId('rule-engine-explainer-dimension-exceptions');
    expect(exceptions).toHaveTextContent('硬上限');
    expect(exceptions).toHaveTextContent('例外只在维度层声明，全局层不接受强制规则');
  });

  it('定档公式为「取更宽松者」，上限卡为五张确定性上限', () => {
    render(<RuleEngineExplainers mode="observation" />);

    const formulaCard = screen.getByTestId('rule-engine-explainer-total-score');
    expect(within(formulaCard).getByText('定档公式')).toBeInTheDocument();
    expect(within(formulaCard).getByText(TOTAL_SCORE_FORMULA.formula)).toBeInTheDocument();
    expect(within(formulaCard).getByText(TOTAL_SCORE_FORMULA.note)).toBeInTheDocument();
    expect(TOTAL_SCORE_FORMULA.formula).toContain('取更宽松者');
    expect(TOTAL_SCORE_FORMULA.parts).toHaveLength(3);

    const formulaItems = within(formulaCard).getAllByRole('listitem').map((item) => item.textContent ?? '');
    expect(formulaItems.some((item) => item.includes('影响档位') && item.includes('critical → P1'))).toBe(true);
    expect(
      formulaItems.some((item) => item.includes('关联确定性上限') && item.includes('主体 P1') && item.includes('国家币种 P4')),
    ).toBe(true);
    expect(formulaItems.some((item) => item.includes('强制规则命中时直接按规则等级定级'))).toBe(true);
    expect(formulaCard).toHaveTextContent('上限只会把等级压低，不会抬高');
    expect(formulaCard).toHaveTextContent('high × 省市 = P3');

    const capsCard = screen.getByTestId('rule-engine-explainer-level-caps');
    expect(within(capsCard).getByText('确定性上限')).toBeInTheDocument();
    expect(LEVEL_CAP_RULES).toHaveLength(5);
    const productionCeilings = LEVEL_CAP_RULES.map((rule) => `${rule.id}:${rule.title}:${rule.cap}`).sort();
    const requiredCeilings = REQUIRED_CEILINGS.map((rule) => `${rule.id}:${rule.title}:${rule.cap}`).sort();
    expect(productionCeilings).toEqual(requiredCeilings);

    for (const {id, title, cap} of REQUIRED_CEILINGS) {
      const card = within(capsCard).getByTestId(`rule-engine-explainer-ceiling-${id}`);
      expect(within(card).getByText(title)).toBeInTheDocument();
      expect(within(card).getByText(cap)).toBeInTheDocument();
      // 每张上限卡都必须给出一句成因说明，不能只有标题与等级
      expect(card.textContent?.length ?? 0).toBeGreaterThan(title.length + cap.length + 4);
    }
    expect(capsCard).toHaveTextContent('强制规则是上限的唯一例外');
  });

  it('匹配柱说明覆盖 currency（结算币种，经济与金融维度，todo 19）', () => {
    render(<RuleEngineExplainers mode="observation" />);

    const card = screen.getByTestId('rule-engine-explainer-match-columns');
    expect(within(card).getByText(/结算币种/)).toBeInTheDocument();
  });

  it('信号过滤文案包含四个要点，viewer 观察态只读可读', async () => {
    expect(SIGNAL_FILTER_EXPLAINER_COPY).toContain('调用大模型之前');
    expect(SIGNAL_FILTER_EXPLAINER_COPY).toContain('放行');
    expect(SIGNAL_FILTER_EXPLAINER_COPY).toContain('过滤');
    expect(SIGNAL_FILTER_EXPLAINER_COPY).toContain('清单类信源');

    render(<SignalFilterSection role="viewer" mode="observation" />);

    const description = await screen.findByText(/调用大模型之前/);
    expect(description).toHaveTextContent('放行');
    expect(description).toHaveTextContent('过滤');
    expect(description).toHaveTextContent('清单类信源');
    expect(screen.getByText('只读查看')).toBeInTheDocument();

    // CJK 窄屏 QA：语义短语/整句由不可断行 span 精确承载，防止拆词与「秒）。」孤行
    expect(description).toHaveClass('text-pretty', 'leading-relaxed');
    const noBreakSpans = Array.from(description.querySelectorAll('span.whitespace-nowrap'));
    expect(noBreakSpans).toHaveLength(5);
    for (const phrase of ['命中高影响关键词或重点关注国家会自动放行；', '国外事件', '当地无任何供应商', '清单类信源', '修改后立即生效（≤60 秒）。']) {
      const span = noBreakSpans.find((node) => (node.textContent ?? '') === phrase);
      expect(span, `短语「${phrase}」应由 whitespace-nowrap span 承载`).toBeDefined();
    }
    expect(screen.queryByRole('textbox')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', {name: '保存规则'})).not.toBeInTheDocument();
  });

  it('无 role 限制：说明层只依赖 mode，两种模式都可读', () => {
    const {rerender} = render(<RuleEngineExplainers mode="observation" />);
    expect(screen.getByTestId('rule-engine-explainers')).toHaveAttribute('data-mode', 'observation');

    rerender(<RuleEngineExplainers mode="config" />);
    expect(screen.getByTestId('rule-engine-explainers')).toHaveAttribute('data-mode', 'config');
    for (const entry of RULE_ENGINE_EXPLAINERS) {
      expect(screen.getByTestId(`rule-engine-explainer-${entry.id}`)).toBeInTheDocument();
    }
    expect(screen.getByText('定档公式')).toBeInTheDocument();
  });

  it('viewer 从 RuleEngineView 切到全局 Tab 后真实只读路径可读说明层（无 role 门控）', async () => {
    vi.spyOn(api, 'dimensionInputs').mockResolvedValue({
      declared_total: 0, declared_linked: 0, declared_enabled: 0, observed: [], has_input: false,
    });
    vi.spyOn(api, 'ruleEngineOptions').mockResolvedValue({
      match_columns: ['entity', 'location', 'product', 'country', 'industry'],
      event_types: [{value: 'weather', label: '天气'}],
      event_subtypes: [],
    });
    vi.spyOn(api, 'dimensionTrace').mockResolvedValue({
      available: false, event: null, routing: null, match: null, score: null, samples: [],
    });
    vi.spyOn(api.globalConfig, 'get').mockResolvedValue({
      source: 'default', enabled: false, effective: {forced_rules: []}, defaults: {forced_rules: []},
      shadowed_by: {}, forced_rules_shadowed_by: [], dropped_dimension_rules: [],
    });

    render(
      <MemoryRouter>
        <RuleEngineView
          dimensions={[viewerDimension()]}
          onToggleDimension={vi.fn()}
          onUpdateDimension={vi.fn()}
          role="viewer"
        />
      </MemoryRouter>,
    );

    // todo 18 迁移：说明层属全局层，已迁入 `rule-engine-tabpanel-global`（默认 hidden）。
    // 按真实用户路径先切「全局规则」Tab，再验证 viewer 只读路径；并断言面板确实被激活，
    // 保证本用例验证的是可见面板而非 jsdom 对 hidden 的容忍。
    fireEvent.click(screen.getByRole('button', {name: '全局规则'}));
    expect(screen.getByTestId('rule-engine-tabpanel-global')).not.toHaveAttribute('hidden');

    const section = await screen.findByTestId('rule-engine-explainers');
    expect(section).toHaveAttribute('data-mode', 'observation');
    // align-T 迁移：embedded 模式去掉自身顶部标题「规则语义说明」，标题改由全局层分节卡
    // summary 承担。断言改为「分节卡存在 + summary 标题正确 + 分节 body 内含说明层内容」。
    const sectionCard = section.closest('details') as HTMLElement;
    expect(sectionCard).not.toBeNull();
    expect(sectionCard.querySelector('summary') as HTMLElement).toHaveTextContent('规则语义说明');
    expect(screen.getByTestId('rule-engine-global-layer')).toContainElement(section);

    // 六个 v2 模块与定档公式/五档上限在 viewer 真实壳路径全部可读
    for (const {id, title} of REQUIRED_EXPLAINERS) {
      const card = within(section).getByTestId(`rule-engine-explainer-${id}`);
      expect(within(card).getByText(title)).toBeInTheDocument();
      expect(within(card).getByText(/^例：/)).toBeInTheDocument();
      expect(within(card).getByText(/^当前值：/)).toBeInTheDocument();
    }
    expect(within(section).getByTestId('rule-engine-explainer-total-score')).toBeInTheDocument();
    expect(within(section).getByTestId('rule-engine-explainer-level-caps')).toBeInTheDocument();
    expect(within(section).getByText('定档公式')).toBeInTheDocument();
    expect(within(section).getAllByTestId(/^rule-engine-explainer-ceiling-/)).toHaveLength(5);

    // viewer 无法进入配置态：切换按钮禁用，点击后说明层仍可读且不残留写控件
    const toggle = screen.getByTestId('rule-engine-mode-toggle');
    expect(toggle).toBeDisabled();
    fireEvent.click(toggle);
    expect(screen.getByTestId('rule-engine-explainers')).toBeInTheDocument();
    expect(screen.queryByTestId('rule-engine-config')).not.toBeInTheDocument();
    expect(screen.queryByRole('textbox')).not.toBeInTheDocument();
  });

  it('过滤配置为空或缺省时，说明文案仍给出默认语义（malformed_input）', async () => {
    vi.mocked(api.filterConfig.get).mockResolvedValue({
      high_impact: [], priority_countries: [], list_sources: [], source: 'default',
    });
    render(<SignalFilterSection role="admin" mode="observation" />);

    const description = await screen.findByText(/调用大模型之前/);
    expect(description).toHaveTextContent('清单类信源');
    expect(screen.queryByRole('textbox')).not.toBeInTheDocument();
  });

  it('过滤配置接口失败时说明仍渲染，不崩溃也不伪装成功（failure）', async () => {
    vi.mocked(api.filterConfig.get).mockRejectedValue(new Error('过滤配置服务不可用'));
    render(<SignalFilterSection role="viewer" mode="observation" />);

    expect(await screen.findByText(/调用大模型之前/)).toBeInTheDocument();
    expect(screen.queryByRole('textbox')).not.toBeInTheDocument();

    // 未知状态不得伪装成默认/空配置：以 role=alert 说明，且不出现「默认规则」徽标与空值占位
    expect(screen.getByRole('alert')).toHaveTextContent(/过滤配置加载失败/);
    expect(screen.queryByText('默认规则')).not.toBeInTheDocument();
    expect(screen.queryByText('暂无')).not.toBeInTheDocument();
    expect(screen.queryByText('已加入')).not.toBeInTheDocument();
  });

  it('配置态加载失败：保留说明与告警，不渲染默认徽标、空值与保存/重置控件', async () => {
    vi.mocked(api.filterConfig.get).mockRejectedValue(new Error('过滤配置服务不可用'));
    render(<SignalFilterSection role="admin" mode="config" />);

    expect(await screen.findByText(/调用大模型之前/)).toBeInTheDocument();
    expect(screen.getByRole('alert')).toHaveTextContent(/过滤配置加载失败/);
    expect(screen.queryByText('默认规则')).not.toBeInTheDocument();
    expect(screen.queryByText('暂无已加入值')).not.toBeInTheDocument();
    expect(screen.queryByText('可加入')).not.toBeInTheDocument();
    expect(screen.queryByRole('textbox')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', {name: '保存规则'})).not.toBeInTheDocument();
    expect(screen.queryByRole('button', {name: '重置默认'})).not.toBeInTheDocument();
  });
});

describe('信号过滤规则分态展示与候选池交互（观察/配置）', () => {
  it('观察态只显示 API 已选值，不出现候选、输入与保存/重置控件', async () => {
    render(<SignalFilterSection role="viewer" mode="observation" />);

    const keywords = await screen.findByRole('group', {name: '高影响关键词'});
    expect(within(keywords).getByText('cbam')).toBeInTheDocument();
    expect(within(keywords).queryByText('制裁')).not.toBeInTheDocument();
    expect(within(keywords).queryByText('已加入')).not.toBeInTheDocument();
    expect(within(keywords).queryByText('可加入')).not.toBeInTheDocument();
    expect(within(keywords).queryByRole('button')).not.toBeInTheDocument();
    expect(within(keywords).queryByRole('textbox')).not.toBeInTheDocument();

    const countries = screen.getByRole('group', {name: /重点关注国家/});
    expect(within(countries).getByText('JP')).toBeInTheDocument();
    expect(within(countries).queryByText('US')).not.toBeInTheDocument();

    expect(screen.queryByRole('button', {name: '保存规则'})).not.toBeInTheDocument();
    expect(screen.queryByRole('button', {name: '重置默认'})).not.toBeInTheDocument();
  });

  it('观察态已选芯片使用信息蓝高亮样式且深色模式同步', async () => {
    render(<SignalFilterSection role="viewer" mode="observation" />);

    const chip = await screen.findByText('cbam');
    expect(chip.className).toContain('bg-blue-50');
    expect(chip.className).toContain('text-blue-700');
    expect(chip.className).toContain('font-bold');
    expect(chip.className).toContain('dark:bg-blue-950/40');
    expect(chip.className).toContain('dark:text-blue-300');
  });

  it('配置态分隔「已加入」与「可加入」：候选一键加入、移除后退回候选组，自由输入保留', async () => {
    render(<SignalFilterSection role="admin" mode="config" />);

    const keywords = await screen.findByRole('group', {name: '高影响关键词'});
    const selected = within(keywords).getByTestId('signal-filter-keywords-selected');
    const candidates = within(keywords).getByTestId('signal-filter-keywords-candidates');

    expect(within(selected).getByText('已加入')).toBeInTheDocument();
    expect(within(selected).getByText('cbam')).toBeInTheDocument();
    expect(within(candidates).getByText('可加入')).toBeInTheDocument();
    expect(within(candidates).queryByRole('button', {name: '加入 cbam'})).not.toBeInTheDocument();

    // 输入框与添加按钮的可访问名称按字段标题区分，两字段互不重复
    expect(within(keywords).getByRole('textbox', {name: '输入高影响关键词'})).toBeInTheDocument();
    expect(within(keywords).getByRole('button', {name: '添加高影响关键词'})).toBeInTheDocument();
    const countries = screen.getByRole('group', {name: /重点关注国家/});
    expect(within(countries).getByRole('textbox', {name: '输入重点关注国家（ISO 两字母码）'})).toBeInTheDocument();
    expect(within(countries).getByRole('button', {name: '添加重点关注国家（ISO 两字母码）'})).toBeInTheDocument();

    // 一键加入候选：进入已加入组并从候选组消失
    fireEvent.click(within(candidates).getByRole('button', {name: '加入 台风'}));
    expect(within(selected).getByText('台风')).toBeInTheDocument();
    expect(within(candidates).queryByRole('button', {name: '加入 台风'})).not.toBeInTheDocument();

    // 移除预置已选值：退回候选组
    fireEvent.click(within(selected).getByRole('button', {name: '删除 cbam'}));
    expect(within(selected).queryByText('cbam')).not.toBeInTheDocument();
    expect(within(candidates).getByRole('button', {name: '加入 cbam'})).toBeInTheDocument();

    // 自由输入保留：逗号分隔的多值与回车提交
    const input = within(keywords).getByRole('textbox');
    fireEvent.change(input, {target: {value: '港口管制, 罢工'}});
    fireEvent.keyDown(input, {key: 'Enter'});
    expect(within(selected).getByText('港口管制')).toBeInTheDocument();
    expect(within(selected).getByText('罢工')).toBeInTheDocument();
    expect(input).toHaveValue('');
  });

  it('配置态保留不在候选池中的自定义已选值，移除后不进入候选组', async () => {
    vi.mocked(api.filterConfig.get).mockResolvedValue({
      high_impact: ['cbam', '自定义关键词'], priority_countries: ['JP'], list_sources: [], source: 'configured',
    });
    render(<SignalFilterSection role="admin" mode="config" />);

    const keywords = await screen.findByRole('group', {name: '高影响关键词'});
    const selected = within(keywords).getByTestId('signal-filter-keywords-selected');
    const candidates = within(keywords).getByTestId('signal-filter-keywords-candidates');

    expect(within(selected).getByText('自定义关键词')).toBeInTheDocument();
    expect(within(candidates).queryByRole('button', {name: '加入 自定义关键词'})).not.toBeInTheDocument();

    fireEvent.click(within(selected).getByRole('button', {name: '删除 自定义关键词'}));
    expect(within(selected).queryByText('自定义关键词')).not.toBeInTheDocument();
    expect(within(candidates).queryByRole('button', {name: '加入 自定义关键词'})).not.toBeInTheDocument();
  });

  it('候选池与后端默认关键词池逐项一致，空已选时全部为可加入而非已加入', async () => {
    vi.mocked(api.filterConfig.get).mockResolvedValue(EMPTY_FILTER_CONFIG);
    render(<SignalFilterSection role="admin" mode="config" />);

    const keywords = await screen.findByRole('group', {name: '高影响关键词'});
    const keywordCandidates = within(keywords).getByTestId('signal-filter-keywords-candidates');
    expect(within(keywordCandidates).getAllByRole('button')).toHaveLength(EXPECTED_HIGH_IMPACT_CANDIDATES.length);
    for (const keyword of EXPECTED_HIGH_IMPACT_CANDIDATES) {
      expect(within(keywordCandidates).getByRole('button', {name: `加入 ${keyword}`})).toBeInTheDocument();
    }
    expect(within(keywords).getByText('暂无已加入值')).toBeInTheDocument();

    const countries = screen.getByRole('group', {name: /重点关注国家/});
    const countryCandidates = within(countries).getByTestId('signal-filter-countries-candidates');
    expect(within(countryCandidates).getAllByRole('button')).toHaveLength(EXPECTED_COUNTRY_CANDIDATES.length);
    for (const code of EXPECTED_COUNTRY_CANDIDATES) {
      expect(within(countryCandidates).getByRole('button', {name: `加入 ${code}`})).toBeInTheDocument();
    }
  });

  it('国家自由输入统一大写并大小写不敏感去重，已加入候选从候选组消失', async () => {
    render(<SignalFilterSection role="admin" mode="config" />);

    const countries = await screen.findByRole('group', {name: /重点关注国家/});
    const selected = within(countries).getByTestId('signal-filter-countries-selected');
    const candidates = within(countries).getByTestId('signal-filter-countries-candidates');
    const input = within(countries).getByRole('textbox');

    fireEvent.change(input, {target: {value: 'de'}});
    fireEvent.keyDown(input, {key: 'Enter'});
    expect(within(selected).getByText('DE')).toBeInTheDocument();
    expect(within(candidates).queryByRole('button', {name: '加入 DE'})).not.toBeInTheDocument();

    fireEvent.change(input, {target: {value: 'De'}});
    fireEvent.keyDown(input, {key: 'Enter'});
    expect(within(selected).getAllByText('DE')).toHaveLength(1);
  });

  it('候选已全部加入时显示简洁空态文案', async () => {
    vi.mocked(api.filterConfig.get).mockResolvedValue({
      high_impact: [...EXPECTED_HIGH_IMPACT_CANDIDATES],
      priority_countries: [...EXPECTED_COUNTRY_CANDIDATES],
      list_sources: [],
      source: 'configured',
    });
    render(<SignalFilterSection role="admin" mode="config" />);

    const keywords = await screen.findByRole('group', {name: '高影响关键词'});
    expect(within(keywords).getByText('候选已全部加入')).toBeInTheDocument();
    const countries = screen.getByRole('group', {name: /重点关注国家/});
    expect(within(countries).getByText('候选已全部加入')).toBeInTheDocument();
  });
});
