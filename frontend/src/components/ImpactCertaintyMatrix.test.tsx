import React from 'react';
import {cleanup, fireEvent, render, screen, within} from '@testing-library/react';
import {afterEach, describe, expect, it, vi} from 'vitest';
import {ImpactCertaintyMatrix, resolveLevel} from './ImpactCertaintyMatrix';

afterEach(cleanup);

describe('ImpactCertaintyMatrix', () => {
  it('渲染 5×4 共 20 个格子', () => {
    render(<ImpactCertaintyMatrix />);
    expect(screen.getAllByRole('button')).toHaveLength(20);
  });

  it('行头只显示中文档位，不显示分值', () => {
    render(<ImpactCertaintyMatrix />);
    expect(screen.getByText('严重')).toBeInTheDocument();
    expect(screen.getByText('高')).toBeInTheDocument();
    expect(screen.getByText('中')).toBeInTheDocument();
    expect(screen.getByText('低')).toBeInTheDocument();
    expect(screen.queryByText('critical')).not.toBeInTheDocument();
    expect(screen.queryByText('high')).not.toBeInTheDocument();
    expect(screen.queryByText('90')).not.toBeInTheDocument();
    expect(screen.queryByText('70')).not.toBeInTheDocument();
    expect(screen.queryByText('50')).not.toBeInTheDocument();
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

  it('点击格子回传 impact/certainty/level', () => {
    const onSelect = vi.fn();
    render(<ImpactCertaintyMatrix onSelect={onSelect} />);
    fireEvent.click(screen.getByTestId('impact-cell-high-entity_exact'));
    expect(onSelect).toHaveBeenCalledWith({
      impact: 'high',
      certainty: 'entity_exact',
      level: 'P2',
      ceiling: 'P1',
    });
  });

  it('事件点渲染在对应格子', () => {
    render(
      <ImpactCertaintyMatrix
        points={[{id: 'p1', impact: 'high', certainty: 'entity_exact', label: '涉诉 70'}]}
      />,
    );
    const cell = screen.getByTestId('impact-cell-high-entity_exact');
    expect(within(cell).getByText('涉诉 70')).toBeInTheDocument();
  });

  it('选中态写入 aria-pressed', () => {
    render(<ImpactCertaintyMatrix selected={{impact: 'medium', certainty: 'site_region'}} />);
    expect(screen.getByTestId('impact-cell-medium-site_region')).toHaveAttribute(
      'aria-pressed',
      'true',
    );
    expect(screen.getByTestId('impact-cell-high-site_region')).toHaveAttribute(
      'aria-pressed',
      'false',
    );
  });

  it('自定义确定性上限生效', () => {
    render(<ImpactCertaintyMatrix certaintyCeilings={{macro: 'P3'}} />);
    const cell = screen.getByTestId('impact-cell-critical-macro');
    expect(within(cell).getByText('P3')).toBeInTheDocument();
  });
});
