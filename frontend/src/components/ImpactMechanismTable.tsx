import React from 'react';
import {impactLabel} from './ImpactCertaintyMatrix';

/**
 * 影响机制表：机制 → 档位 → 因子 → 命中。
 *
 * 行数据来自维度声明的完整机制表（`impactPolicies`），命中数来自当前有效提醒按
 * `score_detail.impact_mechanism` 的聚合（后端 `impact_mechanisms`）。命中数按机制
 * 分组只出现一次，并以该维度有效提醒总数为分母给出比例条。
 */

const BAND_CLASS: Record<string, string> = {
  critical: 'bg-red-50 text-red-600 dark:bg-red-950/40 dark:text-red-300',
  high: 'bg-amber-50 text-amber-700 dark:bg-amber-950/40 dark:text-amber-300',
  medium: 'bg-blue-50 text-blue-700 dark:bg-blue-950/40 dark:text-blue-300',
  low: 'bg-slate-100 text-slate-500 dark:bg-slate-800 dark:text-slate-400',
};

export interface ImpactPolicyRow {
  mechanism: string;
  band: string;
  factor: string;
}

export interface ImpactMechanismTableProps {
  /** 该维度声明的完整影响机制表 */
  policies?: ImpactPolicyRow[];
  /** 按机制聚合的当前命中数 */
  counts?: Record<string, number>;
  /** 该维度当前有效提醒总数（命中比例条的分母） */
  totalAlerts?: number;
}

export const ImpactMechanismTable: React.FC<ImpactMechanismTableProps> = ({
  policies,
  counts,
  totalAlerts,
}) => {
  const rows: ImpactPolicyRow[] = React.useMemo(() => {
    // 维度声明是唯一事实来源；没有声明时只保留真实命中，绝不用其它维度的机制兜底，
    // 避免切换维度后看到一张属于企业维度的表。
    const declared = (policies ?? []).map((row) => ({...row}));
    const known = new Set(declared.map((row) => row.mechanism));
    const extra = Object.keys(counts ?? {})
      .filter((mechanism) => !known.has(mechanism))
      .map((mechanism) => ({mechanism, band: 'medium', factor: '—'}));
    return [...declared, ...extra];
  }, [policies, counts]);

  const groups = React.useMemo(() => {
    const ordered: Array<{mechanism: string; rows: ImpactPolicyRow[]}> = [];
    for (const row of rows) {
      const last = ordered[ordered.length - 1];
      if (last && last.mechanism === row.mechanism) {
        last.rows.push(row);
      } else {
        ordered.push({mechanism: row.mechanism, rows: [row]});
      }
    }
    return ordered;
  }, [rows]);

  const hasCounts = counts !== undefined;
  const total = Math.max(totalAlerts ?? 0, 0);

  return (
    <section
      data-testid="impact-mechanism-table"
      className="rounded-xl border border-slate-200/80 bg-white/80 p-3 shadow-sm dark:border-slate-700/60 dark:bg-slate-800/60"
    >
      <h2 className="mb-2 text-[13.5px] font-bold text-[#101d28] dark:text-white">
        影响机制表
      </h2>
      <div className="overflow-x-auto">
        <table className="w-full min-w-[560px] table-fixed border-collapse text-left">
          <colgroup>
            <col style={{width: 140}} />
            <col style={{width: 88}} />
            <col />
            <col style={{width: 120}} />
          </colgroup>
          <thead>
            <tr>
              {['机制', '档位', '因子'].map((label) => (
                <th
                  key={label}
                  scope="col"
                  className="border-b border-slate-200/80 px-2 py-1 text-[10.5px] font-semibold text-slate-500 dark:border-slate-700/60 dark:text-slate-400"
                >
                  {label}
                </th>
              ))}
              <th
                scope="col"
                className="border-b border-slate-200/80 px-2 py-1 text-right text-[10.5px] font-semibold text-slate-500 dark:border-slate-700/60 dark:text-slate-400"
              >
                命中
              </th>
            </tr>
          </thead>
          <tbody>
            {groups.length === 0 && (
              <tr>
                <td
                  colSpan={4}
                  className="px-2 py-3 text-[12px] text-slate-500 dark:text-slate-400"
                >
                  该维度未声明影响机制
                </td>
              </tr>
            )}
            {groups.map((group) => {
              const count = counts?.[group.mechanism] ?? 0;
              const ratio = total > 0 ? Math.min(100, (count / total) * 100) : 0;
              return group.rows.map((row, index) => (
                <tr
                  key={`${group.mechanism}-${index}`}
                  className="border-b border-slate-100 last:border-0 dark:border-slate-800"
                >
                  {index === 0 && (
                    <th
                      scope="rowgroup"
                      rowSpan={group.rows.length}
                      className="border-b border-slate-100 px-2 py-1.5 align-middle text-[12.5px] font-bold text-[#101d28] dark:border-slate-800 dark:text-white"
                    >
                      {group.mechanism}
                    </th>
                  )}
                  <td className="border-b border-slate-100 px-2 py-1.5 dark:border-slate-800">
                    <span
                      className={`inline-flex min-w-[46px] justify-center rounded px-1.5 py-0.5 text-[10.5px] font-bold ${
                        BAND_CLASS[row.band] ?? BAND_CLASS.low
                      }`}
                    >
                      {impactLabel(row.band)}
                    </span>
                  </td>
                  <td className="border-b border-slate-100 px-2 py-1.5 text-[12px] text-slate-600 dark:border-slate-800 dark:text-slate-300">
                    {row.factor}
                  </td>
                  {index === 0 && (
                    <td
                      rowSpan={group.rows.length}
                      className="border-b border-slate-100 px-2 py-1.5 align-middle dark:border-slate-800"
                    >
                      <div className="flex items-center justify-end gap-2">
                        <span className="font-mono text-[12.5px] font-bold text-[#101d28] dark:text-white">
                          {hasCounts ? count : '—'}
                        </span>
                        {hasCounts && total > 0 && (
                          <span
                            aria-hidden="true"
                            className="h-1.5 w-12 shrink-0 overflow-hidden rounded-full bg-slate-100 dark:bg-slate-700"
                          >
                            <span
                              className="block h-full rounded-full bg-[#007aff]"
                              style={{width: `${ratio}%`}}
                            />
                          </span>
                        )}
                      </div>
                    </td>
                  )}
                </tr>
              ));
            })}
          </tbody>
        </table>
      </div>
    </section>
  );
};
