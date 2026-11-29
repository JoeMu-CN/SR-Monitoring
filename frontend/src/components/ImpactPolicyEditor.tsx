import React from 'react';
import {CERTAINTY_LABELS, impactLabel} from './ImpactCertaintyMatrix';
import {DEFAULT_CERTAINTY_CEILINGS, useRuleEngineContext} from './RuleEngineContext';

/**
 * 规则引擎 v2 配置编辑器：只编辑两轴参数。
 *
 * 影响强度四档的代表因子，关联确定性五档的等级上限；机制本身由维度策略代码
 * 声明，不在页面里自由编辑。
 */

const IMPACT_BANDS = ['critical', 'high', 'medium', 'low'] as const;
const CERTAINTY_KEYS = [
  'entity_exact',
  'site_district',
  'site_region',
  'product_industry',
  'macro',
] as const;
const LEVELS = ['P1', 'P2', 'P3', 'P4'] as const;

/** 四档名称沿用等级配色：严重=红、高=琥珀黄、中=蓝、低=灰。 */
const BAND_TEXT: Record<string, string> = {
  critical: 'text-red-600 dark:text-red-300',
  high: 'text-amber-700 dark:text-amber-300',
  medium: 'text-blue-700 dark:text-blue-300',
  low: 'text-slate-500 dark:text-slate-400',
};

export const ImpactPolicyEditor: React.FC = () => {
  const {draft, updateDraft, mode, dimension} = useRuleEngineContext();
  const disabled = mode !== 'config';
  const policies = dimension?.impactPolicies ?? [];

  /** 该档位的代表因子：取本维度真实声明的机制行（同档最多两行，用「、」连接） */
  const bandFactor = (band: string): string => {
    const factors = Array.from(
      new Set(
        policies
          .filter((row) => row.band === band && row.factor.trim() !== '')
          .map((row) => row.factor),
      ),
    );
    return factors.length > 0 ? factors.slice(0, 2).join('、') : '—';
  };

  const setCeiling = (key: string, level: string) => {
    updateDraft({
      certaintyCeilings: {...(draft.certaintyCeilings ?? {}), [key]: level},
    });
  };

  return (
    <section data-testid="rule-engine-scoring-editor" className="space-y-5">
      <div className="space-y-2">
        <h3 className="text-[13px] font-bold text-[#424751] dark:text-slate-300">
          影响强度
        </h3>
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
          {IMPACT_BANDS.map((band) => (
            <div
              key={band}
              className="rounded-xl border border-slate-200 bg-[#f8fafc] p-2 dark:border-slate-700 dark:bg-slate-950/40"
            >
              <b
                className={`block text-[11.5px] font-bold ${
                  BAND_TEXT[band] ?? 'text-[#101d28] dark:text-white'
                }`}
              >
                {impactLabel(band)}
              </b>
              <span className="mt-1 block text-[10px] text-slate-500 dark:text-slate-400">
                {bandFactor(band)}
              </span>
            </div>
          ))}
        </div>
      </div>

      <div className="space-y-2">
        <h3 className="text-[13px] font-bold text-[#424751] dark:text-slate-300">
          关联确定性上限
        </h3>
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-5">
          {CERTAINTY_KEYS.map((key) => (
            <label
              key={key}
              className="rounded-xl border border-slate-200 bg-[#f8fafc] p-2 dark:border-slate-700 dark:bg-slate-950/40"
            >
              <span className="block text-[11.5px] font-bold text-[#101d28] dark:text-white">
                {CERTAINTY_LABELS[key]}
              </span>
              <select
                aria-label={`${CERTAINTY_LABELS[key]}上限`}
                value={draft.certaintyCeilings?.[key] ?? DEFAULT_CERTAINTY_CEILINGS[key] ?? 'P4'}
                disabled={disabled}
                onChange={(event) => setCeiling(key, event.target.value)}
                className="mt-1 w-full rounded-md border border-slate-200 bg-white px-1.5 py-0.5 font-mono text-[12px] font-bold text-[#101d28] disabled:opacity-60 dark:border-slate-700 dark:bg-slate-900 dark:text-white"
              >
                {LEVELS.map((level) => (
                  <option key={level} value={level}>
                    {level}
                  </option>
                ))}
              </select>
            </label>
          ))}
        </div>
      </div>
    </section>
  );
};
