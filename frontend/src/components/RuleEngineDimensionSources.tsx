import React from 'react';
import type {MonitoringDimension} from '../types';
import {displaySourceName} from '../sourceDisplay';

interface RuleEngineDimensionSourcesProps {
  dimension: MonitoringDimension;
}

/**
 * 维度引用的信息源分类（只读）。
 *
 * 这里只回答「这个维度由哪些信源供数」：信源名 + 启停状态。
 * 采集量、最近采集时间等属于信息源控制台的职责，不在规则页面展示。
 */
export const RuleEngineDimensionSources: React.FC<RuleEngineDimensionSourcesProps> = ({
  dimension,
}) => {
  const linkedSources = dimension.dataSources.filter((source) => source.linked);

  return (
    <section
      data-testid="rule-engine-dimension-sources"
      className="rounded-xl border border-slate-200 bg-[#f8fafc] p-3 dark:border-slate-800 dark:bg-slate-950/40"
    >
      <h3 className="mb-2 text-[12px] font-bold text-[#424751] dark:text-slate-300">
        引用信息源
      </h3>

      {linkedSources.length === 0 && (
        <p
          data-testid="rule-engine-no-linked-sources"
          className="mb-2 flex items-start gap-1.5 rounded-lg border border-amber-300 bg-amber-50 px-2 py-1.5 text-[11px] font-bold text-amber-800 dark:border-amber-800 dark:bg-amber-950/30 dark:text-amber-300"
        >
          <span className="material-symbols-outlined text-[14px] leading-none" aria-hidden="true">
            warning
          </span>
          <span>无已接入信源，当前不会产生提醒</span>
        </p>
      )}

      <div className="space-y-1.5">
        {linkedSources.map((source) => {
          const enabled = source.enabled === true;
          return (
            <div
              key={source.code}
              className="flex flex-wrap items-center justify-between gap-x-2 gap-y-1 text-[11px]"
            >
              <span className="text-pretty text-slate-700 dark:text-slate-300">
                {displaySourceName(source.name)}
              </span>
              <span
                className={`shrink-0 rounded-full px-2 py-0.5 font-bold ${
                  enabled
                    ? 'bg-emerald-100 text-emerald-700 dark:bg-emerald-900/40 dark:text-emerald-300'
                    : 'bg-slate-200 text-[#424751] dark:bg-slate-800 dark:text-slate-300'
                }`}
              >
                {enabled ? '已启用' : '已停用'}
              </span>
            </div>
          );
        })}
      </div>
    </section>
  );
};
