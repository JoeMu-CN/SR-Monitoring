import React from 'react';
import {cleanup, render, screen, within} from '@testing-library/react';
import {afterEach, describe, expect, it} from 'vitest';
import type {DimensionInputsRead, DimensionTraceRead} from '../api';
import type {MonitoringDimension} from '../types';
import {RuleEnginePipelineV2} from './RuleEnginePipelineV2';

afterEach(cleanup);

const dimension = (): MonitoringDimension => ({
  id: 'corporate',
  name: '供应商主体',
  icon: 'shield',
  enabled: true,
  ruleId: 'risk-score-v2-corporate',
  severityScores: {},
  associationScores: {},
  impactScores: {critical: 90, high: 70, medium: 50, low: 25},
  certaintyCeilings: {
    entity_exact: 'P1',
    site_district: 'P2',
    site_region: 'P3',
    product_industry: 'P3',
    macro: 'P4',
  },
  thresholds: {p1: 85, p2: 65, p3: 40},
  matchColumns: ['entity'],
  eventTypes: ['judicial'],
  forcedRules: [],
  contentItems: [],
  dataSources: [],
});

const detail = (overrides: Record<string, unknown> = {}): Record<string, unknown> => ({
  engine: 'v2',
  impact: 70,
  impact_level: 'high',
  impact_mechanism: '法律争议',
  impact_facts: ['开庭/法院公告'],
  certainty: 'entity_exact',
  certainty_ceiling: 'P1',
  base_level: 'P2',
  final_level: 'P2',
  forced_rule: null,
  ...overrides,
});

const trace = (overrides: Partial<DimensionTraceRead> = {}): DimensionTraceRead => ({
  available: true,
  event: {
    event_type: 'judicial',
    event_subtype: 'judicial_case',
    severity: 'medium',
    summary: '涉诉开庭',
    confidence: 0.9,
    published_at: '2026-11-18T10:00:00Z',
    source_name: '天眼查企业核查',
  },
  routing: {
    key: 'corporate',
    label: '供应商主体',
    match_columns: ['entity'],
  },
  match: {
    match_type: 'registry_no',
    match_reasons: ['注册编号精确匹配：913302127995394959'],
    match_evidence: [{object_type: 'supplier', supplier_id: 1}],
  },
  score: {
    total: 70,
    level: 'P2',
    detail: detail(),
    level_cap: null,
    forced_rule: null,
  },
  samples: [],
  ...overrides,
});

const inputs: DimensionInputsRead = {
  declared_total: 1,
  declared_linked: 1,
  declared_enabled: 1,
  observed: [],
  has_input: true,
};

function renderPipeline(overrides: {
  traceValue?: DimensionTraceRead | null;
  traceError?: string;
  embedded?: boolean;
} = {}) {
  render(
    <RuleEnginePipelineV2
      dimension={dimension()}
      trace={overrides.traceValue === undefined ? trace() : overrides.traceValue}
      traceError={overrides.traceError ?? ''}
      inputs={inputs}
      inputsError=""
      selectedSampleId={null}
      embedded={overrides.embedded}
    />,
  );
}

describe('RuleEnginePipelineV2', () => {
  it('渲染四段：事实 / 双轴 / 上限与强制 / 最终等级', () => {
    renderPipeline();
    expect(screen.getByTestId('rule-engine-pipeline-stage-facts')).toBeInTheDocument();
    expect(screen.getByTestId('rule-engine-pipeline-stage-dual-axis')).toBeInTheDocument();
    expect(screen.getByTestId('rule-engine-pipeline-stage-caps')).toBeInTheDocument();
    expect(screen.getByTestId('rule-engine-pipeline-stage-level')).toBeInTheDocument();
    expect(screen.getByText('4 阶段')).toBeInTheDocument();
  });

  it('事实段展示信源、路由与匹配命中', () => {
    renderPipeline();
    const facts = screen.getByTestId('rule-engine-pipeline-stage-facts');
    expect(within(facts).getByText('天眼查企业核查')).toBeInTheDocument();
    expect(within(facts).getByText('司法 → 供应商主体')).toBeInTheDocument();
    expect(
      within(screen.getByTestId('rule-engine-pipeline-column-entity')).getByText(
        /主体（命中）/,
      ),
    ).toBeInTheDocument();
  });

  it('双轴段展示 impact、certainty、机制与因子', () => {
    renderPipeline();
    const dual = screen.getByTestId('rule-engine-pipeline-stage-dual-axis');
    expect(within(dual).getByText('70')).toBeInTheDocument();
    expect(within(dual).getByText(/high/)).toBeInTheDocument();
    expect(within(dual).getByText(/主体精确/)).toBeInTheDocument();
    expect(within(dual).getByText(/上限 P1/)).toBeInTheDocument();
    expect(within(dual).getByText('法律争议')).toBeInTheDocument();
    expect(within(dual).getByText('开庭/法院公告')).toBeInTheDocument();
  });

  it('封顶与强制规则命中时展示名称', () => {
    renderPipeline({
      traceValue: trace({
        score: {
          total: 100,
          level: 'P1',
          detail: detail({
            forced_rule: {name: 'sanctions_product_hit'},
            level_cap: 'product_industry_max_p3',
            final_level: 'P1',
          }),
          level_cap: 'product_industry_max_p3',
          forced_rule: {name: 'sanctions_product_hit'},
        },
      }),
    });
    const caps = screen.getByTestId('rule-engine-pipeline-stage-caps');
    expect(within(caps).getByText(/product_industry_max_p3/)).toBeInTheDocument();
    expect(within(caps).getByText(/sanctions_product_hit/)).toBeInTheDocument();
  });

  it('未命中时明确说未命中', () => {
    renderPipeline();
    const caps = screen.getByTestId('rule-engine-pipeline-stage-caps');
    expect(within(caps).getByText('未命中封顶')).toBeInTheDocument();
    expect(within(caps).getByText('未命中强制规则')).toBeInTheDocument();
  });

  it('最终等级段展示等级与影响分', () => {
    renderPipeline();
    const level = screen.getByTestId('rule-engine-pipeline-stage-level');
    expect(within(level).getByText('P2')).toBeInTheDocument();
    expect(within(level).getByText('影响分 70')).toBeInTheDocument();
  });

  it('trace 为空时显示加载中，不渲染阶段', () => {
    renderPipeline({traceValue: null});
    expect(screen.getByTestId('rule-engine-pipeline')).toHaveAttribute(
      'data-available',
      'false',
    );
    expect(screen.getByText('运行轨迹加载中…')).toBeInTheDocument();
    expect(
      screen.queryByTestId('rule-engine-pipeline-stage-facts'),
    ).not.toBeInTheDocument();
  });

  it('traceError 时显示错误', () => {
    renderPipeline({traceError: '接口超时'});
    expect(screen.getByRole('alert')).toHaveTextContent('运行轨迹加载失败：接口超时');
  });

  it('embedded 模式使用运行轨迹标题', () => {
    renderPipeline({embedded: true});
    expect(screen.getByText('运行轨迹')).toBeInTheDocument();
    expect(screen.getByText(/一条信号如何变成/)).toBeInTheDocument();
  });
});
