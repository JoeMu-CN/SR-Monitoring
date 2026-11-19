import React from 'react';
import {CERTAINTY_LABELS} from './ImpactCertaintyMatrix';

/** 矩阵选中格与当前轨迹明细的最小展示。 */

export interface ImpactMatrixSelection {
  impact: string;
  certainty: string;
  level: string;
  ceiling: string;
  score: number;
}

export interface ImpactMatrixDetailProps {
  selection: ImpactMatrixSelection | null;
  traceDetail?: Record<string, unknown> | null;
}

const LEVEL_TEXT: Record<string, string> = {
  P1: 'text-red-600 dark:text-red-400',
  P2: 'text-orange-600 dark:text-orange-400',
  P3: 'text-blue-600 dark:text-blue-400',
  P4: 'text-slate-500 dark:text-slate-400',
};

function labelOf(certainty: string): string {
  return CERTAINTY_LABELS[certainty as keyof typeof CERTAINTY_LABELS] ?? certainty;
}

export const ImpactMatrixDetail: React.FC<ImpactMatrixDetailProps> = ({
  selection,
  traceDetail,
}) => {
  if (selection === null) return null;
  const detail = traceDetail ?? {};
  const matchesTrace =
    detail.impact_level === selection.impact && detail.certainty === selection.certainty;
  const impactScore = selection.score;
  const mechanism =
    typeof detail.impact_mechanism === 'string' ? detail.impact_mechanism : '';
  const facts = Array.isArray(detail.impact_facts)
    ? detail.impact_facts.filter((item): item is string => typeof item === 'string')
    : [];
  const forced =
    detail.forced_rule !== null && typeof detail.forced_rule === 'object'
      ? (detail.forced_rule as Record<string, unknown>)
      : null;
  const forcedName = typeof forced?.name === 'string' ? forced.name : '';

  return (
    <section
      data-testid="impact-matrix-detail"
      className="rounded-2xl border border-slate-200/80 bg-white/80 p-4 shadow-sm dark:border-slate-700/60 dark:bg-slate-800/60"
    >
      <div className="flex items-baseline gap-2">
        <b
          className={`text-[24px] font-black leading-none ${
            LEVEL_TEXT[selection.level] ?? ''
          }`}
        >
          {selection.level}
        </b>
        <span className="text-[11px] text-slate-500 dark:text-slate-400">
          {selection.impact} × {labelOf(selection.certainty)}
        </span>
      </div>
      <dl className="mt-3 grid grid-cols-[64px_1fr] gap-y-1.5 text-[12px]">
        <dt className="text-slate-500 dark:text-slate-400">影响强度</dt>
        <dd className="font-mono font-bold text-[#101d28] dark:text-white">
          {impactScore ?? '—'}
        </dd>
        <dt className="text-slate-500 dark:text-slate-400">关联确定性</dt>
        <dd className="text-[#101d28] dark:text-white">
          {labelOf(selection.certainty)} · 上限 {selection.ceiling}
        </dd>
        {matchesTrace && mechanism && (
          <>
            <dt className="text-slate-500 dark:text-slate-400">机制</dt>
            <dd className="text-[#101d28] dark:text-white">{mechanism}</dd>
          </>
        )}
        {matchesTrace && facts.length > 0 && (
          <>
            <dt className="text-slate-500 dark:text-slate-400">因子</dt>
            <dd className="text-[#101d28] dark:text-white">{facts.join('、')}</dd>
          </>
        )}
        {forcedName && (
          <>
            <dt className="text-slate-500 dark:text-slate-400">强制</dt>
            <dd className="text-[#101d28] dark:text-white">{forcedName}</dd>
          </>
        )}
      </dl>
    </section>
  );
};
