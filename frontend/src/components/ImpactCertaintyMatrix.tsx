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

const LEVEL_RANK: Record<string, number> = {P1: 1, P2: 2, P3: 3, P4: 4};

const DEFAULT_CEILINGS: Record<CertaintyKey, string> = {
  entity_exact: 'P1',
  site_district: 'P2',
  site_region: 'P3',
  product_industry: 'P3',
  macro: 'P4',
};

const DEFAULT_IMPACT_SCORES: Record<ImpactKey, number> = {
  critical: 90,
  high: 70,
  medium: 50,
  low: 25,
};

const LEVEL_CLASS: Record<string, string> = {
  P1: 'bg-red-500/10 text-red-600 dark:text-red-400',
  P2: 'bg-orange-500/10 text-orange-600 dark:text-orange-400',
  P3: 'bg-blue-500/10 text-blue-600 dark:text-blue-400',
  P4: 'bg-slate-500/10 text-slate-500 dark:text-slate-400',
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
    score: number;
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
  const scores = {...DEFAULT_IMPACT_SCORES, ...(impactScores ?? {})};
  const ceilings = {...DEFAULT_CEILINGS, ...(certaintyCeilings ?? {})};

  return (
    <section
      data-testid="impact-certainty-matrix"
      className="space-y-2 rounded-2xl border border-slate-200/80 bg-white/80 p-4 shadow-sm dark:border-slate-700/60 dark:bg-slate-800/60"
    >
      <h2 className="font-bold text-[15px] text-[#101d28] dark:text-white">
        影响强度 × 关联确定性
      </h2>
      <div className="overflow-x-auto">
        <div
          className="grid min-w-[620px] gap-[3px]"
          style={{gridTemplateColumns: '72px repeat(5, minmax(96px, 1fr))'}}
        >
          <div aria-hidden="true" />
          {CERTAINTY_ORDER.map((certainty) => (
            <div
              key={certainty}
              className="border-b border-slate-200/80 px-1 pb-1.5 text-center dark:border-slate-700/60"
            >
              <b className="block text-[11px] font-bold text-[#101d28] dark:text-white">
                {CERTAINTY_LABELS[certainty]}
              </b>
              <span className="block text-[10px] text-slate-500 dark:text-slate-400">
                上限 {ceilings[certainty]}
              </span>
            </div>
          ))}
          {IMPACT_ORDER.map((impact) => (
            <React.Fragment key={impact}>
              <div className="flex flex-col justify-center pr-1 text-right">
                <b className="text-[11px] font-bold text-[#101d28] dark:text-white">
                  {impact}
                </b>
                <span className="font-mono text-[10px] text-slate-500 dark:text-slate-400">
                  {scores[impact]}
                </span>
              </div>
              {CERTAINTY_ORDER.map((certainty) => {
                const level = resolveLevel(impact, ceilings[certainty]);
                const isSelected =
                  selected?.impact === impact && selected?.certainty === certainty;
                const cellPoints = points.filter(
                  (point) => point.impact === impact && point.certainty === certainty,
                );
                return (
                  <button
                    key={`${impact}-${certainty}`}
                    type="button"
                    data-testid={`impact-cell-${impact}-${certainty}`}
                    aria-label={`${impact} × ${CERTAINTY_LABELS[certainty]} = ${level}`}
                    aria-pressed={isSelected}
                    onClick={() =>
                      onSelect?.({
                        impact,
                        certainty,
                        level,
                        ceiling: ceilings[certainty],
                        score: scores[impact],
                      })
                    }
                    className={`flex min-h-[52px] cursor-pointer flex-col justify-center rounded-lg border px-1.5 py-1.5 text-left transition hover:border-slate-300 dark:hover:border-slate-600 ${
                      LEVEL_CLASS[level]
                    } ${
                      isSelected
                        ? 'border-[#007aff] ring-2 ring-[#007aff]/60'
                        : 'border-transparent'
                    }`}
                  >
                    <span className="text-[12.5px] font-extrabold leading-none">
                      {level}
                    </span>
                    {cellPoints.map((point) => (
                      <span
                        key={point.id}
                        className="mt-1 truncate text-[10px] text-slate-500 dark:text-slate-400"
                      >
                        {point.label}
                      </span>
                    ))}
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
