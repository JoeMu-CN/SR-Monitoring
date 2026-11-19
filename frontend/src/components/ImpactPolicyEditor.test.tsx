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
  impactScores: {critical: 90, high: 70, medium: 50, low: 25},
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
  } as unknown as RuleEngineContextValue;
  render(
    <RuleEngineContext.Provider value={value}>
      <ImpactPolicyEditor />
    </RuleEngineContext.Provider>,
  );
  return {updateDraft};
}

describe('ImpactPolicyEditor', () => {
  it('渲染四档影响分与五档确定性上限', () => {
    renderEditor();
    expect(screen.getAllByRole('spinbutton')).toHaveLength(4);
    expect(screen.getAllByRole('combobox')).toHaveLength(5);
    expect(screen.getByLabelText('critical 影响分')).toHaveValue(90);
    expect(screen.getByLabelText('主体精确上限')).toHaveValue('P1');
  });

  it('修改影响分只更新对应档位', () => {
    const {updateDraft} = renderEditor();
    fireEvent.change(screen.getByLabelText('critical 影响分'), {
      target: {value: '80'},
    });
    expect(updateDraft).toHaveBeenCalledWith({
      impactScores: {critical: 80, high: 70, medium: 50, low: 25},
    });
  });

  it('影响分越界收敛到 0–100', () => {
    const {updateDraft} = renderEditor();
    fireEvent.change(screen.getByLabelText('high 影响分'), {
      target: {value: '180'},
    });
    expect(updateDraft).toHaveBeenCalledWith({
      impactScores: {critical: 90, high: 100, medium: 50, low: 25},
    });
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

  it('观察模式下控件禁用', () => {
    renderEditor('observation');
    expect(screen.getByLabelText('critical 影响分')).toBeDisabled();
    expect(screen.getByLabelText('主体精确上限')).toBeDisabled();
  });
});
