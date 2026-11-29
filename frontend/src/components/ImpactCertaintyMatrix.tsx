import React from 'react';
import {
  Building2,
  CircleMinus,
  Globe2,
  Info,
  LayoutGrid,
  Map,
  MapPin,
  OctagonAlert,
  Package,
  TriangleAlert,
} from 'lucide-react';
import type {LucideIcon} from 'lucide-react';

/**
 * 规则引擎 v2 双轴矩阵：影响强度 × 关联确定性。
 *
 * 与具体监控维度无关：所有事件共用同一套定档规则，矩阵只展示
 * 「影响档位 × 确定性上限 → 最终等级」的映射，不承载任何真实事件落点。
 */

export const IMPACT_ORDER = ['critical', 'high', 'medium', 'low'] as const;
export const CERTAINTY_ORDER = [
  'entity_exact',
  'site_district',
  'site_region',
  'product_industry',
  'macro',
] as const;

export type ImpactKey = (typeof IMPACT_ORDER)[number];
export type CertaintyKey = (typeof CERTAINTY_ORDER)[number];

export const CERTAINTY_LABELS: Record<CertaintyKey, string> = {
  entity_exact: '主体精确',
  site_district: '区县精确',
  site_region: '省市',
  product_industry: '产品 / 行业',
  macro: '国家 / 币种',
};

export const IMPACT_LEVEL: Record<ImpactKey, string> = {
  critical: 'P1',
  high: 'P2',
  medium: 'P3',
  low: 'P4',
};

/** 影响强度四档的中文名；与详情页既有译名一致，界面不再出现英文档位。 */
export const IMPACT_LABELS: Record<ImpactKey, string> = {
  critical: '严重',
  high: '高',
  medium: '中',
  low: '低',
};

/** 四档的统一线性图标：矩阵行标签与机制表档位列共用。 */
export const IMPACT_ICONS: Record<ImpactKey, LucideIcon> = {
  critical: OctagonAlert,
  high: TriangleAlert,
  medium: Info,
  low: CircleMinus,
};

/** 四档图标与文字的颜色；浅色/深色共用一套语义色。 */
export const IMPACT_TEXT_CLASS: Record<ImpactKey, string> = {
  critical: 'text-red-600 dark:text-red-300',
  high: 'text-amber-600 dark:text-amber-300',
  medium: 'text-blue-600 dark:text-blue-300',
  low: 'text-slate-400 dark:text-slate-400',
};

/** 五档关联确定性的轴图标。 */
export const CERTAINTY_ICONS: Record<CertaintyKey, LucideIcon> = {
  entity_exact: Building2,
  site_district: MapPin,
  site_region: Map,
  product_industry: Package,
  macro: Globe2,
};

/** 把后端/接口返回的档位键翻成中文；未知值原样返回，避免吞掉数据。 */
export function impactLabel(value: unknown): string {
  if (typeof value !== 'string') return '—';
  return IMPACT_LABELS[value as ImpactKey] ?? value;
}

const LEVEL_RANK: Record<string, number> = {P1: 1, P2: 2, P3: 3, P4: 4};

export const DEFAULT_CEILINGS: Record<CertaintyKey, string> = {
  entity_exact: 'P1',
  site_district: 'P2',
  site_region: 'P3',
  product_industry: 'P3',
  macro: 'P4',
};

/** 某确定性档位的上限：全局配置优先，缺省回落默认表，未知键回落 P4（与后端一致） */
export function resolveCeiling(
  certainty: string,
  ceilings?: Record<string, string> | null,
): string {
  return ceilings?.[certainty] ?? DEFAULT_CEILINGS[certainty as CertaintyKey] ?? 'P4';
}

const LEVEL_CLASS: Record<string, string> = {
  P1: 'bg-red-100 text-red-600 dark:bg-red-950/40 dark:text-red-300',
  P2: 'bg-amber-100 text-amber-700 dark:bg-amber-950/40 dark:text-amber-300',
  P3: 'bg-blue-50 text-blue-700 dark:bg-blue-950/40 dark:text-blue-300',
  P4: 'bg-slate-100 text-slate-500 dark:bg-slate-800 dark:text-slate-400',
};

export interface ImpactCertaintyMatrixProps {
  /** 确定性上限；缺省使用模型默认值，不随维度变化 */
  certaintyCeilings?: Record<string, string>;
}

export function resolveLevel(impact: string, ceiling: string): string {
  // 未知 impact 按 medium 兜底，与后端 resolve_level_v2 保持一致。
  const impactLevel = IMPACT_LEVEL[impact as ImpactKey] ?? 'P3';
  const ceilingLevel = ceiling in LEVEL_RANK ? ceiling : 'P4';
  return LEVEL_RANK[impactLevel] >= LEVEL_RANK[ceilingLevel]
    ? impactLevel
    : ceilingLevel;
}

export const ImpactCertaintyMatrix: React.FC<ImpactCertaintyMatrixProps> = ({
  certaintyCeilings,
}) => {
  const ceilings = {...DEFAULT_CEILINGS, ...(certaintyCeilings ?? {})};

  return (
    <section data-testid="impact-certainty-matrix" className="min-w-0">
      <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
        <h2 className="inline-flex items-center gap-2 text-[15px] font-bold text-[#101d28] dark:text-white">
          <LayoutGrid className="h-4 w-4 text-slate-700 dark:text-slate-200" aria-hidden="true" />
          规则核心
        </h2>
        <p className="text-[12px] text-slate-500 dark:text-slate-400">
          影响强度 × 关联确定性
        </p>
      </div>

      <div className="mt-4 overflow-x-auto">
        <div
          className="grid min-w-[620px] gap-1"
          style={{gridTemplateColumns: '76px repeat(5, minmax(0, 1fr))'}}
        >
          <div aria-hidden="true" />
          {CERTAINTY_ORDER.map((certainty) => {
            const Icon = CERTAINTY_ICONS[certainty];
            return (
              <div
                key={certainty}
                className="flex items-center justify-center gap-1.5 pb-2 text-center"
              >
                <Icon
                  className="h-3.5 w-3.5 shrink-0 text-slate-500 dark:text-slate-400"
                  aria-hidden="true"
                />
                <span className="truncate text-[11px] font-bold text-[#101d28] dark:text-white">
                  {CERTAINTY_LABELS[certainty]}
                </span>
              </div>
            );
          })}
          {IMPACT_ORDER.map((impact) => {
            const RowIcon = IMPACT_ICONS[impact];
            return (
              <React.Fragment key={impact}>
                <div className="flex items-center gap-1.5">
                  <RowIcon
                    className={`h-4 w-4 shrink-0 ${IMPACT_TEXT_CLASS[impact]}`}
                    aria-hidden="true"
                  />
                  <b
                    className={`truncate text-[12px] font-bold ${IMPACT_TEXT_CLASS[impact]}`}
                  >
                    {impactLabel(impact)}
                  </b>
                </div>
                {CERTAINTY_ORDER.map((certainty) => {
                  const level = resolveLevel(impact, ceilings[certainty]);
                  return (
                    <div
                      key={`${impact}-${certainty}`}
                      data-testid={`impact-cell-${impact}-${certainty}`}
                      aria-label={`${impactLabel(impact)} × ${CERTAINTY_LABELS[certainty]} = ${level}`}
                      className={`flex items-center justify-center rounded-[2px] py-2.5 text-center font-mono text-[12px] font-semibold ${
                        LEVEL_CLASS[level]
                      }`}
                    >
                      {level}
                    </div>
                  );
                })}
              </React.Fragment>
            );
          })}
        </div>
      </div>
    </section>
  );
};
