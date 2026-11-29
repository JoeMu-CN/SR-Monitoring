import React from 'react';
import {
  ArrowLeftRight,
  Ban,
  Building2,
  ClipboardCheck,
  CloudRain,
  CloudSun,
  Coins,
  FileText,
  Gavel,
  Handshake,
  HelpCircle,
  LineChart,
  Scale,
  ShieldAlert,
  TriangleAlert,
  Truck,
  Users,
} from 'lucide-react';
import type {LucideIcon} from 'lucide-react';
import {
  IMPACT_ICONS,
  IMPACT_TEXT_CLASS,
  impactLabel,
} from './ImpactCertaintyMatrix';
import type {ImpactKey} from './ImpactCertaintyMatrix';

/**
 * 影响机制表：机制 → 档位 → 因子。
 *
 * 行数据来自维度声明的完整机制表（`impactPolicies`），与采集到的真实事件解耦；
 * 档位图标与「规则核心」矩阵行标签共用同一套线性图标，不展示命中数。
 */

/** 机制名 → 线性图标；未登记的机制用通用文档图标。 */
const MECHANISM_ICONS: Record<string, LucideIcon> = {
  灾害性天气: CloudRain,
  一般天气: CloudSun,
  履约能力: Handshake,
  法律争议: Scale,
  治理变动: Users,
  监管处罚: Gavel,
  准入限制: Ban,
  经营异常: TriangleAlert,
  综合风险: ShieldAlert,
  一般变更: FileText,
  市场行情: LineChart,
  供应链中断: Truck,
  贸易摩擦: ArrowLeftRight,
  汇率波动: Coins,
  监管合规: ClipboardCheck,
  未知机制: HelpCircle,
  公司主体: Building2,
};

export interface ImpactPolicyRow {
  mechanism: string;
  band: string;
  factor: string;
}

export interface ImpactMechanismTableProps {
  /** 该维度声明的完整影响机制表 */
  policies?: ImpactPolicyRow[];
}

export const ImpactMechanismTable: React.FC<ImpactMechanismTableProps> = ({
  policies,
}) => {
  const rows: ImpactPolicyRow[] = React.useMemo(
    () => (policies ?? []).map((row) => ({...row})),
    [policies],
  );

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

  return (
    <section data-testid="impact-mechanism-table" className="min-w-0">
      <h2 className="text-[15px] font-bold text-[#101d28] dark:text-white">
        影响机制表
      </h2>
      <div className="mt-3.5 overflow-hidden rounded-md border border-slate-200 dark:border-slate-700">
        <div className="overflow-x-auto">
          <table className="w-full min-w-[560px] table-fixed border-collapse text-left">
            <colgroup>
              <col style={{width: 180}} />
              <col style={{width: 120}} />
              <col />
            </colgroup>
            <thead>
              <tr className="border-b border-slate-200 bg-slate-50 text-[12px] font-medium text-slate-500 dark:border-slate-700 dark:bg-slate-900/60 dark:text-slate-400">
                <th scope="col" className="px-4 py-2.5 font-medium">
                  机制
                </th>
                <th scope="col" className="px-4 py-2.5 font-medium">
                  档位
                </th>
                <th scope="col" className="px-4 py-2.5 font-medium">
                  因子
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
              {groups.length === 0 && (
                <tr>
                  <td
                    colSpan={3}
                    className="px-4 py-3 text-[12.5px] text-slate-500 dark:text-slate-400"
                  >
                    该维度未声明影响机制
                  </td>
                </tr>
              )}
              {groups.map((group) => {
                const MechanismIcon = MECHANISM_ICONS[group.mechanism] ?? FileText;
                return group.rows.map((row, index) => {
                  const band = row.band as ImpactKey;
                  const BandIcon = IMPACT_ICONS[band];
                  const bandClass = IMPACT_TEXT_CLASS[band] ?? IMPACT_TEXT_CLASS.low;
                  return (
                    <tr key={`${group.mechanism}-${index}`}>
                      {index === 0 && (
                        <th
                          scope="rowgroup"
                          rowSpan={group.rows.length}
                          className="border-r border-slate-100 px-4 py-3 text-left align-middle text-[12.5px] font-normal text-[#101d28] dark:border-slate-800 dark:text-white"
                        >
                          <span className="inline-flex items-center gap-2">
                            <MechanismIcon
                              className="h-4 w-4 shrink-0 text-slate-500 dark:text-slate-400"
                              aria-hidden="true"
                            />
                            {group.mechanism}
                          </span>
                        </th>
                      )}
                      <td className="px-4 py-3 align-middle">
                        <span className="inline-flex items-center gap-2">
                          {BandIcon && (
                            <BandIcon
                              className={`h-4 w-4 shrink-0 ${bandClass}`}
                              aria-hidden="true"
                            />
                          )}
                          <span className={`text-[12.5px] font-medium ${bandClass}`}>
                            {impactLabel(row.band)}
                          </span>
                        </span>
                      </td>
                      <td className="px-4 py-3 align-middle text-[12.5px] text-slate-600 dark:text-slate-300">
                        {row.factor}
                      </td>
                    </tr>
                  );
                });
              })}
            </tbody>
          </table>
        </div>
      </div>
    </section>
  );
};
