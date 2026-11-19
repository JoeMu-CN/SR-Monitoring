import React from 'react';

/**
 * v2 评分链路：事实 → 影响档位 → 确定性上限 → 最终等级。
 *
 * 与 demo 的 4 节点一致；不展示任何分值。
 */

export interface ImpactScoreFlowProps {
  detail: Record<string, unknown> | null;
}

function text(value: unknown, fallback = '—'): string {
  return typeof value === 'string' && value.trim() !== '' ? value : fallback;
}

const NODE_CLASS =
  'flex items-center gap-2 rounded-lg border border-slate-200 bg-[#0a1220]/[0.03] px-2 py-1.5 dark:border-slate-700 dark:bg-slate-950/40';
const CURRENT_CLASS =
  'flex items-center gap-2 rounded-lg border border-[#007aff]/50 bg-[#007aff]/10 px-2 py-1.5 dark:border-blue-400/50 dark:bg-blue-400/10';

export const ImpactScoreFlow: React.FC<ImpactScoreFlowProps> = ({detail}) => {
  const data = detail ?? {};
  const nodes: Array<{label: string; current?: boolean}> = [
    {label: text(data.impact_mechanism, '事件事实')},
    {label: `影响 ${text(data.impact_level)}`, current: true},
    {label: `上限 ${text(data.certainty_ceiling)}`},
    {label: `等级 ${text(data.final_level, text(data.base_level))}`},
  ];

  return (
    <section
      data-testid="impact-score-flow"
      className="rounded-2xl border border-slate-200/80 bg-white/80 p-4 shadow-sm dark:border-slate-700/60 dark:bg-slate-800/60"
    >
      <h2 className="mb-2 font-bold text-[12.5px] text-[#101d28] dark:text-white">
        评分链路
      </h2>
      <div className="space-y-1">
        {nodes.map((node, index) => (
          <React.Fragment key={`${index}-${node.label}`}>
            <div className={node.current ? CURRENT_CLASS : NODE_CLASS}>
              <span
                className={`flex h-4 w-4 shrink-0 items-center justify-center rounded-full text-[9px] font-bold ${
                  node.current
                    ? 'bg-[#007aff] text-white'
                    : 'bg-slate-200 text-slate-600 dark:bg-slate-700 dark:text-slate-300'
                }`}
              >
                {index + 1}
              </span>
              <span className="text-[11.5px] font-semibold text-slate-800 dark:text-slate-100">
                {node.label}
              </span>
            </div>
            {index < nodes.length - 1 && (
              <div className="text-center text-[9px] leading-none text-slate-400 dark:text-slate-600">
                ▼
              </div>
            )}
          </React.Fragment>
        ))}
      </div>
    </section>
  );
};
