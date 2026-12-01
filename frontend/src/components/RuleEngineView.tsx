import React, {Fragment, useState} from 'react';
import {
  Activity,
  Building2,
  CloudSun,
  Factory,
  Globe2,
  ScrollText,
  TrendingUp,
} from 'lucide-react';
import type {LucideIcon} from 'lucide-react';
import {Link} from 'react-router-dom';
import type {MonitoringDimension} from '../types';
import {displaySourceName} from '../sourceDisplay';
import {routePaths} from '../routes';
import {ImpactCertaintyMatrix} from './ImpactCertaintyMatrix';
import {ImpactMechanismTable} from './ImpactMechanismTable';
import {DimensionExceptions} from './DimensionExceptions';
import {RuleEngineExplainers} from './RuleEngineExplainers';

/** 维度轨道图标：与 v5 设计稿一一对应。 */
const DIMENSION_ICONS: Record<string, LucideIcon> = {
  natural: CloudSun,
  geopolitical: Globe2,
  economic: TrendingUp,
  policy: ScrollText,
  industry: Factory,
  corporate: Building2,
};

const DIMENSION_BLURBS: Record<string, string> = {
  natural: '气象、地质与突发灾害',
  geopolitical: '制裁、出口管制与冲突',
  economic: '汇率、利率与宏观指标',
  policy: '监管、合规与准入',
  industry: '断供、物流与行情',
  corporate: '司法、履约与经营异常',
};

const CARD_CLASS =
  'rounded-2xl border border-[#e3eaf4] bg-white shadow-[0_1px_2px_rgba(15,27,45,0.04),0_8px_20px_rgba(15,27,45,0.04)] dark:border-slate-700/60 dark:bg-slate-800/60 dark:shadow-none';

export interface RuleEngineViewProps {
  dimensions: MonitoringDimension[];
  onToggleDimension: (id: string) => Promise<void>;
  role: 'viewer' | 'admin';
}

/**
 * 规则引擎页：一个页面，两段内容。
 *
 * - 规则模型：全局唯一的矩阵（影响档位 × 关联确定性）；
 * - 维度清单：信源、影响机制表、启停与只读例外。
 *
 * 维度卡片直接承载启停；影响机制表以「机制 / 档位 / 条件」三列展示。
 */
export const RuleEngineView: React.FC<RuleEngineViewProps> = ({
  dimensions,
  onToggleDimension,
  role,
}) => {
  const isAdmin = role === 'admin';
  const [activeDimId, setActiveDimId] = useState<string>(
    dimensions[0]?.id || '',
  );
  const selectedDim =
    dimensions.find((dimension) => dimension.id === activeDimId) ?? dimensions[0];

  if (!selectedDim) {
    return (
      <div className="rounded-2xl border border-[#e3eaf4] bg-white p-8 text-center text-slate-500 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-400">
        暂无可用监控维度
      </div>
    );
  }

  const linkedSources = selectedDim.dataSources.filter((source) => source.linked);

  return (
    <div
      data-testid="rule-engine-observation"
      data-mode="observation"
      className="space-y-5 pb-20 lg:pb-8"
    >
      <div className="flex flex-col justify-between gap-3 sm:flex-row sm:items-start">
        <div>
          <h1 className="text-xl font-black tracking-tight text-slate-900 dark:text-white lg:text-2xl">
            规则引擎
          </h1>
        </div>
        <span className="text-xs text-slate-500 dark:text-slate-400">
          当前权限：{isAdmin ? '规则管理' : '只读'}
        </span>
      </div>

      <div className="flex flex-col gap-4 lg:flex-row lg:items-start">
        {/* 维度轨道：每张卡片独立选择与启停；图标直接落在卡片上，不加底色。 */}
        <div className="shrink-0 space-y-2 lg:w-[220px]">
          <div className="px-1 text-[12.5px] font-bold tracking-[0.04em] text-slate-600 dark:text-slate-300">
            监控维度
          </div>
          {dimensions.map((dimension) => {
            const isSelected = dimension.id === selectedDim.id;
            const Icon = DIMENSION_ICONS[dimension.id] ?? Building2;
            return (
              <div
                key={dimension.id}
                data-testid={`rule-engine-dimension-card-${dimension.id}`}
                className={`flex items-center gap-2 rounded-xl border p-2 transition-colors ${
                  isSelected
                    ? 'border-[#0A5DBA] bg-[#eef5ff] ring-1 ring-inset ring-[#0A5DBA] dark:border-blue-400 dark:bg-slate-800 dark:ring-blue-400'
                    : 'border-[#e3eaf4] bg-white hover:border-[#c9d8ee] dark:border-slate-700/60 dark:bg-slate-800/60 dark:hover:border-slate-600'
                } ${dimension.enabled ? '' : 'border-dashed'}`}
              >
                <button
                  type="button"
                  data-testid={`rule-engine-dimension-${dimension.id}`}
                  aria-pressed={isSelected}
                  onClick={() => setActiveDimId(dimension.id)}
                  title={
                    dimension.contentItems.length > 0
                      ? dimension.contentItems.join(' · ')
                      : undefined
                  }
                  className="flex min-w-0 flex-1 items-center gap-2 rounded-lg text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#0A5DBA] focus-visible:ring-offset-1 dark:focus-visible:ring-blue-400"
                >
                  <Icon
                    className={`h-[18px] w-[18px] shrink-0 ${
                      isSelected
                        ? 'text-[#0A5DBA] dark:text-blue-300'
                        : 'text-slate-500 dark:text-slate-400'
                    }`}
                    aria-hidden="true"
                  />
                  <span className="min-w-0">
                    <span
                      className={`block truncate text-[13px] font-semibold ${
                        isSelected
                          ? 'text-[#0A5DBA] dark:text-blue-300'
                          : 'text-[#101d28] dark:text-slate-200'
                      }`}
                    >
                      {dimension.name}
                    </span>
                    <span className="mt-0.5 block truncate text-[10.5px] text-slate-500 dark:text-slate-400">
                      {DIMENSION_BLURBS[dimension.id] ??
                        (dimension.contentItems.length > 0
                          ? dimension.contentItems[0]
                          : `${dimension.dataSources.length} 个信源`)}
                    </span>
                  </span>
                </button>
                <label className="relative inline-flex shrink-0 cursor-pointer items-center">
                  <input
                    type="checkbox"
                    aria-label={`${dimension.name} 启用状态`}
                    checked={dimension.enabled}
                    onChange={() => {
                      if (isAdmin) void onToggleDimension(dimension.id);
                    }}
                    disabled={!isAdmin}
                    className="peer sr-only"
                  />
                  <div className="h-4 w-7 rounded-full bg-slate-300 after:absolute after:left-[2px] after:top-[2px] after:h-3 after:w-3 after:rounded-full after:bg-white after:content-[''] after:transition-all peer-checked:bg-[#0A5DBA] peer-checked:after:translate-x-3 peer-focus:outline-none peer-disabled:opacity-50 dark:bg-slate-600 dark:peer-checked:bg-blue-500"></div>
                </label>
              </div>
            );
          })}
        </div>

        <div className="min-w-0 flex-1 space-y-4">
          <section className={`${CARD_CLASS} p-4 sm:p-5`}>
            <ImpactCertaintyMatrix />
          </section>

          {/* 维度头卡：归属、规则版本、启停状态与信源在同一个位置自证。 */}
          <section
            data-testid="rule-engine-scope-dimension"
            data-dimension={selectedDim.id}
            aria-labelledby="rule-engine-dimension-title"
            className={`${CARD_CLASS} p-4 sm:p-5`}
          >
            <div className="flex flex-wrap items-center gap-2">
              <h2
                id="rule-engine-dimension-title"
                className="text-[16px] font-bold text-[#101d28] dark:text-white"
              >
                {selectedDim.name}
              </h2>
              <span
                className={`rounded-full border px-2 py-0.5 text-[10px] font-bold ${
                  selectedDim.enabled
                    ? 'border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-300'
                    : 'border-slate-200 bg-slate-100 text-slate-500 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-400'
                }`}
              >
                {selectedDim.enabled ? '启用' : '已停用'}
              </span>
              <span className="font-mono text-[11px] font-bold text-slate-400 dark:text-slate-500">
                ID: {selectedDim.ruleId}
              </span>
            </div>

            <div className="mt-3 rounded-xl border border-[#edf1f7] bg-[#f6f9fd] p-3 dark:border-slate-700/60 dark:bg-slate-900/40">
              <div className="mb-2 text-[10px] font-bold tracking-[0.06em] text-slate-500 dark:text-slate-400">
                引用信息源
              </div>
              <div
                data-testid="rule-engine-source-strip"
                className="flex flex-wrap gap-1.5"
              >
                {linkedSources.map((source) => {
                  const enabled = source.enabled === true;
                  return (
                    <Link
                      key={source.code}
                      to={`${routePaths.sources}?source=${encodeURIComponent(source.code)}`}
                      data-testid={`rule-engine-source-link-${source.code}`}
                      title={`在信息源列表中查看 ${displaySourceName(source.name)}`}
                      className="inline-flex items-center gap-1.5 rounded-full border border-[#e3eaf4] bg-white px-2 py-1 text-[11.5px] text-slate-700 transition-colors hover:border-[#0A5DBA] hover:text-[#0A5DBA] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#0A5DBA] focus-visible:ring-offset-1 dark:border-slate-700 dark:bg-slate-800/60 dark:text-slate-200 dark:hover:border-blue-400 dark:hover:text-blue-300 dark:focus-visible:ring-blue-400"
                    >
                      <span
                        aria-hidden="true"
                        className={`h-1.5 w-1.5 shrink-0 rounded-full ${
                          enabled ? 'bg-emerald-500' : 'bg-slate-300 dark:bg-slate-600'
                        }`}
                      />
                      <span className="truncate">{displaySourceName(source.name)}</span>
                      {!enabled && (
                        <span className="text-[10px] text-slate-400 dark:text-slate-500">
                          已停用
                        </span>
                      )}
                    </Link>
                  );
                })}
                {linkedSources.length === 0 && (
                  <span className="text-[12px] text-slate-500 dark:text-slate-400">
                    无已接入信源，当前不会产生提醒
                  </span>
                )}
              </div>
            </div>
          </section>

          <section className={`${CARD_CLASS} p-4 sm:p-5`}>
            <ImpactMechanismTable policies={selectedDim.impactPolicies} />
          </section>

          {selectedDim.forcedRules.length > 0 && (
            <section className={`${CARD_CLASS} p-4 sm:p-5`}>
              <DimensionExceptions
                dimensionName={selectedDim.name}
                rules={selectedDim.forcedRules}
              />
            </section>
          )}

          <details
            data-testid="rule-engine-explainers-details"
            className={`group ${CARD_CLASS}`}
          >
            <summary className="flex cursor-pointer list-none items-center gap-2 px-4 py-3.5 [&::-webkit-details-marker]:hidden">
              <span
                aria-hidden="true"
                className="text-[9px] text-slate-400 transition-transform group-open:rotate-90 dark:text-slate-500"
              >
                ▶
              </span>
              <span className="text-[13px] font-bold text-[#101d28] dark:text-white">
                模型说明
              </span>
              <span className="truncate text-[11px] text-slate-500 dark:text-slate-400">
                影响强度、关联确定性、维度例外与定档公式
              </span>
            </summary>
            <div className="border-t border-[#edf1f7] p-4 dark:border-slate-800">
              <RuleEngineExplainers embedded />
            </div>
          </details>
        </div>
      </div>
    </div>
  );
};
