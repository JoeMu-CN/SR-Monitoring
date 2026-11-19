import React from 'react';
import {useReducedMotion} from 'motion/react';
import {
  CircleCheck,
  CircleDashed,
  Crosshair,
  Flag,
  Layers,
  Radio,
  Route as RouteIcon,
  ShieldAlert,
} from 'lucide-react';
import type {DimensionInputsRead, DimensionTraceRead} from '../api';
import type {MonitoringDimension} from '../types';
import {CERTAINTY_LABELS} from './ImpactCertaintyMatrix';
import {
  StageShell,
  asArray,
  asNumber,
  asOptionalNumber,
  asRecord,
  asText,
  formatMoment,
} from './RuleEnginePipeline';

/**
 * 规则引擎 v2 运行轨迹：四段叙事。
 *
 * ① 事实（信源 / 路由 / 匹配）→ ② 双轴定档（impact × certainty）→
 * ③ 上限与强制 → ④ 最终等级。旧组件的五项加法与 LLM 阶段不再出现。
 */

const MATCH_COLUMN_LABELS: Record<string, string> = {
  entity: '主体',
  location: '地点',
  product: '产品',
  country: '国家/区域',
  industry: '行业/原材料',
  currency: '结算币种',
};

const MATCH_TYPE_TO_COLUMN: Record<string, string> = {
  registry_no: 'entity',
  legal_name: 'entity',
  alias: 'entity',
  site_distance: 'location',
  site_text: 'location',
  site_region: 'location',
  product: 'product',
  country: 'country',
  industry: 'industry',
  currency: 'currency',
};

const EVENT_TYPE_LABELS: Record<string, string> = {
  weather: '天气',
  geological: '地质灾害',
  logistics: '物流',
  trade_policy: '贸易政策',
  geopolitical: '地缘政治',
  corporate: '企业经营',
  judicial: '司法',
  compliance: '合规',
  market: '市场行情',
  exchange_rate: '汇率',
  other: '其他',
};

const EVENT_SUBTYPE_LABELS: Record<string, string> = {
  weather_alert: '气象预警',
  geological_hazard: '地质灾害',
  armed_conflict: '武装冲突',
  sanctions: '制裁',
  export_control: '出口管制',
  political_instability: '政治不稳定',
  public_security: '公共安全',
  trade_tariff: '关税与一般贸易摩擦',
  regulatory_change: '监管政策变化',
  raw_material_shortage: '原材料短缺',
  transport_disruption: '运输中断',
  corporate_distress: '企业经营异常',
  judicial_case: '司法案件',
  compliance_violation: '合规违规',
  commodity_price_move: '大宗商品价格异动',
  industry_market_move: '行业行情异动',
  fx_volatility: '汇率波动',
  other: '其他',
};

const LEVEL_CLASS: Record<string, string> = {
  P1: 'bg-red-100 text-red-700 dark:bg-red-950/60 dark:text-red-300',
  P2: 'bg-amber-100 text-amber-700 dark:bg-amber-950/60 dark:text-amber-300',
  P3: 'bg-blue-100 text-[#004782] dark:bg-blue-950/60 dark:text-blue-300',
  P4: 'bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300',
};

const PIPELINE_STAGE_COUNT = 4;
const PIPELINE_SUBTITLE =
  '一条信号如何变成 P1/P2 风险：事实 → 双轴定档 → 上限与强制 → 最终等级';

export interface RuleEnginePipelineV2Props {
  dimension: MonitoringDimension;
  trace: DimensionTraceRead | null;
  traceError: string;
  inputs: DimensionInputsRead | null;
  inputsError: string;
  selectedSampleId: number | null;
  embedded?: boolean;
}

function certaintyLabel(key: string): string {
  return CERTAINTY_LABELS[key as keyof typeof CERTAINTY_LABELS] ?? (key || '—');
}

export const RuleEnginePipelineV2: React.FC<RuleEnginePipelineV2Props> = ({
  dimension,
  trace,
  traceError,
  inputs,
  inputsError,
  selectedSampleId,
  embedded = false,
}) => {
  const reduceMotion = useReducedMotion() === true;

  if (traceError) {
    return (
      <section
        role="alert"
        data-testid="rule-engine-pipeline"
        data-embedded={embedded ? 'true' : 'false'}
        className={`min-w-0 border-red-200 bg-red-50 text-[12px] text-red-700 dark:border-red-900 dark:bg-red-950/30 dark:text-red-300 ${
          embedded ? 'rounded-xl border p-3' : 'rounded-2xl border p-4'
        }`}
      >
        运行轨迹加载失败：{traceError}
      </section>
    );
  }

  if (trace === null) {
    return (
      <section
        data-testid="rule-engine-pipeline"
        data-available="false"
        data-embedded={embedded ? 'true' : 'false'}
        className={
          embedded
            ? 'min-w-0'
            : 'min-w-0 rounded-2xl border border-slate-200/80 bg-white/80 p-4 shadow-sm dark:border-slate-700/60 dark:bg-slate-800/60'
        }
      >
        <h2 className="text-[15px] font-bold text-[#101d28] dark:text-white">
          {embedded ? '运行轨迹' : '规则运行流水线'}
        </h2>
        <p className="mt-2 text-[12px] text-slate-400 dark:text-slate-500">
          运行轨迹加载中…
        </p>
      </section>
    );
  }

  const available = trace.available === true;
  const event = trace.event ?? null;
  const routing = trace.routing ?? null;
  const match = trace.match ?? null;
  const score = trace.score ?? null;
  const detail = asRecord(score?.detail);

  const observedSources = asArray<{
    code?: unknown;
    name?: unknown;
    signal_count?: unknown;
    latest_at?: unknown;
  }>(inputs?.observed);
  const declaredTotal = asNumber(inputs?.declared_total, 0);
  const declaredLinked = asNumber(inputs?.declared_linked, 0);
  const declaredEnabled = asNumber(inputs?.declared_enabled, 0);

  const rawEventType = asText(event?.event_type);
  const rawEventSubtype = asText(event?.event_subtype);
  const eventTypeLabel = available
    ? EVENT_TYPE_LABELS[rawEventType] ?? (rawEventType || '未知事件类型')
    : '等待样例事件';
  const routingLabel = available
    ? asText(routing?.label) || '未找到接管维度'
    : '等待样例事件';

  const configuredColumns = asArray<string>(routing?.match_columns);
  const enabledColumns =
    configuredColumns.length > 0
      ? configuredColumns
      : asArray<string>(dimension?.matchColumns);
  const matchTypeText = asText(match?.match_type);
  const hitColumns = new Set(
    matchTypeText
      .split('+')
      .map((item) => item.trim())
      .map((token) => MATCH_TYPE_TO_COLUMN[token])
      .filter((column): column is string => Boolean(column)),
  );
  const evidenceCount = asArray<unknown>(match?.match_evidence).length;

  const impact = asOptionalNumber(detail.impact);
  const impactLevel = asText(detail.impact_level);
  const certainty = asText(detail.certainty);
  const ceiling = asText(detail.certainty_ceiling);
  const mechanism = asText(detail.impact_mechanism);
  const factors = asArray<string>(detail.impact_facts).filter(
    (item) => typeof item === 'string',
  );
  const baseLevel = asText(detail.base_level);
  const levelCap = asText(detail.level_cap);
  const forcedRule = asRecord(detail.forced_rule);
  const forcedName = asText(forcedRule.name);
  const finalLevel = asText(detail.final_level) || asText(score?.level);
  const total = asOptionalNumber(score?.total);

  return (
    <section
      data-testid="rule-engine-pipeline"
      data-available={available ? 'true' : 'false'}
      data-embedded={embedded ? 'true' : 'false'}
      className={
        embedded
          ? 'min-w-0'
          : 'min-w-0 rounded-2xl border border-slate-200/80 bg-white/80 p-4 shadow-sm dark:border-slate-700/60 dark:bg-slate-800/60'
      }
    >
      <header className="mb-3 flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <h2 className="text-[15px] font-bold text-[#101d28] dark:text-white">
            {embedded ? '运行轨迹' : '规则运行流水线'}
          </h2>
          <p className="mt-1 text-[11px] leading-relaxed text-slate-500 dark:text-slate-400">
            {PIPELINE_SUBTITLE}
          </p>
        </div>
        <div className="flex shrink-0 flex-wrap items-center gap-1.5">
          <span className="rounded-full border border-slate-200 bg-white px-2 py-0.5 font-mono text-[10.5px] font-bold text-slate-500 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-400">
            {PIPELINE_STAGE_COUNT} 阶段
          </span>
          <span className="rounded-full border border-slate-200 bg-white px-2 py-0.5 text-[11px] font-bold text-[#424751] dark:border-slate-700 dark:bg-slate-900 dark:text-slate-300">
            {available
              ? `真实样本${selectedSampleId ? ` #${selectedSampleId}` : '（最近一条）'}`
              : '当前无真实样本'}
          </span>
        </div>
      </header>

      <ol className="min-w-0 space-y-2.5 p-0.5">
        <StageShell
          stageId="facts"
          label="① 事实"
          icon={Radio}
          reduceMotion={reduceMotion}
          delay={0}
          isLast={false}
        >
          <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-[12px] text-slate-700 dark:text-slate-300">
            <span className="font-bold text-slate-800 dark:text-slate-100">
              {asText(event?.source_name, '来源未披露')}
            </span>
            <span className="text-slate-300 dark:text-slate-600" aria-hidden="true">
              ·
            </span>
            <span>{formatMoment(event?.published_at)}</span>
          </p>
          <p className="text-[12px] font-bold text-slate-800 dark:text-slate-100">
            {eventTypeLabel} → {routingLabel}
          </p>
          <p className="text-[11px] text-slate-500 dark:text-slate-400">
            {rawEventType || '—'}
            {rawEventSubtype
              ? ` / ${EVENT_SUBTYPE_LABELS[rawEventSubtype] ?? rawEventSubtype}`
              : ''}
            {inputsError
              ? ' · 输入健康度加载失败'
              : inputs === null
                ? ' · 输入健康度加载中'
                : ` · 已接入信源 ${declaredLinked}/${declaredTotal}（启用 ${declaredEnabled}），近 30 天有信号 ${observedSources.length} 个`}
          </p>
          {enabledColumns.length > 0 ? (
            <ul className="flex flex-wrap gap-1.5">
              {enabledColumns.map((column) => {
                const hit = hitColumns.has(column);
                return (
                  <li
                    key={column}
                    data-testid={`rule-engine-pipeline-column-${column}`}
                    data-hit={hit ? 'true' : 'false'}
                    className={`inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-[11px] font-bold ${
                      hit
                        ? 'border-[#C92A2A] bg-red-50 text-[#C92A2A] dark:border-red-500/60 dark:bg-red-950/30 dark:text-red-300'
                        : 'border-slate-200 bg-white text-slate-400 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-500'
                    }`}
                  >
                    {hit ? (
                      <CircleCheck className="h-3 w-3" aria-hidden="true" />
                    ) : (
                      <CircleDashed className="h-3 w-3" aria-hidden="true" />
                    )}
                    {MATCH_COLUMN_LABELS[column] ?? column}
                    {hit ? '（命中）' : ''}
                  </li>
                );
              })}
            </ul>
          ) : (
            <p className="text-[11px] text-slate-500 dark:text-slate-400">
              该维度未启用任何匹配柱。
            </p>
          )}
          <p className="text-[11px] text-slate-500 dark:text-slate-400">
            命中：
            {Array.from(hitColumns)
              .map((column) => MATCH_COLUMN_LABELS[column] ?? column)
              .join(' + ') || '未命中可用匹配柱'}
            {matchTypeText ? `（${matchTypeText}）` : ''}
            {evidenceCount > 0 ? ` · 证据 ${evidenceCount} 条` : ''}
          </p>
        </StageShell>

        <StageShell
          stageId="dual-axis"
          label="② 双轴定档"
          icon={Layers}
          reduceMotion={reduceMotion}
          delay={0.03}
          isLast={false}
        >
          <dl className="grid grid-cols-[72px_1fr] gap-y-1 text-[11px]">
            <dt className="text-slate-500 dark:text-slate-400">影响强度</dt>
            <dd className="text-slate-800 dark:text-slate-100">
              <b className="font-mono">{impact ?? '—'}</b>
              {impactLevel ? ` · ${impactLevel}` : ''}
            </dd>
            <dt className="text-slate-500 dark:text-slate-400">关联确定性</dt>
            <dd className="text-slate-800 dark:text-slate-100">
              {certaintyLabel(certainty)}
              {ceiling ? ` · 上限 ${ceiling}` : ''}
            </dd>
            <dt className="text-slate-500 dark:text-slate-400">机制</dt>
            <dd className="text-slate-800 dark:text-slate-100">
              {mechanism || '—'}
            </dd>
            <dt className="text-slate-500 dark:text-slate-400">因子</dt>
            <dd className="text-slate-800 dark:text-slate-100">
              {factors.length > 0 ? factors.join('、') : '—'}
            </dd>
            <dt className="text-slate-500 dark:text-slate-400">基线</dt>
            <dd className="text-slate-800 dark:text-slate-100">
              {baseLevel || '—'}
            </dd>
          </dl>
        </StageShell>

        <StageShell
          stageId="caps"
          label="③ 上限与强制"
          icon={ShieldAlert}
          reduceMotion={reduceMotion}
          delay={0.06}
          isLast={false}
        >
          <p className="text-[11px] text-slate-500 dark:text-slate-400">
            {levelCap ? `等级上限：${levelCap}` : '未命中封顶'}
          </p>
          <p className="text-[11px] text-slate-500 dark:text-slate-400">
            {forcedName ? `强制规则：${forcedName}` : '未命中强制规则'}
          </p>
        </StageShell>

        <StageShell
          stageId="level"
          label="④ 最终等级"
          icon={Flag}
          reduceMotion={reduceMotion}
          delay={0.09}
          isLast
        >
          <div className="flex flex-wrap items-baseline gap-2">
            <span
              className={`rounded-md px-2 py-0.5 text-[13px] font-bold ${
                LEVEL_CLASS[finalLevel] ?? LEVEL_CLASS.P4
              }`}
            >
              {finalLevel || '—'}
            </span>
            <span className="text-[11px] text-slate-500 dark:text-slate-400">
              影响分 {total ?? '—'}
            </span>
          </div>
        </StageShell>
      </ol>
    </section>
  );
};
