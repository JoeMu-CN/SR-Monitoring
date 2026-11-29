import React from 'react';
import {cleanup, render, screen, within} from '@testing-library/react';
import {afterEach, describe, expect, it} from 'vitest';
import {ImpactCertaintyMatrix, resolveLevel} from './ImpactCertaintyMatrix';

afterEach(cleanup);

describe('ImpactCertaintyMatrix', () => {
  it('渲染 5×4 共 20 个格子，且为静态展示（无按钮）', () => {
    render(<ImpactCertaintyMatrix />);
    expect(screen.getAllByTestId(/^impact-cell-/)).toHaveLength(20);
    expect(screen.queryAllByRole('button')).toHaveLength(0);
  });

  it('标题为规则核心 + 影响强度 × 关联确定性', () => {
    render(<ImpactCertaintyMatrix />);
    expect(screen.getByText('规则核心')).toBeInTheDocument();
    expect(screen.getByText('影响强度 × 关联确定性')).toBeInTheDocument();
  });

  it('行头只显示中文档位，不显示分值或上限', () => {
    render(<ImpactCertaintyMatrix />);
    expect(screen.getByText('严重')).toBeInTheDocument();
    expect(screen.getByText('高')).toBeInTheDocument();
    expect(screen.getByText('中')).toBeInTheDocument();
    expect(screen.getByText('低')).toBeInTheDocument();
    expect(screen.queryByText('critical')).not.toBeInTheDocument();
    expect(screen.queryByText('high')).not.toBeInTheDocument();
    expect(screen.queryByText(/上限 P/)).not.toBeInTheDocument();
    expect(screen.queryByText('90')).not.toBeInTheDocument();
    expect(screen.queryByText('25')).not.toBeInTheDocument();
  });

  it('等级由 impact 与上限取更宽松者', () => {
    expect(resolveLevel('critical', 'P1')).toBe('P1');
    expect(resolveLevel('high', 'P1')).toBe('P2');
    expect(resolveLevel('critical', 'P2')).toBe('P2');
    expect(resolveLevel('critical', 'P3')).toBe('P3');
    expect(resolveLevel('critical', 'P4')).toBe('P4');
    expect(resolveLevel('unknown', 'P2')).toBe('P3');
    expect(resolveLevel('unknown', 'P4')).toBe('P4');
    expect(resolveLevel('high', 'unknown')).toBe('P4');
  });

  it('自定义确定性上限生效', () => {
    render(<ImpactCertaintyMatrix certaintyCeilings={{macro: 'P3'}} />);
    const cell = screen.getByTestId('impact-cell-critical-macro');
    expect(within(cell).getByText('P3')).toBeInTheDocument();
  });
});
