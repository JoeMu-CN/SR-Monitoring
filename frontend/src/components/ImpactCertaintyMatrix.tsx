import React from 'react';

/**
 * 规则引擎 v2 双轴矩阵：影响强度 × 关联确定性。
 *
 * 只做展示与选择，不发请求；数据由调用方从维度配置与轨迹明细映射。
 * 等级规则与后端一致：取 impact_level 与 certainty_ceiling 中更宽松者。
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

/** 某确定性档位的上限：维度配置优先，缺省回落默认表，未知键回落 P4（与后端一致） */
export function resolveCeiling(
  certainty: string,
  ceilings?: Record<string, string> | null,
): string {
  return ceilings?.[certainty] ?? DEFAULT_CEILINGS[certainty as CertaintyKey] ?? 'P4';
}

const LEVEL_CLASS: Record<string, string> = {
  P1: 'bg-red-50 text-red-600 dark:bg-red-950/40 dark:text-red-300',
  P2: 'bg-amber-50 text-amber-700 dark:bg-amber-950/40 dark:text-amber-300',
  P3: 'bg-blue-50 text-blue-700 dark:bg-blue-950/40 dark:text-blue-300',
  P4: 'bg-slate-50 text-slate-500 dark:bg-slate-800 dark:text-slate-400',
};

export interface ImpactMatrixPoint {
  id: string;
  impact: string;
  certainty: string;
  label: string;
}

export interface ImpactCertaintyMatrixProps {
  impactScores?: Record<string, number>;
  certaintyCeilings?: Record<string, string>;
  points?: ImpactMatrixPoint[];
  selected?: {impact: string; certainty: string} | null;
  onSelect?: (cell: {
    impact: string;
    certainty: string;
    level: string;
    ceiling: string;
  }) => void;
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
  impactScores,
  certaintyCeilings,
  points = [],
  selected = null,
  onSelect,
}) => {
  // impactScores 保留为兼容入参；分值不再展示，档位本身即语义。
  void impactScores;
  const ceilings = {...DEFAULT_CEILINGS, ...(certaintyCeilings ?? {})};

  return (
    <section
      data-testid="impact-certainty-matrix"
      className="rounded-xl border border-slate-200/80 bg-white/80 p-3 shadow-sm dark:border-slate-700/60 dark:bg-slate-800/60"
    >
      <h2 className="mb-2 text-[13.5px] font-bold text-[#101d28] dark:text-white">
        影响强度 × 关联确定性
      </h2>
      <div className="overflow-x-auto">
        <div
          className="mx-auto grid min-w-[560px] max-w-[640px] gap-1"
          style={{gridTemplateColumns: '56px repeat(5, minmax(0, 1fr))'}}
        >
          <div aria-hidden="true" />
          {CERTAINTY_ORDER.map((certainty) => (
            <div
              key={certainty}
              className="border-b border-slate-200/80 px-0.5 pb-1 text-center dark:border-slate-700/60"
            >
              <b className="block truncate text-[11px] font-bold text-[#101d28] dark:text-white">
                {CERTAINTY_LABELS[certainty]}
              </b>
              <span className="block text-[10px] leading-tight text-slate-500 dark:text-slate-400">
                上限 {ceilings[certainty]}
              </span>
            </div>
          ))}
          {IMPACT_ORDER.map((impact) => (
            <React.Fragment key={impact}>
              <div className="flex items-center justify-end pr-1.5">
                <b className="truncate text-[10.5px] font-bold text-[#101d28] dark:text-white">
                  {impactLabel(impact)}
                </b>
              </div>
              {CERTAINTY_ORDER.map((certainty) => {
                const level = resolveLevel(impact, ceilings[certainty]);
                const isSelected =
                  selected?.impact === impact && selected?.certainty === certainty;
                const cellPoints = points.filter(
                  (point) => point.impact === impact && point.certainty === certainty,
                );
                const firstPoint = cellPoints[0];
                return (
                  <button
                    key={`${impact}-${certainty}`}
                    type="button"
                    data-testid={`impact-cell-${impact}-${certainty}`}
                    aria-label={`${impactLabel(impact)} × ${CERTAINTY_LABELS[certainty]} = ${level}`}
                    aria-pressed={isSelected}
                    onClick={() =>
                      onSelect?.({
                        impact,
                        certainty,
                        level,
                        ceiling: ceilings[certainty],
                      })
                    }
                    className={`relative flex h-[60px] cursor-pointer flex-col items-center justify-center gap-1 rounded-lg border px-1 text-center transition hover:border-slate-300 dark:hover:border-slate-600 ${
                      LEVEL_CLASS[level]
                    } ${
                      isSelected
                        ? 'border-[#007aff] ring-2 ring-[#007aff]/50'
                        : 'border-transparent'
                    }`}
                  >
                    <span className="text-[17px] font-black leading-none">
                      {level}
                    </span>
                    {firstPoint && (
                      <span className="block max-w-full truncate text-[10px] font-semibold leading-tight text-slate-600 dark:text-slate-300">
                        {firstPoint.label}
                      </span>
                    )}
                    {cellPoints.length > 1 && (
                      <span className="absolute right-1 top-1 font-mono text-[9px] font-bold text-slate-500 dark:text-slate-400">
                        +{cellPoints.length - 1}
                      </span>
                    )}
                  </button>
                );
              })}
            </React.Fragment>
          ))}
        </div>
      </div>
    </section>
  );
};
