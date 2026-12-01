import {useEffect, useRef, useState} from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  CircleSlash,
  Database,
  Loader2,
  MinusCircle,
  ShieldAlert,
  X,
  XCircle,
} from 'lucide-react';
import {
  api,
  ApiError,
  type SourceSignalDetailRead,
  type TycDimensionFinding,
  type TycDimensionStatus,
  type TycRiskReport,
} from '../api';
import {useDialogFocus} from '../hooks/useDialogFocus';

export interface ActiveSourceSignal {
  readonly id: number;
  readonly title: string;
}

interface SourceSignalReportModalProps {
  readonly sourceId: number;
  /** 当前激活的采集记录；null 表示弹窗关闭。 */
  readonly activeSignal: ActiveSourceSignal | null;
  readonly onClose: () => void;
  readonly onRequestError: (error: ApiError) => void;
}

type DimensionGroupKey = 'hit' | 'normal' | 'empty' | 'error' | 'skipped';

interface DimensionGroupMeta {
  readonly key: DimensionGroupKey;
  readonly title: string;
  readonly icon: typeof ShieldAlert;
  readonly headingClass: string;
}

// 分组顺序即阅读顺序：先看命中，再确认正常，最后是未能取到结论的维度。
const GROUP_META: readonly DimensionGroupMeta[] = [
  {key: 'hit', title: '命中风险', icon: ShieldAlert, headingClass: 'text-[#ba1a1a] dark:text-red-300'},
  {key: 'normal', title: '未发现异常', icon: CheckCircle2, headingClass: 'text-emerald-700 dark:text-emerald-300'},
  {key: 'empty', title: '无数据记录', icon: MinusCircle, headingClass: 'text-slate-600 dark:text-slate-300'},
  {key: 'error', title: '查询失败', icon: XCircle, headingClass: 'text-[#ba1a1a] dark:text-red-300'},
  {key: 'skipped', title: '未执行', icon: CircleSlash, headingClass: 'text-amber-700 dark:text-amber-300'},
];

// 非命中分组默认折叠：它们只用于交代核查覆盖面，不与命中风险争夺阅读注意力。
const SECONDARY_GROUPS = GROUP_META.filter(({key}) => key !== 'hit');

const GROUP_BY_STATUS: Record<TycDimensionStatus, DimensionGroupKey> = {
  success: 'normal',
  empty: 'empty',
  error: 'error',
  quota_exhausted: 'skipped',
  busy: 'skipped',
};

// 状态标签：命中优先级最高；其余按维度状态。文本即状态，图标与色彩只做辅助，不单独承载语义。
const STATUS_LABEL_BY_KEY: Record<DimensionGroupKey, string> = {
  hit: '命中',
  normal: '未发现',
  empty: '无记录',
  error: '失败',
  skipped: '未执行',
};

// 折叠区里的状态词只做低饱和提示，避免未命中维度抢走主视觉。
const STATUS_TEXT_CLASS_BY_KEY: Record<DimensionGroupKey, string> = {
  hit: 'text-[#ba1a1a] dark:text-red-300',
  normal: 'text-emerald-700 dark:text-emerald-300',
  empty: 'text-slate-500 dark:text-slate-400',
  error: 'text-[#ba1a1a] dark:text-red-300',
  skipped: 'text-amber-700 dark:text-amber-300',
};

type RiskLevel = NonNullable<TycDimensionFinding['risk_level']>;

const RISK_LEVEL_BADGE_CLASS: Record<RiskLevel, string> = {
  高风险: 'bg-[#C92A2A] text-white',
  警示: 'bg-[#D97706] text-white',
  中风险: 'bg-[#2563EB] text-white',
  低风险: 'bg-[#64748B] text-white',
};

// 风险总览是“导航维度”，不当作一条独立风险；它的 summary 会提升为顶部风险概览。
const OVERVIEW_KEY = 'get_risk_overview';
const CHANGE_RECORDS_KEY = 'get_change_records';
const CASE_NO_PATTERN = /[（(]\d{4}[）)][^\s·]+号/;
const OVERVIEW_PREFIX_PATTERN = /可用专项工具获取详情[:：]\s*/;
const SURROUNDINGS_PATTERN = /周边风险[:：]\s*/;

const groupOf = (finding: TycDimensionFinding): DimensionGroupKey => (
  finding.hit ? 'hit' : GROUP_BY_STATUS[finding.status]
);

const formatDateTime = (value: string) => new Date(value).toLocaleString('zh-CN', {hour12: false});

// 后端摘要用「；」拼接多条事实：多分句拆成紧凑列表逐条阅读，单句仍保持段落形态。
const splitSummaryClauses = (summary: string): string[] => summary
  .split(/[；;]/)
  .map((clause) => clause.trim())
  .filter((clause) => clause.length > 0);

interface ChangeRecordItem {
  readonly action: '新增' | '退出' | null;
  readonly detail: string;
}

interface ChangeRecord {
  readonly title: string;
  readonly content: string;
  readonly items: readonly ChangeRecordItem[];
}

/**
 * 历史变更记录：记录之间用换行分隔，记录内部用「：」分出「日期 事项」与内容。
 * 仅当内容以「新增 / 退出」开头时才把「；」分隔的片段作为子项；名单等长文本保持整段。
 */
const parseChangeRecords = (summary: string): ChangeRecord[] => summary
  .split(/\r?\n/)
  .map((line) => line.trim())
  .filter((line) => line.length > 0)
  .map((line) => {
    const separatorIndex = line.indexOf('：');
    const title = separatorIndex >= 0 ? line.slice(0, separatorIndex).trim() : line;
    const content = separatorIndex >= 0 ? line.slice(separatorIndex + 1).trim() : '';
    const startsWithAction = /^(新增|退出)/.test(content);
    const items: ChangeRecordItem[] = startsWithAction
      ? content.split('；').map((segment) => segment.trim()).filter((segment) => segment.length > 0).map((segment) => {
        const match = segment.match(/^(新增|退出)\s*(.*)$/);
        if (match === null) return {action: null, detail: segment};
        return {action: match[1] as '新增' | '退出', detail: match[2]?.trim() ?? ''};
      })
      : [];
    return {title, content, items};
  });

const compactText = (value: string) => value.replace(/\s+/g, '');

// 摘要中的事实字段以「 · 」分隔；案号单独成段，不参与下半部分的要点展开。
const splitFields = (summary: string): string[] => summary
  .split('·')
  .map((field) => field.trim())
  .filter((field) => field.length > 0);

const stripCaseNo = (field: string) => field.replace(CASE_NO_PATTERN, '').trim();

const extractCaseNo = (summary: string): string | null => summary.match(CASE_NO_PATTERN)?.[0] ?? null;

/**
 * 证据只在能补充摘要时保留：摘要里已经出现过的条目视作重复，不再以标签形式复述一遍。
 * 同时按去空白后的文本去重，避免同一事实因排版差异重复出现。
 */
const residualEvidenceRefs = (finding: TycDimensionFinding): string[] => {
  const summary = compactText(finding.summary);
  const seen = new Set<string>();
  return finding.evidence_refs.filter((reference) => {
    const compact = compactText(reference);
    if (compact.length === 0 || seen.has(compact)) return false;
    seen.add(compact);
    return !summary.includes(compact);
  });
};

const collectResidualEvidence = (findings: readonly TycDimensionFinding[]): string[] => {
  const seen = new Set<string>();
  const references: string[] = [];
  for (const finding of findings) {
    for (const reference of residualEvidenceRefs(finding)) {
      const compact = compactText(reference);
      if (seen.has(compact)) continue;
      seen.add(compact);
      references.push(reference);
    }
  }
  return references;
};

/**
 * 风险概览的 summary 形如：
 * 「可用专项工具获取详情：开庭公告 警示 1、法院公告 警示 1；周边风险：关联企业 …」
 * 这里把它拆成「类型 + 数量」的核心风险项，以及独立的周边风险条目；解析不到时保留原句。
 */
interface OverviewItem {
  readonly label: string;
  readonly count: string | null;
}

interface OverviewContent {
  readonly items: readonly OverviewItem[];
  readonly surroundings: readonly string[];
  readonly fallback: readonly string[];
}

const splitLooseItems = (text: string, pattern: RegExp): string[] => text
  .split(pattern)
  .map((item) => item.trim())
  .filter((item) => item.length > 0);

const parseOverviewItem = (raw: string): OverviewItem | null => {
  let text = raw.trim();
  if (text.length === 0) return null;
  let count: string | null = null;
  const countMatch = text.match(/(\d+)\s*(?:条|项|个|家|次)?\s*$/);
  if (countMatch !== null) {
    count = countMatch[1] ?? null;
    text = text.slice(0, countMatch.index ?? 0).trim();
  }
  text = text.replace(/\s*(高风险|警示|中风险|低风险)\s*$/, '').trim();
  if (text.length === 0) return null;
  return {label: text, count};
};

const parseOverview = (summary: string): OverviewContent => {
  const surroundingsMatch = summary.match(SURROUNDINGS_PATTERN);
  const surroundingsStart = surroundingsMatch?.index;
  const beforeSurroundings = surroundingsStart !== undefined ? summary.slice(0, surroundingsStart) : summary;
  const surroundingsText = surroundingsStart !== undefined && surroundingsMatch !== null
    ? summary.slice(surroundingsStart + surroundingsMatch[0].length)
    : '';
  const prefixMatch = beforeSurroundings.match(OVERVIEW_PREFIX_PATTERN);
  const prefixStart = prefixMatch?.index;
  const coreText = prefixStart !== undefined && prefixMatch !== null
    ? beforeSurroundings.slice(prefixStart + prefixMatch[0].length)
    : beforeSurroundings;
  const parsedItems = splitLooseItems(coreText, /[、,，;；]/)
    .map(parseOverviewItem)
    .filter((item): item is OverviewItem => item !== null);
  const surroundings = splitLooseItems(surroundingsText, /[、;；]/);
  // 没有「可用专项工具获取详情」前缀且只得到一条无数量文本时，视为无法结构化，保留原句。
  const shouldFallback = parsedItems.length === 0
    || (prefixMatch === null && parsedItems.length === 1 && parsedItems[0]?.count === null);
  return {
    items: shouldFallback ? [] : parsedItems,
    surroundings,
    fallback: shouldFallback ? splitSummaryClauses(coreText) : [],
  };
};

type RiskOverviewData = NonNullable<TycRiskReport['overview']>;

interface AggregatedRiskStat {
  readonly riskType: string;
  readonly count: number;
}

interface RiskStatGroup {
  readonly key: string;
  readonly scope: string;
  readonly note: string | null;
  readonly stats: readonly AggregatedRiskStat[];
}

// 分组顺序即阅读顺序；周边风险额外标注关联主体来源。
const RISK_SCOPE_META = [
  {key: 'own', scope: '自身风险', note: null},
  {key: 'surrounding', scope: '周边风险', note: '（关联主体）'},
  {key: 'history', scope: '历史风险', note: null},
] as const;

// 同一 scope 内按 risk_type 合并求和；不同 scope 不跨组相加。
const groupRiskStatsByScope = (stats: RiskOverviewData['risk_stats']): RiskStatGroup[] => {
  const totals = new Map<string, Map<string, number>>();
  for (const stat of stats) {
    const scope = stat.scope.trim();
    const riskType = stat.risk_type.trim();
    if (scope.length === 0 || riskType.length === 0) continue;
    const scopeTotals = totals.get(scope) ?? new Map<string, number>();
    scopeTotals.set(riskType, (scopeTotals.get(riskType) ?? 0) + stat.count);
    totals.set(scope, scopeTotals);
  }
  return RISK_SCOPE_META
    .map((meta) => ({
      ...meta,
      stats: [...(totals.get(meta.scope)?.entries() ?? [])].map(([riskType, count]) => ({riskType, count})),
    }))
    .filter((group) => group.stats.length > 0);
};

interface CaseHitEntry {
  readonly kind: 'case';
  readonly caseNo: string;
  readonly findings: TycDimensionFinding[];
}

interface SingleHitEntry {
  readonly kind: 'single';
  readonly finding: TycDimensionFinding;
}

type HitEntry = CaseHitEntry | SingleHitEntry;

/**
 * 同一案号的司法解析 / 开庭公告 / 法院公告只讲一个案件：
 * 按首次出现顺序归并，无案号的命中项保持独立。
 */
const buildHitEntries = (findings: readonly TycDimensionFinding[]): HitEntry[] => {
  const entries: HitEntry[] = [];
  const caseIndex = new Map<string, number>();
  for (const finding of findings) {
    const caseNo = extractCaseNo(finding.summary);
    if (caseNo === null) {
      entries.push({kind: 'single', finding});
      continue;
    }
    const existingIndex = caseIndex.get(caseNo);
    if (existingIndex !== undefined) {
      const existing = entries[existingIndex];
      if (existing?.kind === 'case') existing.findings.push(finding);
      continue;
    }
    caseIndex.set(caseNo, entries.length);
    entries.push({kind: 'case', caseNo, findings: [finding]});
  }
  return entries;
};

const CAUSE_PATTERN = /(纠纷|争议|处罚|违法|违规|诉讼|仲裁|执行|事故|侵权|欠税|失信)$/;
const CAUSE_EXCLUDE_PATTERN = /(法院|公告|开庭|受理|判决|裁定|备案|记录|管理局|机关)/;

// 案由取首个可用来源：优先识别以「纠纷/处罚/执行」等结尾、且不是法院或程序性描述的字段。
const findCaseCause = (findings: readonly TycDimensionFinding[]): string | null => {
  for (const finding of findings) {
    for (const field of splitFields(finding.summary)) {
      const cleaned = stripCaseNo(field);
      if (cleaned.length > 0 && CAUSE_PATTERN.test(cleaned) && !CAUSE_EXCLUDE_PATTERN.test(cleaned)) {
        return cleaned;
      }
    }
  }
  return null;
};

interface CaseSourceFacts {
  readonly finding: TycDimensionFinding;
  readonly fields: readonly string[];
}

// 各来源只保留自己的关键字段；案号、案由和跨来源重复字段不再重复出现。
const buildCaseSourceFacts = (
  findings: readonly TycDimensionFinding[],
  cause: string | null,
): CaseSourceFacts[] => {
  const seen = new Set<string>();
  const sources: CaseSourceFacts[] = [];
  for (const finding of findings) {
    const fields = splitFields(finding.summary)
      .map(stripCaseNo)
      .filter((field) => field.length > 0)
      .filter((field) => cause === null || compactText(field) !== compactText(cause))
      .filter((field) => {
        const key = compactText(field);
        if (seen.has(key)) return false;
        seen.add(key);
        return true;
      });
    if (fields.length > 0) sources.push({finding, fields});
  }
  return sources;
};

const uniqueSourceLabels = (findings: readonly TycDimensionFinding[]): string[] => {
  const seen = new Set<string>();
  return findings
    .map((finding) => finding.name)
    .filter((name) => {
      if (seen.has(name)) return false;
      seen.add(name);
      return true;
    });
};

const RiskLevelBadge = ({level}: {readonly level: RiskLevel}) => (
  <span className={`shrink-0 rounded-md px-2 py-0.5 text-[11px] font-bold ${RISK_LEVEL_BADGE_CLASS[level]}`}>
    {level}
  </span>
);

const DimensionDiagnostics = ({
  label,
  findings,
}: {
  readonly label: string;
  readonly findings: readonly TycDimensionFinding[];
}) => {
  const evidence = collectResidualEvidence(findings);
  const keys = [...new Set(findings.map((finding) => finding.key))];
  return (
    <details className="group/evidence mt-2.5">
      <summary className="inline-flex min-h-6 cursor-pointer list-none items-center gap-1 rounded text-[11px] font-semibold text-[#727782] hover:text-[#424751] focus:outline-none focus:ring-2 focus:ring-[#007aff] dark:text-slate-400 dark:hover:text-slate-200 [&::-webkit-details-marker]:hidden">
        <ChevronDown aria-hidden="true" className="h-3 w-3 shrink-0 transition-transform group-open/evidence:rotate-180" />
        证据与字段
      </summary>
      <div className="mt-1 space-y-1 border-l border-slate-200 pl-3 text-[11px] leading-relaxed text-[#727782] dark:border-slate-700 dark:text-slate-400">
        {evidence.length > 0 && (
          <ul aria-label={`${label}证据引用`} className="space-y-0.5">
            {evidence.map((reference) => (
              <li key={reference} className="break-words">
                <span aria-hidden="true" className="mr-1">·</span>
                {reference}
              </li>
            ))}
          </ul>
        )}
        <p className="break-all font-mono text-[10px] text-slate-400 dark:text-slate-500">技术字段：{keys.join(' · ')}</p>
      </div>
    </details>
  );
};

// 同一案号的多个来源合并为一条「案件」：案号 + 案由 + 来源标签 + 去重后的各来源字段。
const CaseHitRow = ({entry}: {readonly entry: CaseHitEntry}) => {
  const cause = findCaseCause(entry.findings);
  const sources = buildCaseSourceFacts(entry.findings, cause);
  const sourceLabels = uniqueSourceLabels(entry.findings);
  return (
    <li data-testid="source-signal-case-group" className="p-4">
      <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
        <h4 className="break-all font-mono text-sm font-bold text-[#101d28] dark:text-white">{entry.caseNo}</h4>
        {cause !== null && (
          <span className="break-words text-xs font-semibold text-[#727782] dark:text-slate-400">{cause}</span>
        )}
      </div>
      <p className="mt-1 text-[11px] text-[#727782] dark:text-slate-400">来源：{sourceLabels.join(' · ')}</p>
      <div
        data-testid="source-signal-dimension-summary"
        className="mt-2 whitespace-pre-wrap break-words text-balance text-sm leading-relaxed text-[#424751] dark:text-slate-300"
      >
        <div className="space-y-1.5">
          {sources.map(({finding, fields}) => (
            <div key={finding.key} className="grid gap-x-3 gap-y-0.5 sm:grid-cols-[4.5rem_minmax(0,1fr)]">
              <span className="text-[11px] font-semibold text-[#727782] dark:text-slate-400">{finding.name}</span>
              <span className="break-words">{fields.join(' · ')}</span>
            </div>
          ))}
        </div>
      </div>
      <DimensionDiagnostics label={entry.caseNo} findings={entry.findings} />
    </li>
  );
};

// 历史变更记录：一条记录一个块；「新增 / 退出」在块内作为子项，名单等长文本保持整段。
const ChangeRecordsSummary = ({summary}: {readonly summary: string}) => {
  const records = parseChangeRecords(summary);
  return (
    <div
      data-testid="source-signal-dimension-summary"
      className="mt-2 whitespace-pre-wrap break-words text-balance text-sm leading-relaxed text-[#424751] dark:text-slate-300"
    >
      <div className="space-y-2">
        {records.map((record, index) => (
          <section
            key={`${index}-${record.title}`}
            data-testid="source-signal-change-record"
            className="rounded-lg border border-slate-100 bg-slate-50/70 px-3 py-2 dark:border-slate-800 dark:bg-slate-800/40"
          >
            <h5 className="break-words text-xs font-bold text-[#101d28] dark:text-slate-200">{record.title}</h5>
            {record.items.length > 0 ? (
              <ul className="mt-1 space-y-1">
                {record.items.map((item, itemIndex) => (
                  <li
                    key={`${itemIndex}-${item.detail}`}
                    data-testid="source-signal-change-item"
                    className="flex gap-2 break-words text-sm leading-relaxed"
                  >
                    {item.action !== null && (
                      <span className={`shrink-0 text-[11px] font-bold ${item.action === '新增' ? 'text-emerald-700 dark:text-emerald-300' : 'text-[#ba1a1a] dark:text-red-300'}`}>
                        {item.action}
                      </span>
                    )}
                    <span>{item.detail}</span>
                  </li>
                ))}
              </ul>
            ) : record.content.length > 0 ? (
              <p className="mt-1 whitespace-pre-wrap break-words text-sm leading-relaxed text-[#424751] dark:text-slate-300">{record.content}</p>
            ) : null}
          </section>
        ))}
      </div>
    </div>
  );
};

// 无案号的命中项保持独立：等级徽标 + 中文名占主视线，摘要只讲事实。
const SingleHitRow = ({finding}: {readonly finding: TycDimensionFinding}) => {
  const clauses = splitSummaryClauses(finding.summary);
  const isChangeRecords = finding.key === CHANGE_RECORDS_KEY;
  return (
    <li className="p-4">
      <div className="flex flex-wrap items-center gap-2">
        {finding.risk_level !== null && <RiskLevelBadge level={finding.risk_level} />}
        <h4 className="min-w-0 break-words text-sm font-bold text-[#101d28] dark:text-white">{finding.name}</h4>
      </div>
      {isChangeRecords ? (
        <ChangeRecordsSummary summary={finding.summary} />
      ) : clauses.length > 1 ? (
        <div
          data-testid="source-signal-dimension-summary"
          className="mt-2 whitespace-pre-wrap break-words text-balance text-sm leading-relaxed text-[#424751] dark:text-slate-300"
        >
          <ul className="space-y-1">
            {clauses.map((clause, index) => (
              <li key={`${index}-${clause}`} className="flex gap-2 break-words">
                <span aria-hidden="true" className="mt-[0.5em] h-1 w-1 shrink-0 rounded-full bg-slate-300 dark:bg-slate-600" />
                <span>{clause}</span>
              </li>
            ))}
          </ul>
        </div>
      ) : (
        <p
          data-testid="source-signal-dimension-summary"
          className="mt-2 whitespace-pre-wrap break-words text-balance text-sm leading-relaxed text-[#424751] dark:text-slate-300"
        >
          {clauses[0] ?? finding.summary}
        </p>
      )}
      <DimensionDiagnostics label={finding.name} findings={[finding]} />
    </li>
  );
};

// 非命中维度：单行标题 + 状态词 + 一句事实，不加卡片、不加胶囊。
const SecondaryDimensionRow = ({finding, group}: {readonly finding: TycDimensionFinding; readonly group: DimensionGroupKey}) => (
  <li className="py-2 first:pt-0 last:pb-0">
    <div className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5">
      <span className="break-words text-[13px] font-bold text-[#424751] dark:text-slate-200">{finding.name}</span>
      <span className={`text-[11px] font-bold ${STATUS_TEXT_CLASS_BY_KEY[group]}`}>{STATUS_LABEL_BY_KEY[group]}</span>
    </div>
    <p className="mt-0.5 whitespace-pre-wrap break-words text-xs leading-relaxed text-[#727782] dark:text-slate-400">{finding.summary}</p>
  </li>
);

const RiskOverview = ({
  overview,
  summary,
}: {
  readonly overview?: RiskOverviewData | null;
  readonly summary: string;
}) => {
  const hasStructuredOverview = overview !== undefined
    && overview !== null
    && (overview.risk_stats.length > 0 || overview.related_subjects.length > 0);
  const riskGroups = hasStructuredOverview ? groupRiskStatsByScope(overview.risk_stats) : [];
  const relatedSubjects = hasStructuredOverview ? overview.related_subjects : [];
  const fallbackContent = parseOverview(summary);

  return (
    <section
      data-testid="source-signal-report-overview"
      aria-label="风险概览"
      className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-700 dark:bg-slate-900"
    >
      <h3 className="text-sm font-bold text-[#ba1a1a] dark:text-red-300">风险概览</h3>
      {hasStructuredOverview ? (
        <>
          {riskGroups.length > 0 && (
            <div data-testid="source-signal-report-overview-items" className="mt-2 space-y-3">
              {riskGroups.map((group) => {
                const groupLabel = `${group.scope}${group.note ?? ''}`;
                return (
                  <section
                    key={group.key}
                    data-testid={`source-signal-report-overview-scope-${group.key}`}
                    aria-label={groupLabel}
                  >
                    <h4 className="flex flex-wrap items-baseline gap-1 text-[11px] font-bold text-[#727782] dark:text-slate-400">
                      {group.scope}
                      {group.note !== null && <span className="font-normal">{group.note}</span>}
                    </h4>
                    <ul className="mt-1 grid grid-cols-2 gap-x-6">
                      {group.stats.map(({riskType, count}) => (
                        <li key={riskType} className="flex items-baseline justify-between gap-3 border-b border-slate-100 py-2 dark:border-slate-800">
                          <span className="break-words text-sm font-semibold text-[#101d28] dark:text-slate-200">{riskType}</span>
                          <span className="shrink-0 text-right font-mono text-sm font-bold text-[#424751] dark:text-slate-200">{count}</span>
                        </li>
                      ))}
                    </ul>
                  </section>
                );
              })}
            </div>
          )}
          {relatedSubjects.length > 0 && (
            <div
              data-testid="source-signal-report-overview-surroundings"
              className="mt-3 border-t border-slate-100 pt-2 dark:border-slate-800"
            >
              <p className="text-[11px] font-bold text-[#727782] dark:text-slate-400">关联主体</p>
              <ul className="mt-1 space-y-2">
                {relatedSubjects.map((subject) => (
                  <li key={subject.name} className="min-w-0">
                    <p className="break-words text-sm font-bold text-[#101d28] dark:text-slate-200">{subject.name}</p>
                    {subject.risk_types.length > 0 && (
                      <p className="mt-0.5 break-words text-[11px] leading-relaxed text-[#727782] dark:text-slate-400">
                        {subject.risk_types.join(' · ')}
                      </p>
                    )}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </>
      ) : (
        <>
          {fallbackContent.items.length > 0 ? (
            <ul data-testid="source-signal-report-overview-items" className="mt-2 divide-y divide-slate-100 dark:divide-slate-800">
              {fallbackContent.items.map((item, index) => (
                <li key={`${index}-${item.label}`} className="flex items-baseline justify-between gap-3 py-1.5">
                  <span className="break-words text-sm font-semibold text-[#101d28] dark:text-slate-200">{item.label}</span>
                  {item.count !== null && (
                    <span className="shrink-0 text-xs text-[#727782] dark:text-slate-400">
                      <span className="font-mono text-sm font-bold text-[#424751] dark:text-slate-200">{item.count}</span> 项
                    </span>
                  )}
                </li>
              ))}
            </ul>
          ) : (
            <ul className="mt-2 space-y-1">
              {fallbackContent.fallback.map((clause, index) => (
                <li key={`${index}-${clause}`} className="flex gap-2 break-words text-xs leading-relaxed text-[#424751] dark:text-slate-300">
                  <span aria-hidden="true" className="text-slate-300 dark:text-slate-600">·</span>
                  <span>{clause}</span>
                </li>
              ))}
            </ul>
          )}
          {fallbackContent.surroundings.length > 0 && (
            <div className="mt-3 border-t border-slate-100 pt-2 dark:border-slate-800">
              <p className="text-[11px] font-bold text-[#727782] dark:text-slate-400">周边风险</p>
              <ul data-testid="source-signal-report-overview-surroundings" className="mt-1 space-y-0.5">
                {fallbackContent.surroundings.map((text, index) => (
                  <li key={`${index}-${text}`} className="flex gap-2 break-words text-xs leading-relaxed text-[#727782] dark:text-slate-400">
                    <span aria-hidden="true" className="text-slate-300 dark:text-slate-600">·</span>
                    <span>{text}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </>
      )}
    </section>
  );
};

export const ReportBody = ({report, truncated}: {readonly report: TycRiskReport; readonly truncated: boolean}) => {
  const allHitFindings = report.dimensions.filter((finding) => finding.hit);
  const hitFindings = allHitFindings.filter((finding) => finding.key !== OVERVIEW_KEY);
  const hitEntries = buildHitEntries(hitFindings);
  const overviewFinding = report.dimensions.find((finding) => finding.key === OVERVIEW_KEY);
  const overviewSummary = overviewFinding?.summary ?? '';
  const hasStructuredOverview = report.overview !== undefined
    && report.overview !== null
    && (report.overview.risk_stats.length > 0 || report.overview.related_subjects.length > 0);
  const hasTextOverview = overviewFinding !== undefined
    && overviewFinding.hit
    && overviewSummary.trim().length > 0;
  const normalCount = report.dimensions.filter((finding) => (
    finding.key !== OVERVIEW_KEY && !finding.hit && finding.status === 'success'
  )).length;
  const secondaryGroups = SECONDARY_GROUPS
    .map((meta) => ({
      meta,
      findings: report.dimensions.filter((finding) => (
        finding.key !== OVERVIEW_KEY && groupOf(finding) === meta.key
      )),
    }))
    .filter(({findings}) => findings.length > 0);
  const coverageText = [
    `共 ${report.dimensions.length} 项`,
    ...secondaryGroups.map(({meta, findings}) => `${STATUS_LABEL_BY_KEY[meta.key]} ${findings.length}`),
  ].join(' · ');
  const verdict = allHitFindings.length > 0
    ? {
      text: `命中 ${allHitFindings.length} 个核查维度`,
      className: 'bg-[#ffdad6] text-[#93000a] dark:bg-red-950/60 dark:text-red-200',
    }
    : normalCount > 0
      ? {text: '未发现风险', className: 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-300'}
      : {text: '未取得有效结论', className: 'bg-amber-100 text-amber-800 dark:bg-amber-950/60 dark:text-amber-200'};

  return (
    <div className="space-y-4">
      {truncated && (
        <p className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-200">
          原始报告过大，正文已截断；以下为已保留的报告内容。
        </p>
      )}

      {/* 结论层：只回答三个问题——核查谁、命中多少项、什么时候出的报告。 */}
      <section aria-label="报告结论" className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-700 dark:bg-slate-900">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0">
            <p className="text-[11px] font-bold text-[#727782] dark:text-slate-400">核查主体</p>
            <h3 className="mt-0.5 break-words text-lg font-bold leading-snug text-[#101d28] dark:text-white">{report.company_name}</h3>
            <p className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-[#727782] dark:text-slate-400">
              <span className="break-all font-mono">{report.supplier_code}</span>
              <span aria-hidden="true">·</span>
              <span className="break-all font-mono">{report.credit_code ?? '信用代码未提供'}</span>
              <span aria-hidden="true">·</span>
              <span>{report.reg_status ?? '登记状态未提供'}</span>
            </p>
          </div>
          <span className={`shrink-0 rounded-full px-3 py-1 text-xs font-bold ${verdict.className}`}>{verdict.text}</span>
        </div>
        <dl className="mt-4 grid grid-cols-2 gap-3 border-t border-slate-200 pt-3 dark:border-slate-700">
          <div className="min-w-0">
            <dt className="text-[11px] font-bold text-[#727782] dark:text-slate-400">命中风险</dt>
            <dd className={`mt-0.5 font-mono text-base font-bold ${allHitFindings.length > 0 ? 'text-[#ba1a1a] dark:text-red-300' : 'text-[#101d28] dark:text-slate-200'}`}>
              {allHitFindings.length}
            </dd>
          </div>
          <div className="min-w-0">
            <dt className="text-[11px] font-bold text-[#727782] dark:text-slate-400">报告时间</dt>
            <dd className="mt-0.5 text-xs text-[#424751] dark:text-slate-300">{formatDateTime(report.generated_at)}</dd>
          </div>
        </dl>
      </section>

      {/* 风险概览：优先使用后端结构化 overview；旧报告缺失时回退到 summary 文本解析。 */}
      {(hasStructuredOverview || hasTextOverview) && (
        <RiskOverview overview={report.overview} summary={overviewSummary} />
      )}

      {/* 命中风险是唯一主体：同一案号合并成一条案件，其余命中项独立展示。 */}
      {hitEntries.length > 0 && (
        <section data-testid="source-signal-report-group-hit" aria-label="命中风险">
          <h3 className="flex items-center gap-1.5 text-sm font-bold text-[#ba1a1a] dark:text-red-300">
            <ShieldAlert aria-hidden="true" className="h-4 w-4 shrink-0" />
            命中风险
          </h3>
          <ul className="mt-2 divide-y divide-slate-200 overflow-hidden rounded-xl border border-slate-200 bg-white dark:divide-slate-700 dark:border-slate-700 dark:bg-slate-900">
            {hitEntries.map((entry) => (
              entry.kind === 'case'
                ? <CaseHitRow key={`case-${entry.caseNo}`} entry={entry} />
                : <SingleHitRow key={`single-${entry.finding.key}`} finding={entry.finding} />
            ))}
          </ul>
        </section>
      )}

      {/* 其余状态默认折叠：只留一行覆盖摘要，展开后才逐项交代未命中 / 失败原因。 */}
      {secondaryGroups.length > 0 && (
        <details className="group/coverage overflow-hidden rounded-xl border border-slate-200 bg-white dark:border-slate-700 dark:bg-slate-900">
          <summary className="flex cursor-pointer list-none items-center gap-2 px-4 py-3 hover:bg-slate-50 focus:outline-none focus:ring-2 focus:ring-inset focus:ring-[#007aff] dark:hover:bg-slate-800/60 [&::-webkit-details-marker]:hidden">
            <CheckCircle2 aria-hidden="true" className="h-4 w-4 shrink-0 text-slate-500 dark:text-slate-400" />
            <span className="text-sm font-bold text-[#424751] dark:text-slate-200">其余核查维度</span>
            <span className="ml-auto hidden text-[11px] text-[#727782] dark:text-slate-400 sm:inline">{coverageText}</span>
            <ChevronDown aria-hidden="true" className="h-4 w-4 shrink-0 text-slate-400 transition-transform group-open/coverage:rotate-180 dark:text-slate-500" />
          </summary>
          <div className="border-t border-slate-200 px-4 py-3 dark:border-slate-700">
            <p className="mb-3 text-[11px] text-[#727782] dark:text-slate-400 sm:hidden">{coverageText}</p>
            <div className="space-y-3">
              {secondaryGroups.map(({meta, findings}) => {
                const GroupIcon = meta.icon;
                return (
                  <section key={meta.key} data-testid={`source-signal-report-group-${meta.key}`} aria-label={meta.title}>
                    <h4 className="flex items-center gap-1.5 text-xs font-bold text-[#424751] dark:text-slate-200">
                      <GroupIcon aria-hidden="true" className={`h-3.5 w-3.5 shrink-0 ${meta.headingClass}`} />
                      {meta.title}（{findings.length}）
                    </h4>
                    <ul className="mt-1.5 space-y-2">
                      {findings.map((finding) => (
                        <SecondaryDimensionRow key={finding.key} finding={finding} group={meta.key} />
                      ))}
                    </ul>
                  </section>
                );
              })}
            </div>
          </div>
        </details>
      )}

      <p data-testid="source-signal-report-attribution" className="flex flex-wrap items-center gap-x-2 gap-y-1 border-t border-slate-200 pt-3 text-xs text-slate-600 dark:border-slate-700 dark:text-slate-400">
        <span className="flex items-center gap-1.5">
          <Database aria-hidden="true" className="h-3.5 w-3.5 shrink-0" />数据来源：天眼查
        </span>
        <span aria-hidden="true" className="text-slate-300 dark:text-slate-600">·</span>
        <span className="break-all font-mono text-[11px] text-[#727782] dark:text-slate-500">报告周期 {report.period_key}</span>
      </p>
    </div>
  );
};

const NoReportBody = ({detail}: {readonly detail: SourceSignalDetailRead}) => (
  <div className="space-y-4">
    <div data-testid="source-signal-report-no-report" className="rounded-xl border border-slate-200 bg-slate-50 p-3.5 text-sm text-slate-700 dark:border-slate-700 dark:bg-slate-800/60 dark:text-slate-300">
      <p className="font-bold text-[#101d28] dark:text-white">该记录没有结构化多维度报告</p>
      <p className="mt-1 break-words">
        以下为该记录的完整正文{detail.report_truncated ? '；原始报告过大，正文已截断' : ''}。
      </p>
    </div>
    <section aria-label="完整正文" className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-700 dark:bg-slate-900">
      <h3 className="text-sm font-bold text-[#101d28] dark:text-white">完整正文</h3>
      <p className="mt-2 whitespace-pre-wrap break-words text-sm leading-relaxed text-slate-700 dark:text-slate-300">{detail.content}</p>
    </section>
  </div>
);

export const SourceSignalReportModal = ({sourceId, activeSignal, onClose, onRequestError}: SourceSignalReportModalProps) => {
  const isOpen = activeSignal !== null;
  const {dialogRef} = useDialogFocus({isOpen, onClose});
  const closeButtonRef = useRef<HTMLButtonElement>(null);
  const [detail, setDetail] = useState<SourceSignalDetailRead | null>(null);
  const [error, setError] = useState<Error | null>(null);
  const [loading, setLoading] = useState(false);
  const [retryKey, setRetryKey] = useState(0);
  const signalId = activeSignal?.id ?? null;

  useEffect(() => {
    if (!isOpen) return;
    closeButtonRef.current?.focus();
  }, [isOpen]);

  // 按需拉取详情；关闭或切换记录时中止旧请求，晚到的响应一律丢弃，避免覆盖新状态。
  useEffect(() => {
    if (signalId === null) return;
    const controller = new AbortController();
    setLoading(true);
    setError(null);
    setDetail(null);
    void api.sourceSignalDetail(sourceId, signalId, controller.signal)
      .then((response) => {
        if (controller.signal.aborted) return;
        setDetail(response);
      })
      .catch((caught: unknown) => {
        if (controller.signal.aborted) return;
        const nextError = caught instanceof Error ? caught : new Error('完整报告加载失败');
        if (nextError instanceof ApiError && (nextError.status === 401 || nextError.status === 403)) {
          onRequestError(nextError);
        }
        setError(nextError);
      })
      .finally(() => {
        if (controller.signal.aborted) return;
        setLoading(false);
      });
    return () => controller.abort();
  }, [onRequestError, retryKey, signalId, sourceId]);

  if (activeSignal === null) return null;

  // 遮罩必须高于 MobileNav（z-50）与其余 z-50 弹层：移动端导航不得覆盖或截获点击。
  return (
    <div data-testid="source-signal-report-overlay" className="fixed inset-0 z-[60] flex items-center justify-center bg-slate-900/60 p-4 backdrop-blur-xs">
      <section
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby="source-signal-report-title"
        className="flex max-h-[calc(100dvh-2rem)] w-full max-w-3xl flex-col overflow-hidden rounded-2xl border border-slate-200 bg-[#f7f9ff] shadow-2xl dark:border-slate-700 dark:bg-slate-900"
      >
        <header className="flex items-start justify-between gap-4 border-b border-slate-200 bg-white p-5 dark:border-slate-700 dark:bg-slate-950">
          <div className="min-w-0">
            <h2 id="source-signal-report-title" className="text-lg font-bold text-[#101d28] dark:text-white">采集记录完整报告</h2>
            <p className="mt-1 break-words text-sm text-[#424751] dark:text-slate-400">{activeSignal.title}</p>
          </div>
          <button
            ref={closeButtonRef}
            type="button"
            aria-label="关闭完整报告"
            onClick={onClose}
            className="flex min-h-11 min-w-11 shrink-0 items-center justify-center rounded-lg text-slate-500 hover:bg-slate-100 focus:outline-none focus:ring-2 focus:ring-[#007aff] dark:hover:bg-slate-800"
          >
            <X aria-hidden="true" className="h-5 w-5" />
          </button>
        </header>
        <div className="min-h-0 flex-1 overflow-y-auto p-5">
          {loading && (
            <div role="status" className="flex min-h-[30vh] items-center justify-center gap-2 text-slate-600 dark:text-slate-300">
              <Loader2 aria-hidden="true" className="h-5 w-5 animate-spin" />
              <span>正在加载完整报告…</span>
            </div>
          )}
          {!loading && error !== null && (
            <div role="alert" className="rounded-xl border border-red-200 bg-[#ffdad6] p-4 text-sm text-[#93000a] dark:border-red-900 dark:bg-red-950/50 dark:text-red-200">
              <div className="flex items-start gap-2">
                <AlertTriangle aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0" />
                <p className="break-words font-bold">{error.message}</p>
              </div>
              <div className="mt-3 flex flex-wrap gap-2">
                <button
                  type="button"
                  onClick={() => setRetryKey((value) => value + 1)}
                  className="min-h-11 rounded-xl bg-[#007aff] px-4 text-sm font-bold text-white hover:bg-[#0062cc] focus:outline-none focus:ring-2 focus:ring-[#007aff] focus:ring-offset-2"
                >
                  重试
                </button>
                <button
                  type="button"
                  onClick={onClose}
                  className="min-h-11 rounded-xl border border-[#c2c6d2] px-4 text-sm font-bold text-[#424751] hover:bg-slate-50 focus:outline-none focus:ring-2 focus:ring-[#007aff] dark:border-slate-600 dark:text-slate-200 dark:hover:bg-slate-800"
                >
                  关闭
                </button>
              </div>
            </div>
          )}
          {!loading && error === null && detail !== null && (
            detail.report !== null
              ? <ReportBody report={detail.report} truncated={detail.report_truncated} />
              : <NoReportBody detail={detail} />
          )}
        </div>
      </section>
    </div>
  );
};
