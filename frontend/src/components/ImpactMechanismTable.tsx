import React from 'react';

/**
 * 影响机制表：机制 → 档位 → 因子 → 命中。
 *
 * 机制集合由维度策略代码声明；命中数来自当前有效提醒的
 * `score_detail.impact_mechanism` 聚合（后端 impact_mechanisms）。
 */

const MECHANISM_META: Record<string, {band: string; factor: string}> = {
  履约能力: {band: 'critical', factor: '失信 / 被执行（在执）'},
  法律争议: {band: 'high', factor: '被告 + 合同纠纷'},
  治理变动: {band: 'medium', factor: '法人 / 实控人变更'},
  监管处罚: {band: 'medium', factor: '罚没金额'},
  一般变更: {band: 'low', factor: '其他变更记录'},
  灾害性天气: {band: 'high', factor: '预警颜色 / 灾害现象'},
  一般天气: {band: 'medium', factor: '预警颜色 / 灾害现象'},
  政策与合规: {band: 'medium', factor: '措施类型关键词'},
  准入限制: {band: 'critical', factor: '制裁 / 出口管制'},
  经营异常: {band: 'high', factor: '停业 / 吊销 / 破产'},
  综合风险: {band: 'medium', factor: '风险总览等级'},
  市场行情: {band: 'medium', factor: '行情 band'},
};

const DEFAULT_MECHANISMS: ReadonlyArray<string> = [
  '履约能力',
  '法律争议',
  '治理变动',
  '监管处罚',
  '一般变更',
];

const BAND_CLASS: Record<string, string> = {
  critical: 'bg-red-500/10 text-red-600 dark:text-red-400',
  high: 'bg-orange-500/10 text-orange-600 dark:text-orange-400',
  medium: 'bg-blue-500/10 text-blue-600 dark:text-blue-400',
  low: 'bg-slate-500/10 text-slate-500 dark:text-slate-400',
};

export interface ImpactMechanismTableProps {
  counts?: Record<string, number>;
}

export const ImpactMechanismTable: React.FC<ImpactMechanismTableProps> = ({
  counts,
}) => {
  const hasCounts = counts !== undefined && Object.keys(counts).length > 0;
  const mechanisms = hasCounts ? Object.keys(counts) : DEFAULT_MECHANISMS;

  return (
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
              {['机制', '档位', '因子', '命中'].map((label) => (
                <th
                  key={label}
                  className="border-b border-slate-200/80 px-1.5 py-1 text-[10px] font-semibold text-slate-500 dark:border-slate-700/60 dark:text-slate-400"
                >
                  {label}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {mechanisms.map((mechanism) => {
              const meta = MECHANISM_META[mechanism] ?? {
                band: 'medium',
                factor: '—',
              };
              return (
                <tr key={mechanism}>
                  <td className="border-b border-slate-100 px-1.5 py-1.5 text-[11px] text-slate-700 dark:border-slate-800 dark:text-slate-200">
                    {mechanism}
                  </td>
                  <td className="border-b border-slate-100 px-1.5 py-1.5 dark:border-slate-800">
                    <span
                      className={`inline-flex rounded px-1.5 py-0.5 text-[10px] font-bold ${
                        BAND_CLASS[meta.band] ?? BAND_CLASS.low
                      }`}
                    >
                      {meta.band}
                    </span>
                  </td>
                  <td className="border-b border-slate-100 px-1.5 py-1.5 text-[11px] text-slate-500 dark:border-slate-800 dark:text-slate-400">
                    {meta.factor}
                  </td>
                  <td className="border-b border-slate-100 px-1.5 py-1.5 text-right font-mono text-[11px] font-bold text-slate-700 dark:border-slate-800 dark:text-slate-200">
                    {hasCounts ? (counts?.[mechanism] ?? 0) : '—'}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </section>
  );
};
