import React from 'react';
import {impactLabel} from './ImpactCertaintyMatrix';

/**
 * v2 评分链路：事实 → 影响档位 → 确定性上限 → 最终等级。
 *
 * 横向四步，与矩阵同处 hero：步骤名即说明，不再附加描述性小字；不展示任何分值。
 */

export interface ImpactScoreFlowProps {
  detail: Record<string, unknown> | null;
}

function text(value: unknown, fallback = '—'): string {
  return typeof value === 'string' && value.trim() !== '' ? value : fallback;
}

export const ImpactScoreFlow: React.FC<ImpactScoreFlowProps> = ({detail}) => {
  const data = detail ?? {};
  const nodes: Array<{step: string; value: string; current?: boolean}> = [
    {step: '事实', value: text(data.impact_mechanism)},
    {step: '影响', value: impactLabel(data.impact_level), current: true},
    {step: '上限', value: text(data.certainty_ceiling)},
    {step: '等级', value: text(data.final_level, text(data.base_level))},
  ];

  return (
    <section
      data-testid="impact-score-flow"
      aria-label="评分链路"
      className="min-w-0"
    >
      <ol className="flex items-center gap-1">
        {nodes.map((node, index) => (
          <React.Fragment key={node.step}>
            <li className="min-w-0 flex-1">
              <div
                className={`rounded-lg border px-1.5 py-1.5 text-center ${
                  node.current
                    ? 'border-[#007aff]/50 bg-[#007aff]/10 dark:border-blue-400/50 dark:bg-blue-400/10'
                    : 'border-slate-200 bg-[#0a1220]/[0.03] dark:border-slate-700 dark:bg-slate-950/40'
                }`}
              >
                <span className="block text-[10px] font-semibold leading-tight text-slate-500 dark:text-slate-400">
                  {node.step}
                </span>
                <span
                  title={node.value}
                  className="block truncate text-[12px] font-bold leading-snug text-slate-800 dark:text-slate-100"
                >
                  {node.value}
                </span>
              </div>
            </li>
            {index < nodes.length - 1 && (
              <li
                aria-hidden="true"
                className="shrink-0 text-[11px] leading-none text-slate-300 dark:text-slate-600"
              >
                →
              </li>
            )}
          </React.Fragment>
        ))}
      </ol>
    </section>
  );
};
