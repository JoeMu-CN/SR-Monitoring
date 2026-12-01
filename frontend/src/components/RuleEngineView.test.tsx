import React from 'react';
import {cleanup, fireEvent, render, screen, within} from '@testing-library/react';
import {MemoryRouter} from 'react-router-dom';
import {afterEach, describe, expect, it, vi} from 'vitest';
import type {MonitoringDimension} from '../types';
import {RuleEngineView} from './RuleEngineView';

afterEach(cleanup);

const dimension = (
  overrides: Partial<MonitoringDimension> = {},
): MonitoringDimension => ({
  id: 'natural',
  name: '自然环境',
  icon: 'landscape',
  enabled: true,
  ruleId: 'risk-score-v2-natural',
  severityScores: {critical: 35, high: 28, medium: 20, low: 10},
  associationScores: {
    registry_no: 30,
    legal_name: 25,
    alias: 18,
    site_distance: 20,
    site_text: 16,
    product: 12,
  },
  thresholds: {p1: 85, p2: 65, p3: 40},
  forcedRules: [],
  contentItems: ['天气与气象预警', '地震与地质灾害'],
  dataSources: [
    {
      code: 'nmc-weather',
      name: '中央气象台',
      status: 'connected',
      linked: true,
      enabled: true,
      adapterStatus: 'builtin',
      lastCollectedAt: null,
      validSignalCount: 12,
    },
    {
      code: 'usgs-earthquake-day',
      name: 'USGS 全天地震速报',
      status: 'connected',
      linked: true,
      enabled: false,
      adapterStatus: 'builtin',
      lastCollectedAt: null,
      validSignalCount: 3,
    },
  ],
  impactPolicies: [
    {mechanism: '灾害性天气', band: 'critical', condition: '预警颜色 = 红色'},
    {mechanism: '灾害性天气', band: 'high', condition: '预警颜色 = 橙色'},
    {mechanism: '一般天气', band: 'medium', condition: '兜底'},
  ],
  ...overrides,
});

const geopolitical = (): MonitoringDimension =>
  dimension({
    id: 'geopolitical',
    name: '地缘政治与安全',
    ruleId: 'risk-score-v2-geopolitical',
    dataSources: [],
    impactPolicies: [
      {mechanism: '准入限制', band: 'critical', condition: '正文含 全面制裁'},
    ],
    forcedRules: [
      {
        name: 'sanctions_geopolitical_entity_hit',
        description: '制裁事件主体命中',
        event_types: ['geopolitical'],
        event_subtypes: ['sanctions'],
        match_types: ['legal_name'],
        forced_level: 'P1',
        reason: '主体受制裁',
      },
    ],
  });

const renderView = (
  dimensions: MonitoringDimension[],
  role: 'viewer' | 'admin' = 'admin',
  onToggleDimension = vi.fn().mockResolvedValue(undefined),
) =>
  render(
    <MemoryRouter>
      <RuleEngineView
        dimensions={dimensions}
        onToggleDimension={onToggleDimension}
        role={role}
      />
    </MemoryRouter>,
  );

describe('规则引擎单页', () => {
  it('admin 首屏同时看到规则矩阵与维度清单，且没有模式切换与 Tab', () => {
    renderView([dimension(), geopolitical()]);

    expect(screen.getByTestId('rule-engine-observation')).toBeInTheDocument();
    expect(screen.queryByTestId('rule-engine-mode-toggle')).not.toBeInTheDocument();
    expect(screen.queryByTestId('rule-engine-config')).not.toBeInTheDocument();
    expect(screen.queryByTestId('rule-engine-tabpanel-global')).not.toBeInTheDocument();

    expect(screen.getByText('监控维度')).toBeInTheDocument();
    expect(screen.getByTestId('rule-engine-dimension-card-natural')).toBeInTheDocument();
    const mechanismTable = screen.getByTestId('impact-mechanism-table');
    expect(mechanismTable).toBeInTheDocument();
    expect(within(mechanismTable).getByRole('columnheader', {name: '机制'})).toBeInTheDocument();
    expect(within(mechanismTable).getByRole('columnheader', {name: '档位'})).toBeInTheDocument();
    expect(within(mechanismTable).getByRole('columnheader', {name: '条件'})).toBeInTheDocument();
    expect(screen.getByRole('heading', {name: '自然环境'})).toBeInTheDocument();
    expect(screen.getByTestId('rule-engine-source-strip')).toHaveTextContent('中央气象台');
    expect(screen.getByTestId('rule-engine-source-link-nmc-weather')).toHaveAttribute(
      'href',
      '/sources?source=nmc-weather',
    );
    expect(screen.getByTestId('rule-engine-source-strip')).toHaveTextContent('已停用');
  });

  it('切换维度后头卡、信源与机制表同步到所选维度', () => {
    renderView([dimension(), geopolitical()]);

    fireEvent.click(screen.getByTestId('rule-engine-dimension-geopolitical'));

    expect(screen.getByTestId('rule-engine-dimension-geopolitical')).toHaveAttribute(
      'aria-pressed',
      'true',
    );
    expect(screen.getByRole('heading', {name: '地缘政治与安全'})).toBeInTheDocument();
    expect(screen.getByTestId('impact-mechanism-table')).toHaveTextContent('全面制裁');
    expect(screen.getByTestId('rule-engine-source-strip')).toHaveTextContent(
      '无已接入信源，当前不会产生提醒',
    );
  });

  it('admin 可切换维度启停，viewer 的开关禁用', () => {
    const onToggle = vi.fn().mockResolvedValue(undefined);
    const {unmount} = renderView([dimension()], 'admin', onToggle);

    fireEvent.click(screen.getByLabelText('自然环境 启用状态'));
    expect(onToggle).toHaveBeenCalledWith('natural');
    unmount();

    renderView([dimension()], 'viewer');
    expect(screen.getByLabelText('自然环境 启用状态')).toBeDisabled();
  });

  it('例外规则只在存在时渲染，空则不占用页面', () => {
    const {unmount} = renderView([dimension()]);
    expect(screen.queryByTestId('rule-engine-forced-rules')).not.toBeInTheDocument();
    unmount();

    renderView([geopolitical()]);
    const exceptions = screen.getByTestId('rule-engine-forced-rules');
    expect(within(exceptions).getByText('sanctions_geopolitical_entity_hit')).toBeInTheDocument();
  });

  it('模型说明默认折叠，展开后仍可读说明层', () => {
    renderView([dimension()]);

    const details = screen.getByTestId('rule-engine-explainers-details');
    expect(details).not.toHaveAttribute('open');
    expect(details).toHaveTextContent('模型说明');
    expect(screen.getByTestId('rule-engine-explainers')).toBeInTheDocument();

    fireEvent.click(within(details).getByText('模型说明'));
    expect(details).toHaveAttribute('open');
  });

  it('无可用维度时给出空态而不是崩溃', () => {
    renderView([]);
    expect(screen.getByText('暂无可用监控维度')).toBeInTheDocument();
  });
});
