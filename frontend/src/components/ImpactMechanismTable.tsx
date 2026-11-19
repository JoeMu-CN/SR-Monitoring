import React from 'react';

/**
 * 影响机制表：机制 → 档位 → 因子。
 *
 * 机制集合由维度策略代码声明，页面只做只读展示；“命中”统计等后端返回后再加。
 */

const MECHANISMS: ReadonlyArray<{mechanism: string; band: string; factor: string}> = [
  {mechanism: '履约能力', band: 'critical', factor: '失信 / 被执行（在执）'},
  {mechanism: '法律争议', band: 'high', factor: '被告 + 合同纠纷'},
  {mechanism: '治理变动', band: 'medium', factor: '法人 / 实控人变更'},
  {mechanism: '监管处罚', band: 'medium', factor: '罚没金额'},
  {mechanism: '一般变更', band: 'low', factor: '其他变更记录'},
];

const BAND_CLASS: Record<string, string> = {
  critical: 'bg-red-500/10 text-red-600 dark:text-red-400',
  high: 'bg-orange-500/10 text-orange-600 dark:text-orange-400',
  medium: 'bg-blue-500/10 text-blue-600 dark:text-blue-400',
  low: 'bg-slate-500/10 text-slate-500 dark:text-slate-400',
};

export const ImpactMechanismTable: React.FC = () => (
  <section
    data-testid="impact-mechanism-table"
    className="rounded-2xl border border-slate-200/80 bg-white/80 p-4 shadow-sm dark:border-slate-700/60 dark:bg-slate-800/60"
  >
    <h2 className="mb-2 font-bold text-[12.5px] text-[#101d28] dark:text-white">
      影响机制表
    </h2>
    <div className="overflow-x-auto">
      <table className="w-full border-collapse text-left">
        <thead>
          <tr>
            <th className="border-b border-slate-200/80 px-1.5 py-1 text-[10px] font-semibold text-slate-500 dark:border-slate-700/60 dark:text-slate-400">
              机制
            </th>
            <th className="border-b border-slate-200/80 px-1.5 py-1 text-[10px] font-semibold text-slate-500 dark:border-slate-700/60 dark:text-slate-400">
              档位
            </th>
            <th className="border-b border-slate-200/80 px-1.5 py-1 text-[10px] font-semibold text-slate-500 dark:border-slate-700/60 dark:text-slate-400">
              因子
            </th>
          </tr>
        </thead>
        <tbody>
          {MECHANISMS.map((row) => (
            <tr key={row.mechanism}>
              <td className="border-b border-slate-100 px-1.5 py-1.5 text-[11px] text-slate-700 dark:border-slate-800 dark:text-slate-200">
                {row.mechanism}
              </td>
              <td className="border-b border-slate-100 px-1.5 py-1.5 dark:border-slate-800">
                <span
                  className={`inline-flex rounded px-1.5 py-0.5 text-[10px] font-bold ${
                    BAND_CLASS[row.band] ?? BAND_CLASS.low
                  }`}
                >
                  {row.band}
                </span>
              </td>
              <td className="border-b border-slate-100 px-1.5 py-1.5 text-[11px] text-slate-500 dark:border-slate-800 dark:text-slate-400">
                {row.factor}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  </section>
);
