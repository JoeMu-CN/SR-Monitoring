import React, {useMemo, useState} from 'react';
import type {ForcedRuleRead, RuleEngineOptions} from '../api';
import type {MonitoringDimension} from '../types';
import {impactLabel} from './ImpactCertaintyMatrix';
import {LEVEL_CAP_NOTE} from './ruleEngineExplainerCopy';

export interface RuleEngineRuleMatrixProps {
  dimensions: MonitoringDimension[];
  options: RuleEngineOptions;
  optionsError: string;
}

const MATCH_COLUMN_LABELS: Record<string, string> = {
  entity: '主体',
  location: '地点',
  product: '产品',
  country: '国家/区域',
  industry: '行业/原材料',
};

/** v2 影响档位徽标配色（严重 → P1、高 → P2、中 → P3、低 → P4，与后端 impact_level 一致）。 */
const BAND_CLASS: Record<string, string> = {
  critical: 'bg-red-50 text-red-600 dark:bg-red-950/40 dark:text-red-300',
  high: 'bg-amber-50 text-amber-700 dark:bg-amber-950/40 dark:text-amber-300',
  medium: 'bg-blue-50 text-blue-700 dark:bg-blue-950/40 dark:text-blue-300',
  low: 'bg-slate-100 text-slate-500 dark:bg-slate-800 dark:text-slate-400',
};

const LEVEL_CHIP_CLASS: Record<string, string> = {
  P1: 'bg-red-100 text-red-700 dark:bg-red-950/60 dark:text-red-300',
  P2: 'bg-amber-100 text-amber-700 dark:bg-amber-950/60 dark:text-amber-300',
  P3: 'bg-blue-100 text-[#004782] dark:bg-blue-950/60 dark:text-blue-300',
  P4: 'bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300',
};

/** 矩阵表一行的数据单元：事件类型选项 + 接管它的启用维度（无接管为 undefined）。 */
interface MatrixRow {
  option: RuleEngineOptions['event_types'][number];
  owner: MonitoringDimension | undefined;
}

interface SourceSummary {
  declaredTotal: number;
  linkedCount: number;
}

/** 一个机制下的全部档位行。 */
interface MechanismGroup {
  mechanism: string;
  rows: NonNullable<MonitoringDimension['impactPolicies']>;
}

/** 一个维度的全部机制规则（维度列按该维度的规则条数做 rowspan）。 */
interface DimensionGroup {
  dimension: MonitoringDimension;
  mechanisms: MechanismGroup[];
  ruleCount: number;
}

/** 信源可用性按接管维度汇总：只统计 declared 信源中已接入（linked）的数量。 */
function summarizeSources(dimension: MonitoringDimension): SourceSummary {
  const sources = dimension.dataSources ?? [];
  const linked = sources.filter((source) => source.linked);
  return {
    declaredTotal: sources.length,
    linkedCount: linked.length,
  };
}

/** 与该事件类型相关的强制规则：空 event_types 表示匹配全部事件类型。 */
function relevantForcedRules(rules: ForcedRuleRead[], eventType: string): ForcedRuleRead[] {
  return rules.filter((rule) => rule.event_types.length === 0 || rule.event_types.includes(eventType));
}

/**
 * 按维度把声明的 `impactPolicies` 折叠成「维度 → 机制 → 档位行」三层结构：
 * 维度列按该维度规则条数合并，机制按机制合并，档位行逐条展开。
 * 没有声明任何影响机制的维度不出现在总表中，绝不用其它维度的机制兜底。
 */
function buildDimensionGroups(dimensions: MonitoringDimension[]): DimensionGroup[] {
  const groups: DimensionGroup[] = [];
  for (const dimension of dimensions) {
    const policies = dimension.impactPolicies ?? [];
    if (policies.length === 0) continue;
    const mechanisms: MechanismGroup[] = [];
    for (const policy of policies) {
      const last = mechanisms[mechanisms.length - 1];
      if (last && last.mechanism === policy.mechanism) {
        last.rows.push(policy);
      } else {
        mechanisms.push({
          mechanism: policy.mechanism,
          rows: [policy],
        });
      }
    }
    groups.push({dimension, mechanisms, ruleCount: policies.length});
  }
  return groups;
}

/** 事件类型归属小表：信源可用性单元格（口径与原矩阵表一致）。 */
const SourceCell: React.FC<{dimension: MonitoringDimension | undefined}> = ({dimension}) => {
  if (!dimension) return <span className="text-slate-400 dark:text-slate-500">—</span>;
  const sources = summarizeSources(dimension);
  if (sources.declaredTotal === 0) {
    return <span className="text-slate-400 dark:text-slate-500">未声明信源</span>;
  }
  return (
    <span className="font-mono text-[11px] font-bold text-slate-700 dark:text-slate-200">
      {sources.linkedCount}/{sources.declaredTotal} 已接入
    </span>
  );
};

/**
 * 观察态-规则总表（v2 双轴口径，组件归属 todo 6）。
 *
 * 主表按维度列出全部影响机制规则（维度 / 机制 / 档位 / 因子），共约 35 条；
 * 维度列按该维度规则条数 rowspan，机制按机制只出现一次；
 * 不展示命中数，规则参考与真实提醒完全解耦。
 * 主表下方保留紧凑的「事件类型归属」小表（事件类型 / 接管维度 / 信源可用性 / 展开），
 * 一个事件类型只由「一个启用维度」接管；无接管事件类型折叠为一行汇总，行详情按需展开。
 *
 * 本组件不取数、不持有独立状态，也不读取任何真实样例。
 */
export const RuleEngineRuleMatrix: React.FC<RuleEngineRuleMatrixProps> = ({
  dimensions,
  options,
  optionsError,
}) => {

  const dimensionGroups = useMemo(() => buildDimensionGroups(dimensions), [dimensions]);
  const totalRules = dimensionGroups.reduce((total, group) => total + group.ruleCount, 0);

  const owningDimension = (eventType: string): MonitoringDimension | undefined =>
    dimensions.find((dim) => dim.enabled && dim.eventTypes.includes(eventType));

  const rows: MatrixRow[] = options.event_types.map((option) => ({option, owner: owningDimension(option.value)}));
  // 无接管折叠：事件类型小表只保留有启用维度接管的行（ownedRows）；
  // 无接管事件类型（unownedRows）收进表尾汇总行，默认折叠、按需展开，避免空行淹没表格。
  const ownedRows = rows.filter((row) => row.owner !== undefined);
  const unownedRows = rows.filter((row) => row.owner === undefined);
  const ownedCount = ownedRows.length;
  // 无接管行的展开状态：默认折叠，避免长表噪声。
  const [unownedExpanded, setUnownedExpanded] = useState(false);
  // 行内详情的展开状态：按事件类型 value 独立记录（Set 支持多行同时展开），默认全部折叠。
  const [expandedRowDetails, setExpandedRowDetails] = useState<Set<string>>(() => new Set());
  const toggleRowDetail = (value: string): void => {
    setExpandedRowDetails((previous) => {
      const next = new Set(previous);
      if (next.has(value)) {
        next.delete(value);
      } else {
        next.add(value);
      }
      return next;
    });
  };
  const unownedSummaryText = `另有 ${unownedRows.length} 个事件类型当前无启用维度接管：${unownedRows
    .map(({option}) => option.label)
    .join('、')}`;
  const unownedDetailIds = unownedRows
    .map(({option}) => `rule-matrix-unowned-detail-${option.value}`)
    .join(' ');
  const toggleUnowned = (): void => setUnownedExpanded((expanded) => !expanded);

  if (optionsError) {
    return (
      <section
        data-testid="rule-engine-rule-matrix"
        className="space-y-3 rounded-2xl border border-slate-200/80 bg-white/80 p-4 shadow-sm dark:border-slate-700/60 dark:bg-slate-800/60"
      >
        <div>
          <h2 className="font-bold text-[15px] text-[#101d28] dark:text-white">规则总表</h2>
        </div>
        <div
          role="alert"
          data-testid="rule-matrix-options-error"
          className="rounded-xl border border-red-200 bg-red-50 px-3 py-2 text-[12px] text-red-700 dark:border-red-900 dark:bg-red-950/30 dark:text-red-300"
        >
          规则总表加载失败：{optionsError}。事件类型与匹配柱选项暂不可用，请稍后重试或检查规则工作台接口。
        </div>
      </section>
    );
  }

  return (
    <section
      data-testid="rule-engine-rule-matrix"
      className="space-y-3 rounded-2xl border border-slate-200/80 bg-white/80 p-4 shadow-sm dark:border-slate-700/60 dark:bg-slate-800/60"
    >
      <header className="flex flex-wrap items-start gap-3">
        <span className="inline-flex shrink-0 items-center self-start rounded-full border border-blue-200 bg-blue-50 px-2.5 py-0.5 text-[11px] font-bold tracking-wide text-[#004782] dark:border-blue-900 dark:bg-blue-950/40 dark:text-blue-300">
          全维度共用
        </span>
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
            <h2 className="font-bold text-[16px] text-[#101d28] dark:text-white">规则总表</h2>
            <span data-testid="rule-matrix-summary" className="font-mono text-[11px] text-slate-500 dark:text-slate-400">
              {totalRules} 条机制规则 · {dimensionGroups.length} 个维度
            </span>
          </div>
          <p className="mt-1 text-[11.5px] text-slate-500 dark:text-slate-400">
            按维度列出全部影响机制：维度 → 机制 → 档位 → 因子。
          </p>
        </div>
      </header>

      {/* 全表唯一横向滚动容器：主表与事件类型归属小表共用，避免嵌套滚动条；窄屏只在这里滚动。 */}
      <div
        data-testid="rule-engine-rule-matrix-scroll"
        role="region"
        aria-label="规则总表（窄屏可横向滚动）"
        tabIndex={0}
        className="overflow-x-auto rounded-xl border border-slate-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#004782] dark:border-slate-700"
      >
        <table className="w-full table-fixed border-collapse text-left text-[12px]">
          <caption className="sr-only">
            规则总表：按维度列出全部影响机制规则，列为维度、机制、档位与因子
          </caption>
          <colgroup>
            <col style={{width: '18%'}} />
            <col style={{width: '16%'}} />
            <col style={{width: '11%'}} />
            <col />
          </colgroup>
          <thead>
            <tr className="border-b border-slate-200 bg-[#f8fafc] text-[11px] text-slate-500 dark:border-slate-700 dark:bg-slate-950/40 dark:text-slate-400">
              <th scope="col" className="px-3 py-2 font-bold">维度</th>
              <th scope="col" className="px-3 py-2 font-bold">机制</th>
              <th scope="col" className="px-3 py-2 font-bold">档位</th>
              <th scope="col" className="px-3 py-2 font-bold">因子</th>
            </tr>
          </thead>
          <tbody>
            {dimensionGroups.length === 0 ? (
              <tr>
                <td colSpan={4} className="px-3 py-3 text-[12px] text-slate-500 dark:text-slate-400">
                  当前没有维度声明影响机制规则。
                </td>
              </tr>
            ) : (
              dimensionGroups.map((group) =>
                group.mechanisms.map((mechanism, mechanismIndex) =>
                  mechanism.rows.map((policy, rowIndex) => (
                    <tr
                      key={`${group.dimension.id}-${mechanism.mechanism}-${mechanismIndex}-${rowIndex}`}
                      data-testid="rule-matrix-rule-row"
                      data-dimension={group.dimension.id}
                      data-mechanism={mechanism.mechanism}
                      className="border-b border-slate-100 align-top last:border-0 dark:border-slate-800"
                    >
                      {mechanismIndex === 0 && rowIndex === 0 ? (
                        <th
                          scope="rowgroup"
                          rowSpan={group.ruleCount}
                          data-testid={`rule-matrix-dimension-${group.dimension.id}`}
                          className="border-b border-slate-100 px-3 py-2 text-left align-middle dark:border-slate-800"
                        >
                          <span className="flex flex-wrap items-center gap-1">
                            <span className="font-bold text-slate-800 dark:text-slate-100">
                              {group.dimension.name}
                            </span>
                            {/* 生效状态徽标：总表默认列全量规则（含已停用维度），必须让读者看出哪些在生效 */}
                            <span
                              data-testid={`rule-matrix-dimension-state-${group.dimension.id}`}
                              className={`shrink-0 rounded-full border px-1.5 py-0.5 text-[10px] font-bold ${
                                group.dimension.enabled
                                  ? 'border-blue-200 bg-blue-50 text-[#004782] dark:border-blue-900 dark:bg-blue-950/40 dark:text-blue-300'
                                  : 'border-slate-200 bg-slate-100 text-slate-500 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-400'
                              }`}
                            >
                              {group.dimension.enabled ? '启用' : '已停用'}
                            </span>
                          </span>
                          <span className="mt-0.5 block font-mono text-[10.5px] text-slate-400 dark:text-slate-500">
                            {group.ruleCount} 条
                          </span>
                        </th>
                      ) : null}

                      {rowIndex === 0 ? (
                        <th
                          scope="rowgroup"
                          rowSpan={mechanism.rows.length}
                          className="border-b border-slate-100 px-3 py-2 text-left align-middle text-[12px] font-bold text-slate-700 dark:border-slate-800 dark:text-slate-200"
                        >
                          {mechanism.mechanism}
                        </th>
                      ) : null}

                      <td className="border-b border-slate-100 px-3 py-2 dark:border-slate-800">
                        <span
                          className={`inline-flex min-w-[58px] justify-center rounded px-1.5 py-0.5 text-[10.5px] font-bold ${
                            BAND_CLASS[policy.band] ?? BAND_CLASS.low
                          }`}
                        >
                          {impactLabel(policy.band)}
                        </span>
                      </td>

                      <td className="border-b border-slate-100 px-3 py-2 text-slate-600 dark:border-slate-800 dark:text-slate-300">
                        {policy.factor}
                      </td>
                    </tr>
                  )),
                ),
              )
            )}
          </tbody>
        </table>

        <div className="border-t border-slate-200 dark:border-slate-700">
          <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1 px-3 pb-1 pt-3">
            <h3 className="text-[13px] font-bold text-[#101d28] dark:text-white">事件类型归属</h3>
            <span
              data-testid="rule-matrix-event-type-summary"
              className="font-mono text-[11px] text-slate-500 dark:text-slate-400"
            >
              {options.event_types.length} 个事件类型 · {ownedCount} 个已接管
            </span>
          </div>

          {options.event_types.length === 0 ? (
            <p className="px-3 py-3 text-[12px] text-slate-500 dark:text-slate-400">当前没有可展示的事件类型。</p>
          ) : (
            <table className="w-full table-fixed border-collapse text-left text-[12px]">
              <caption className="sr-only">
                事件类型归属：每行一个事件类型，列为接管维度、信源可用性与展开
              </caption>
              <colgroup>
                <col style={{width: '26%'}} />
                <col style={{width: '26%'}} />
                <col style={{width: '28%'}} />
                <col style={{width: '20%'}} />
              </colgroup>
              <thead>
                <tr className="border-y border-slate-200 bg-[#f8fafc] text-[11px] text-slate-500 dark:border-slate-700 dark:bg-slate-950/40 dark:text-slate-400">
                  <th scope="col" className="px-3 py-2 font-bold">事件类型</th>
                  <th scope="col" className="px-3 py-2 font-bold">接管维度</th>
                  <th scope="col" className="px-3 py-2 font-bold">信源可用性</th>
                  <th scope="col" className="px-3 py-2 font-bold">展开</th>
                </tr>
              </thead>
              <tbody>
                {[
                  ...ownedRows.map((row) => ({kind: 'row' as const, row})),
                  ...(unownedRows.length > 0 ? [{kind: 'summary' as const}] : []),
                  ...(unownedExpanded ? unownedRows.map((row) => ({kind: 'row' as const, row})) : []),
                ].map((item) => {
                  if (item.kind === 'summary') {
                    // 汇总行整行可点击；键盘用户经内部按钮 Enter/Space 操作（按钮同样声明 aria-expanded）。
                    return (
                      <tr
                        key="rule-matrix-unowned-summary"
                        data-testid="rule-matrix-unowned-summary"
                        aria-expanded={unownedExpanded}
                        aria-controls={unownedDetailIds}
                        onClick={toggleUnowned}
                        className="cursor-pointer border-b border-slate-100 dark:border-slate-800"
                      >
                        <td colSpan={4} className="px-3 py-2">
                          {/* 全宽按钮与行点击共用同一个 toggle；按钮内 stopPropagation 防止一次点击切换两次。 */}
                          <button
                            type="button"
                            aria-expanded={unownedExpanded}
                            aria-controls={unownedDetailIds}
                            onClick={(event) => {
                              event.stopPropagation();
                              toggleUnowned();
                            }}
                            className="w-full rounded-xl border border-dashed border-slate-300 bg-slate-50 px-3 py-2 text-left text-[11px] text-slate-600 transition-colors hover:border-[#004782] hover:text-[#004782] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#004782] focus-visible:ring-offset-1 dark:border-slate-600 dark:bg-slate-900/60 dark:text-slate-300 dark:hover:border-blue-300 dark:hover:text-blue-300 dark:focus-visible:ring-blue-300"
                          >
                            {unownedSummaryText}
                          </button>
                        </td>
                      </tr>
                    );
                  }

                  const {option, owner} = item.row;
                  const forcedRules = owner ? relevantForcedRules(owner.forcedRules, option.value) : [];
                  const detailId = `rule-matrix-row-detail-${option.value}`;
                  const detailExpanded = expandedRowDetails.has(option.value);
                  return (
                    <React.Fragment key={option.value}>
                      <tr
                        // 无接管行带明细锚点 id，供汇总按钮/行的 aria-controls 指向；接管行无此 id。
                        id={owner === undefined ? `rule-matrix-unowned-detail-${option.value}` : undefined}
                        data-testid={`rule-matrix-row-${option.value}`}
                        data-event-type={option.value}
                        className="border-b border-slate-100 align-top last:border-0 dark:border-slate-800"
                      >
                        <td className="px-3 py-2">
                          <span className="font-bold text-slate-800 dark:text-slate-100">{option.label}</span>
                          <span className="ml-1 font-mono text-[10.5px] font-medium text-slate-400 dark:text-slate-500">
                            {option.value}
                          </span>
                        </td>

                        <td className="px-3 py-2">
                          {owner ? (
                            <span className="inline-flex items-center rounded-full border border-slate-200 bg-slate-50 px-2 py-0.5 text-[11px] font-semibold text-slate-700 dark:border-slate-700 dark:bg-slate-950/50 dark:text-slate-200">
                              {owner.name}
                            </span>
                          ) : (
                            <span className="text-slate-400 dark:text-slate-500">当前无启用维度接管</span>
                          )}
                        </td>

                        <td className="px-3 py-2">
                          <SourceCell dimension={owner} />
                        </td>

                        {/* 展开列：行内详情切换按钮（原生 button 天然支持 Enter/Space）。 */}
                        <td className="px-3 py-2">
                          <button
                            type="button"
                            data-testid="rule-matrix-row-toggle"
                            aria-expanded={detailExpanded}
                            aria-controls={detailId}
                            onClick={() => toggleRowDetail(option.value)}
                            className="inline-flex items-center gap-1 rounded-full border border-slate-200 bg-white px-2.5 py-1 text-[11px] font-semibold text-slate-600 transition-colors hover:border-[#004782] hover:text-[#004782] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#004782] focus-visible:ring-offset-1 aria-expanded:border-blue-200 aria-expanded:bg-[#eef6ff] aria-expanded:text-[#004782] dark:border-slate-700 dark:bg-slate-900 dark:text-slate-300 dark:hover:border-blue-300 dark:hover:text-blue-300 dark:aria-expanded:border-blue-900 dark:aria-expanded:bg-slate-800 dark:aria-expanded:text-blue-300 dark:focus-visible:ring-blue-300"
                          >
                            {detailExpanded ? '收起' : '展开'}
                            <span className="material-symbols-outlined text-[14px]" aria-hidden="true">
                              {detailExpanded ? 'expand_less' : 'expand_more'}
                            </span>
                          </button>
                        </td>
                      </tr>

                      {/*
                        行内详情行：默认带 hidden HTML 属性（折叠态仍在 DOM，仅隐藏；展开时移除）。
                        只保留 v2 仍有效的口径（启用匹配柱、相关强制规则），分值明细与分级阈值已删除。
                      */}
                      <tr
                        id={detailId}
                        hidden={!detailExpanded}
                        className="border-b border-slate-100 bg-slate-50/70 last:border-0 dark:border-slate-800 dark:bg-slate-950/30"
                      >
                        <td colSpan={4} className="px-3 py-3">
                          <div
                            data-testid="rule-matrix-row-detail"
                            hidden={!detailExpanded}
                            className="grid grid-cols-1 gap-4 text-left sm:grid-cols-2"
                          >
                            <div className="min-w-0">
                              <h4 className="text-[11.5px] font-bold text-slate-700 dark:text-slate-200">启用匹配柱</h4>
                              <div className="mt-1 text-[12px] text-slate-600 dark:text-slate-300">
                                {owner ? (
                                  owner.matchColumns.map((column) => MATCH_COLUMN_LABELS[column] ?? column).join('、')
                                ) : (
                                  <span className="text-slate-400 dark:text-slate-500">—</span>
                                )}
                              </div>
                            </div>

                            <div className="min-w-0">
                              <h4 className="text-[11.5px] font-bold text-slate-700 dark:text-slate-200">相关强制规则</h4>
                              <div className="mt-1">
                                {forcedRules.length === 0 ? (
                                  <span className="text-slate-400 dark:text-slate-500">无</span>
                                ) : (
                                  <ul className="space-y-0.5">
                                    {forcedRules.map((rule) => (
                                      <li
                                        key={rule.name}
                                        data-testid={`rule-matrix-forced-${rule.name}`}
                                        className="flex items-center gap-1.5"
                                      >
                                        <span
                                          className={`shrink-0 rounded-full px-1.5 py-0.5 text-[10px] font-bold ${
                                            LEVEL_CHIP_CLASS[rule.forced_level] ?? LEVEL_CHIP_CLASS.P4
                                          }`}
                                        >
                                          {rule.forced_level}
                                        </span>
                                        <span
                                          className="font-mono text-[10px] text-slate-600 dark:text-slate-300"
                                          title={rule.description || rule.reason}
                                        >
                                          {rule.name}
                                        </span>
                                      </li>
                                    ))}
                                  </ul>
                                )}
                              </div>
                            </div>
                          </div>
                        </td>
                      </tr>
                    </React.Fragment>
                  );
                })}
              </tbody>
            </table>
          )}
        </div>
      </div>

      <p className="text-[11px] text-slate-500 dark:text-slate-400">{LEVEL_CAP_NOTE}</p>
    </section>
  );
};
