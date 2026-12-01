import React, {useState} from 'react';
import {
  Activity,
  Building2,
  Cloud,
  CloudSun,
  Database,
  Factory,
  Globe2,
  Radio,
  ScrollText,
  TrendingUp,
  TriangleAlert,
} from 'lucide-react';
import type {LucideIcon} from 'lucide-react';
import type {MonitoringDimension} from '../types';
import {displaySourceName} from '../sourceDisplay';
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

/** 信源标记：按信源 code 取线性图标，未知信源回落数据库图标。 */
const SOURCE_ICONS: Record<string, LucideIcon> = {
  'nmc-weather': Cloud,
  'nmc-weather-bulletin': Radio,
  'usgs-earthquake-day': Activity,
  'mem-incident-bulletin': TriangleAlert,
  tianyancha: Building2,
};

const CARD_CLASS =
  'rounded-2xl border border-slate-200/80 bg-white/80 shadow-sm backdrop-blur-md dark:border-slate-700/60 dark:bg-slate-800/60';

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
 * 页面不再区分观察/配置两种模式，也不再按全局/维度分 Tab；信源过滤在信息源页维护。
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
      <div className="rounded-xl border border-[#e2e8f0] bg-white p-8 text-center text-slate-500 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-400">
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
      <div className="flex flex-col justify-between gap-3 sm:flex-row sm:items-center">
        <h1 className="text-xl font-black tracking-tight text-slate-900 dark:text-white lg:text-2xl">
          规则引擎与权重配置
        </h1>
        <span className="text-xs text-slate-500 dark:text-slate-400">
          当前权限：{isAdmin ? '规则管理' : '只读'}
        </span>
      </div>

      <div className="flex flex-col gap-4 lg:flex-row lg:items-start">
        {/* 维度轨道：选中态由 aria-pressed 与左侧色条共同表达。 */}
        <div
          data-testid="rule-engine-dimension-chips"
          role="group"
          aria-label="监控维度"
          className={`shrink-0 overflow-hidden ${CARD_CLASS} lg:w-[200px]`}
        >
          {dimensions.map((dimension) => {
            const isSelected = dimension.id === selectedDim.id;
            const Icon = DIMENSION_ICONS[dimension.id] ?? Building2;
            const linked = dimension.dataSources.filter((source) => source.linked).length;
            return (
              <button
                key={dimension.id}
                type="button"
                data-testid={`rule-engine-dimension-${dimension.id}`}
                aria-pressed={isSelected}
                onClick={() => setActiveDimId(dimension.id)}
                title={
                  dimension.contentItems.length > 0
                    ? dimension.contentItems.join(' · ')
                    : undefined
                }
                className={`flex w-full items-center gap-2.5 border-l-[3px] px-3.5 py-3 text-left transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-[#004782] dark:focus-visible:ring-blue-400 ${
                  isSelected
                    ? 'border-l-[#007aff] bg-[#eef6ff] dark:border-l-blue-400 dark:bg-slate-800'
                    : 'border-l-transparent hover:bg-slate-50 dark:hover:bg-slate-800/60'
                }`}
              >
                <Icon
                  className={`h-[18px] w-[18px] shrink-0 ${
                    isSelected
                      ? 'text-[#007aff] dark:text-blue-300'
                      : 'text-slate-500 dark:text-slate-400'
                  }`}
                  aria-hidden="true"
                />
                <span className="min-w-0 flex-1">
                  <span
                    className={`block truncate text-[13px] font-semibold ${
                      isSelected
                        ? 'text-[#007aff] dark:text-blue-300'
                        : 'text-[#424751] dark:text-slate-300'
                    }`}
                  >
                    {dimension.name}
                  </span>
                  <span className="mt-0.5 block font-mono text-[11px] text-slate-500 dark:text-slate-400">
                    {linked} / {dimension.dataSources.length} 信源
                  </span>
                </span>
                {!dimension.enabled && (
                  <span className="shrink-0 rounded-full border border-[#e2e8f0] bg-slate-100 px-1.5 py-0.5 text-[10px] font-bold text-slate-500 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-400">
                    已停用
                  </span>
                )}
              </button>
            );
          })}
        </div>

        <div className="min-w-0 flex-1 space-y-4">
          <section className={`${CARD_CLASS} p-4 sm:p-6`}>
            <ImpactCertaintyMatrix />
          </section>

          {/* 维度头卡：归属、规则版本、启停与信源在同一个位置自证。 */}
          <section
            data-testid="rule-engine-scope-dimension"
            data-dimension={selectedDim.id}
            aria-labelledby="rule-engine-dimension-title"
            className={`${CARD_CLASS} space-y-4 p-4 sm:p-6`}
          >
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div className="min-w-0">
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
                        ? 'border-blue-200 bg-blue-50 text-[#004782] dark:border-blue-900 dark:bg-blue-950/40 dark:text-blue-300'
                        : 'border-slate-200 bg-slate-100 text-slate-500 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-400'
                    }`}
                  >
                    {selectedDim.enabled ? '启用' : '已停用'}
                  </span>
                  <span className="font-mono text-[11px] font-bold text-slate-400 dark:text-slate-500">
                    ID: {selectedDim.ruleId}
                  </span>
                </div>
                <p className="mt-1 text-[11.5px] leading-relaxed text-slate-500 dark:text-slate-400">
                  {selectedDim.contentItems.length > 0
                    ? selectedDim.contentItems.join(' · ')
                    : selectedDim.name}
                </p>
              </div>
              <label className="relative inline-flex shrink-0 cursor-pointer items-center">
                <input
                  type="checkbox"
                  aria-label={`${selectedDim.name} 启用状态`}
                  checked={selectedDim.enabled}
                  onChange={() => {
                    if (isAdmin) void onToggleDimension(selectedDim.id);
                  }}
                  disabled={!isAdmin}
                  className="peer sr-only"
                />
                <div className="h-5 w-9 rounded-full bg-slate-200 after:absolute after:left-[2px] after:top-[2px] after:h-4 after:w-4 after:rounded-full after:border after:border-slate-300 after:bg-white after:content-[''] after:transition-all peer-checked:bg-[#004782] peer-checked:after:translate-x-full peer-checked:after:border-white peer-focus:outline-none peer-disabled:opacity-60 dark:bg-slate-700"></div>
              </label>
            </div>

            <div
              data-testid="rule-engine-source-strip"
              className="flex flex-wrap items-center gap-x-6 gap-y-2 border-t border-slate-100 pt-3 text-[13px] dark:border-slate-800"
            >
              {linkedSources.map((source) => {
                const SourceIcon = SOURCE_ICONS[source.code] ?? Database;
                const enabled = source.enabled === true;
                return (
                  <span
                    key={source.code}
                    className="inline-flex items-center gap-1.5 text-slate-700 dark:text-slate-200"
                  >
                    <span
                      aria-hidden="true"
                      className={`h-2 w-2 shrink-0 rounded-full ${
                        enabled
                          ? 'bg-emerald-500'
                          : 'bg-slate-300 dark:bg-slate-600'
                      }`}
                    />
                    <SourceIcon
                      className="h-4 w-4 shrink-0 text-slate-500 dark:text-slate-400"
                      aria-hidden="true"
                    />
                    <span className="truncate">{displaySourceName(source.name)}</span>
                    {!enabled && (
                      <span className="text-[11px] text-slate-400 dark:text-slate-500">
                        已停用
                      </span>
                    )}
                  </span>
                );
              })}
              {linkedSources.length === 0 && (
                <span className="text-slate-500 dark:text-slate-400">
                  无已接入信源，当前不会产生提醒
                </span>
              )}
            </div>
          </section>

          <section className={`${CARD_CLASS} p-4 sm:p-6`}>
            <ImpactMechanismTable policies={selectedDim.impactPolicies} />
          </section>

          {selectedDim.forcedRules.length > 0 && (
            <section className={`${CARD_CLASS} p-4 sm:p-6`}>
              <DimensionExceptions
                dimensionName={selectedDim.name}
                rules={selectedDim.forcedRules}
              />
            </section>
          )}

          <details
            data-testid="rule-engine-explainers-details"
            className={`${CARD_CLASS} p-4 sm:p-6`}
          >
            <summary className="cursor-pointer select-none text-[14px] font-bold text-[#101d28] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#004782] dark:text-white">
              模型说明
            </summary>
            <div className="mt-3">
              <RuleEngineExplainers embedded />
            </div>
          </details>
        </div>
      </div>
    </div>
  );
};
