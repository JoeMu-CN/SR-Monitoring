import React from 'react';
import type {ForcedRuleRead} from '../api';

/**
 * 维度级例外规则只读展示。
 *
 * v2 起全局强制规则层不再接受编辑；例外只由维度策略声明，用于突破
 * 关联确定性上限（例如出口管制命中供应商产品时从 P3 升到 P1）。
 */

export interface DimensionExceptionsProps {
  dimensionName: string;
  rules: ForcedRuleRead[];
}

const LEVEL_CLASS: Record<string, string> = {
  P1: 'bg-red-100 text-red-700 dark:bg-red-950/60 dark:text-red-300',
  P2: 'bg-amber-100 text-amber-700 dark:bg-amber-950/60 dark:text-amber-300',
  P3: 'bg-blue-100 text-[#004782] dark:bg-blue-950/60 dark:text-blue-300',
  P4: 'bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300',
};

export const DimensionExceptions: React.FC<DimensionExceptionsProps> = ({
  dimensionName,
  rules,
}) => (
  <section
    data-testid="rule-engine-forced-rules"
    data-mode="observation"
    className="space-y-2.5"
  >
    <p className="text-[11.5px] text-slate-500 dark:text-slate-400">
      {dimensionName} 的例外规则：命中时突破关联确定性上限，直接按规则等级定级。
    </p>
    {rules.length === 0 ? (
      <p className="text-[12px] text-slate-500 dark:text-slate-400">
        当前维度没有例外规则。
      </p>
    ) : (
      <ul className="space-y-2">
        {rules.map((rule) => (
          <li
            key={rule.name}
            className="rounded-xl border border-slate-200 bg-[#f8fafc] p-3 dark:border-slate-700 dark:bg-slate-950/40"
          >
            <div className="flex flex-wrap items-baseline gap-2">
              <b className="break-all font-mono text-[11.5px] text-[#101d28] dark:text-white">
                {rule.name}
              </b>
              <span
                className={`rounded px-1.5 py-0.5 text-[10px] font-bold ${
                  LEVEL_CLASS[rule.forced_level] ?? LEVEL_CLASS.P4
                }`}
              >
                {rule.forced_level}
              </span>
            </div>
            <p className="mt-1 text-[11.5px] text-slate-600 dark:text-slate-300">
              {rule.reason}
            </p>
            <p className="mt-1 text-[10.5px] text-slate-500 dark:text-slate-400">
              事件类型：{rule.event_types.join(' / ') || '全部'} · 匹配方式：
              {rule.match_types.join(' / ') || '全部'}
            </p>
          </li>
        ))}
      </ul>
    )}
  </section>
);
