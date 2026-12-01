import React, {Fragment} from 'react';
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
 * 影响机制表：机制 / 档位 / 条件三列。
 *
 * 条件由规则的 `when` 渲染，与引擎判定同源；命中的具体证据只在提醒详情中出现。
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
  condition: string;
}

export interface ImpactMechanismTableProps {
  /** 该维度声明的影响规则表 */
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
    // 同一机制的多条规则归到同一分组，机制列按分组跨行。
    const ordered: Array<{mechanism: string; rows: ImpactPolicyRow[]}> = [];
    const positions = new Map<string, number>();
    for (const row of rows) {
      const position = positions.get(row.mechanism);
      if (position === undefined) {
        positions.set(row.mechanism, ordered.length);
        ordered.push({mechanism: row.mechanism, rows: [row]});
      } else {
        ordered[position].rows.push(row);
      }
    }
    return ordered;
  }, [rows]);

  return (
    <section data-testid="impact-mechanism-table" className="min-w-0">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="text-[15px] font-bold text-[#101d28] dark:text-white">
          影响机制表
        </h2>
        <span className="text-[11px] text-slate-500 dark:text-slate-400">
          条件与档位
        </span>
      </div>

      <div className="mt-3 overflow-hidden rounded-xl border border-[#e3eaf4] dark:border-slate-700">
        <div className="overflow-x-auto">
          <table className="w-full min-w-[520px] table-fixed border-collapse text-left">
            <colgroup>
              <col style={{width: '22%'}} />
              <col style={{width: '16%'}} />
              <col />
            </colgroup>
            <thead>
              <tr className="border-b border-[#e3eaf4] bg-[#f8fafc] text-[11px] font-bold text-slate-500 dark:border-slate-700 dark:bg-slate-900/60 dark:text-slate-400">
                <th scope="col" className="px-4 py-2.5 font-bold">
                  机制
                </th>
                <th scope="col" className="px-4 py-2.5 font-bold">
                  档位
                </th>
                <th scope="col" className="px-4 py-2.5 font-bold">
                  条件
                </th>
              </tr>
            </thead>
            <tbody>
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
                return (
                  <Fragment key={group.mechanism}>
                    {group.rows.map((row, index) => {
                      const band = row.band as ImpactKey;
                      const BandIcon = IMPACT_ICONS[band];
                      const bandClass =
                        IMPACT_TEXT_CLASS[band] ?? IMPACT_TEXT_CLASS.low;
                      return (
                        <tr
                          key={`${group.mechanism}-${index}`}
                          className="border-t border-[#eef2f7] align-middle dark:border-slate-800"
                        >
                          {index === 0 && (
                            <th
                              scope="rowgroup"
                              rowSpan={group.rows.length}
                              className="border-r border-[#eef2f7] px-4 py-3 text-left text-[12.5px] font-semibold text-[#101d28] dark:border-slate-800 dark:text-white"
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
                          <td className="px-4 py-3">
                            <span
                              className={`inline-flex items-center gap-1.5 text-[11.5px] font-bold ${bandClass}`}
                            >
                              {BandIcon && (
                                <BandIcon
                                  className="h-3.5 w-3.5 shrink-0"
                                  aria-hidden="true"
                                />
                              )}
                              {impactLabel(row.band)}
                            </span>
                          </td>
                          <td className="px-4 py-3 text-[12.5px] text-slate-600 dark:text-slate-300">
                            {row.condition}
                          </td>
                        </tr>
                      );
                    })}
                  </Fragment>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>
    </section>
  );
};
