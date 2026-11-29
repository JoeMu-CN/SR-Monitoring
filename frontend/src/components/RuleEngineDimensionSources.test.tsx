import React from 'react';
import {cleanup, fireEvent, render, screen, within} from '@testing-library/react';
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import {MemoryRouter} from 'react-router-dom';
import {
  api,
  DimensionTraceRead,
  GlobalScoringConfigRead,
  RuleEngineOptions,
} from '../api';
import type {MonitoringDimension} from '../types';
import {RuleEngineDimensionSources} from './RuleEngineDimensionSources';
import {RuleEngineView} from './RuleEngineView';

/**
 * 引用信息源只回答「这个维度由哪些信源供数」：信源名 + 启停状态 + 信号深链。
 * 采集量、最近采集时间、近 30 天输入健康度属于信息源控制台，不在规则页面展示。
 */

type DimensionSourceFixture = MonitoringDimension['dataSources'][number];

const nmcSource: DimensionSourceFixture = {
  code: 'nmc-weather', name: '中央气象台', status: 'connected', linked: true, enabled: true,
  adapterStatus: 'builtin', lastCollectedAt: '2026-09-01T08:00:00Z', validSignalCount: 12,
};
const usgsSource: DimensionSourceFixture = {
  code: 'usgs-earthquake', name: 'USGS 地震', status: 'planned', linked: true, enabled: false,
  adapterStatus: 'builtin', lastCollectedAt: '2026-08-20T08:00:00Z', validSignalCount: 3,
};
const cencSource: DimensionSourceFixture = {
  code: 'cenc-earthquake', name: '中国地震台网', status: 'planned', linked: false, enabled: null,
  adapterStatus: null, lastCollectedAt: null, validSignalCount: null,
};

const makeDimension = (overrides: Partial<MonitoringDimension> = {}): MonitoringDimension => ({
  id: 'natural',
  name: '自然环境',
  icon: 'landscape',
  enabled: true,
  ruleId: 'natural-v1',
  severityScores: {critical: 35, high: 28, medium: 20, low: 10},
  associationScores: {registry_no: 30, legal_name: 25, alias: 25, site_distance: 20, site_text: 20, product: 12},
  thresholds: {p1: 85, p2: 65, p3: 40},
  matchColumns: ['entity', 'location', 'product'],
  eventTypes: ['weather', 'geological'],
  forcedRules: [],
  contentItems: ['地震', '台风'],
  dataSources: [],
  ...overrides,
});

const renderSources = (dimension: MonitoringDimension) =>
  render(
    <MemoryRouter>
      <RuleEngineDimensionSources dimension={dimension} />
    </MemoryRouter>,
  );

const optionsMock = (): RuleEngineOptions => ({
  match_columns: ['entity', 'location', 'product', 'country', 'industry'],
  event_types: [
    {value: 'weather', label: '天气'},
    {value: 'geological', label: '地质灾害'},
  ],
  event_subtypes: [],
});

const emptyTrace = (): DimensionTraceRead => ({
  available: false, event: null, routing: null, match: null, score: null, samples: [],
});

const globalConfigDefault = (): GlobalScoringConfigRead => ({
  source: 'default',
  enabled: false,
  effective: {forced_rules: []},
  defaults: {forced_rules: []},
  shadowed_by: {},
  forced_rules_shadowed_by: [],
  dropped_dimension_rules: [],
});

beforeEach(() => {
  vi.spyOn(api, 'dimensionInputs').mockResolvedValue({
    declared_total: 0, declared_linked: 1, declared_enabled: 1, observed: [], has_input: false,
  });
  vi.spyOn(api, 'ruleEngineOptions').mockResolvedValue(optionsMock());
  vi.spyOn(api, 'dimensionTrace').mockResolvedValue(emptyTrace());
  vi.spyOn(api.globalConfig, 'get').mockResolvedValue(globalConfigDefault());
  vi.spyOn(api.filterConfig, 'get').mockResolvedValue({
    high_impact: [], priority_countries: [], list_sources: [], source: 'default',
  });
});

afterEach(cleanup);

describe('引用信息源：只保留信源分类与启停状态', () => {
  it('未接入信源不出现；零接入维度显著标注', () => {
    renderSources(makeDimension({dataSources: [cencSource]}));

    expect(screen.queryByText('中国地震台网')).not.toBeInTheDocument();
    expect(screen.getByText('无已接入信源，当前不会产生提醒')).toBeInTheDocument();
  });

  it('已接入项按真实状态渲染，未接入项隐藏', () => {
    const dim = makeDimension({dataSources: [nmcSource, usgsSource, cencSource]});
    renderSources(dim);

    const nmcRow = screen.getByText('中央气象台').closest('div') as HTMLElement;
    const usgsRow = screen.getByText('USGS 地震').closest('div') as HTMLElement;
    expect(within(nmcRow).getByText('已启用')).toBeInTheDocument();
    expect(within(usgsRow).getByText('已停用')).toBeInTheDocument();

    expect(screen.queryByText('中国地震台网')).not.toBeInTheDocument();
    expect(screen.queryByText('无已接入信源，当前不会产生提醒')).not.toBeInTheDocument();
  });

  it('不再展示采集量、最近采集时间与输入健康度', () => {
    renderSources(makeDimension({dataSources: [nmcSource]}));

    expect(screen.queryByText(/12 条/)).not.toBeInTheDocument();
    expect(screen.queryByText(/近 30 天输入/)).not.toBeInTheDocument();
    expect(screen.queryByTestId('rule-engine-input-health')).not.toBeInTheDocument();
    expect(screen.queryByTitle('最近采集时间')).not.toBeInTheDocument();
  });

  it('只读：信源名为纯文本，无任何链接与写控件', () => {
    renderSources(makeDimension({dataSources: [nmcSource, cencSource]}));

    expect(screen.queryByRole('button')).not.toBeInTheDocument();
    expect(screen.queryByRole('textbox')).not.toBeInTheDocument();
    expect(screen.queryByRole('checkbox')).not.toBeInTheDocument();
    expect(screen.queryByRole('link')).not.toBeInTheDocument();
    expect(screen.getByText('中央气象台').tagName).toBe('SPAN');
  });
});

describe('规则页与真实事件解耦（壳层）', () => {
  it('观察态与配置态都渲染信源分类，且不再出现样例事件、运行轨迹、命中统计', () => {
    const dim = makeDimension({
      contentItems: ['地震', '台风', '海啸', '火山'],
      dataSources: [nmcSource],
      impactPolicies: [{mechanism: '灾害性天气', band: 'critical', factor: '红色预警'}],
    });
    render(
      <MemoryRouter>
        <RuleEngineView
          dimensions={[dim]}
          onToggleDimension={vi.fn()}
          onUpdateDimension={vi.fn()}
          role="admin"
        />
      </MemoryRouter>,
    );

    // 规则核心与维度双模块都在
    expect(screen.getByTestId('impact-certainty-matrix')).toBeInTheDocument();
    expect(screen.getByText('规则核心')).toBeInTheDocument();
    expect(screen.getByTestId('impact-mechanism-table')).toBeInTheDocument();
    expect(screen.getByTestId('rule-engine-source-strip')).toBeInTheDocument();
    expect(within(screen.getByTestId('rule-engine-source-strip')).getByText('中央气象台')).toBeInTheDocument();

    // 与真实事件耦合的区块全部消失
    expect(screen.queryByText(/样例事件/)).not.toBeInTheDocument();
    expect(screen.queryByText('运行轨迹')).not.toBeInTheDocument();
    expect(screen.queryByText(/条有效提醒/)).not.toBeInTheDocument();
    expect(screen.queryByRole('columnheader', {name: '命中'})).not.toBeInTheDocument();

    // 维度 chips 的悬浮清单保留
    expect(screen.getByTestId('rule-engine-dimension-natural')).toHaveAttribute(
      'title',
      '地震 · 台风 · 海啸 · 火山',
    );

    fireEvent.click(screen.getByTestId('rule-engine-mode-toggle'));
    expect(screen.getByTestId('rule-engine-config')).toBeInTheDocument();
    expect(screen.getAllByText('引用信息源').length).toBeGreaterThan(0);
    expect(screen.queryByText('运行轨迹')).not.toBeInTheDocument();
  });
});
