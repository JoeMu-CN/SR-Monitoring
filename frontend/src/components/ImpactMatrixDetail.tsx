import React from 'react';
import {CERTAINTY_LABELS, impactLabel} from './ImpactCertaintyMatrix';
import {ImpactScoreFlow} from './ImpactScoreFlow';

/** 矩阵选中格与当前轨迹明细的最小展示。 */

export interface ImpactMatrixSelection {
  impact: string;
  certainty: string;
  level: string;
  ceiling: string;
}

export interface ImpactMatrixDetailProps {
  selection: ImpactMatrixSelection | null;
  traceDetail?: Record<string, unknown> | null;
}

const LEVEL_TEXT: Record<string, string> = {
  P1: 'text-red-600 dark:text-red-300',
  P2: 'text-amber-600 dark:text-amber-300',
  P3: 'text-blue-600 dark:text-blue-300',
  P4: 'text-slate-500 dark:text-slate-400',
};

function labelOf(certainty: string): string {
  return CERTAINTY_LABELS[certainty as keyof typeof CERTAINTY_LABELS] ?? certainty;
}

interface StatProps {
  label: string;
  value: string;
  title?: string;
  mono?: boolean;
  className?: string;
}

const Stat: React.FC<StatProps> = ({label, value, title, mono, className = ''}) => (
  <div
    className={`flex min-w-0 flex-col justify-center rounded-lg bg-slate-50 px-3 py-2 dark:bg-slate-900/40 ${className}`}
  >
    <dt className="text-[11px] text-slate-500 dark:text-slate-400">{label}</dt>
    <dd
      title={title}
      className={`mt-0.5 truncate text-[13.5px] font-bold text-[#101d28] dark:text-white ${
        mono ? 'font-mono' : ''
      }`}
    >
      {value}
    </dd>
  </div>
);

export const ImpactMatrixDetail: React.FC<ImpactMatrixDetailProps> = ({
  selection,
  traceDetail,
}) => {
  if (selection === null) return null;
  const detail = traceDetail ?? {};
  // 机制与因子只属于轨迹实际落点的那一格：其它格子只是被点选，挂上同档位机制会失真。
  const matchesTrace =
    detail.impact_level === selection.impact && detail.certainty === selection.certainty;
  const mechanism =
    matchesTrace && typeof detail.impact_mechanism === 'string' ? detail.impact_mechanism : '';
  const factorText =
    matchesTrace && Array.isArray(detail.impact_facts)
      ? detail.impact_facts.filter((item): item is string => typeof item === 'string').join('、')
      : '';
  const forced =
    detail.forced_rule && typeof detail.forced_rule === 'object'
      ? (detail.forced_rule as Record<string, unknown>)
      : null;
  const forcedName = typeof forced?.name === 'string' ? forced.name : '';

  return (
    <section
      data-testid="impact-matrix-detail"
      className="flex min-w-0 flex-col gap-3 rounded-xl border border-slate-200/80 bg-white/80 p-4 shadow-sm dark:border-slate-700/60 dark:bg-slate-800/60"
    >
      <header className="flex items-start justify-between gap-2">
        <b
          aria-label={`最终等级 ${selection.level}`}
          className={`text-[32px] font-black leading-none ${
            LEVEL_TEXT[selection.level] ?? ''
          }`}
        >
          {selection.level}
        </b>
        {matchesTrace && (
          <span className="shrink-0 rounded-full border border-[#007aff]/40 bg-[#007aff]/10 px-2 py-0.5 text-[10.5px] font-bold text-[#007aff] dark:text-blue-300">
            当前轨迹
          </span>
        )}
      </header>

      <dl className="grid flex-1 grid-cols-2 gap-2">
        <Stat label="影响强度" value={impactLabel(selection.impact)} />
        <Stat label="关联确定性" value={labelOf(selection.certainty)} />
        <Stat
          label="确定性上限"
          value={selection.ceiling}
          mono
          className={mechanism === '' ? 'col-span-2' : ''}
        />
        {mechanism !== '' && <Stat label="影响机制" value={mechanism} title={mechanism} />}
      </dl>

      {factorText !== '' && (
        <div className="flex min-w-0 items-baseline gap-2">
          <span className="shrink-0 text-[11px] text-slate-500 dark:text-slate-400">判定因子</span>
          <span
            title={factorText}
            className="min-w-0 flex-1 truncate text-[13px] font-semibold text-[#101d28] dark:text-white"
          >
            {factorText}
          </span>
        </div>
      )}

      {forcedName !== '' && (
        <div className="flex min-w-0 items-baseline gap-2">
          <span className="shrink-0 text-[11px] text-slate-500 dark:text-slate-400">强制规则</span>
          <span
            title={forcedName}
            className="min-w-0 flex-1 truncate text-[13px] font-semibold text-[#101d28] dark:text-white"
          >
            {forcedName}
          </span>
        </div>
      )}

      <div className="mt-auto border-t border-slate-100 pt-3 dark:border-slate-800">
        <ImpactScoreFlow detail={traceDetail ?? null} />
      </div>
    </section>
  );
};
