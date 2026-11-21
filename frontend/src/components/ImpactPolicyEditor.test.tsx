import React from 'react';
import {cleanup, fireEvent, render, screen} from '@testing-library/react';
import {afterEach, describe, expect, it, vi} from 'vitest';
import {RuleEngineContext} from './RuleEngineContext';
import type {RuleEngineContextValue, RuleEngineDimensionDraft} from './RuleEngineContext';
import {ImpactPolicyEditor} from './ImpactPolicyEditor';

afterEach(cleanup);

const draft = (): RuleEngineDimensionDraft => ({
  severityScores: {},
  associationScores: {},
  certaintyCeilings: {
    entity_exact: 'P1',
    site_district: 'P2',
    site_region: 'P3',
    product_industry: 'P3',
    macro: 'P4',
  },
  thresholds: {p1: 85, p2: 65, p3: 40},
  matchColumns: [],
  eventTypes: [],
});

function renderEditor(mode: 'config' | 'observation' = 'config') {
  const updateDraft = vi.fn();
  const value = {
    mode,
    role: 'admin',
    draft: draft(),
    updateDraft,
    dimension: {
      impactPolicies: [
        {mechanism: '灾害性天气', band: 'high', factor: '预警颜色 / 灾害现象'},
        {mechanism: '一般天气', band: 'medium', factor: '预警级别'},
      ],
    },
  } as unknown as RuleEngineContextValue;
  render(
    <RuleEngineContext.Provider value={value}>
      <ImpactPolicyEditor />
    </RuleEngineContext.Provider>,
  );
  return {updateDraft};
}

describe('ImpactPolicyEditor', () => {
  it('渲染四档影响强度与五档确定性上限', () => {
    renderEditor();
    // 影响强度只读档位序列，不再提供分值输入
    expect(screen.queryAllByRole('spinbutton')).toHaveLength(0);
    expect(screen.getAllByRole('combobox')).toHaveLength(5);
    expect(screen.getByText('critical')).toBeInTheDocument();
    // 每档代表因子取自该维度真实声明的 impactPolicies，不再硬编码企业/气象文案
    expect(screen.getByText('预警颜色 / 灾害现象')).toBeInTheDocument();
    expect(screen.getByText('预警级别')).toBeInTheDocument();
    // 该维度未声明 critical / low 档机制时显示占位符
    expect(screen.getAllByText('—').length).toBeGreaterThan(0);
    expect(screen.getByLabelText('主体精确上限')).toHaveValue('P1');
  });

  it('修改确定性上限只更新对应档位', () => {
    const {updateDraft} = renderEditor();
    fireEvent.change(screen.getByLabelText('国家 / 币种上限'), {
      target: {value: 'P3'},
    });
    expect(updateDraft).toHaveBeenCalledWith({
      certaintyCeilings: {
        entity_exact: 'P1',
        site_district: 'P2',
        site_region: 'P3',
        product_industry: 'P3',
        macro: 'P3',
      },
    });
  });

  it('观察模式下下拉禁用', () => {
    renderEditor('observation');
    expect(screen.getByLabelText('主体精确上限')).toBeDisabled();
  });
});
