import React, {useCallback, useEffect, useRef, useState} from 'react';
import { motion, AnimatePresence } from 'motion/react';
import ReactMarkdown, { type Components } from 'react-markdown';
import remarkGfm from 'remark-gfm';
import {
  api,
  type AgentAnswerRead,
  type AgentMessageRead,
  type AgentPlanRead,
  type AgentSessionListItem,
  type AgentStatusRead,
  type ToolCallRead,
} from '../api';
import {riskLevelName} from '../riskLevels';
import type {RiskItem, Supplier, ChatMessage, ToolCall, ExternalCompanyCheck, TianYanChaQuota, RiskLevel} from '../types';
import {RiskAssistantStepTimeline} from './RiskAssistantStepTimeline';
import {useRiskAssistantStepTimeline} from './useRiskAssistantStepTimeline';

// 供应商卡片徽标按真实当前等级显示，等级名称统一取自 riskLevels（P1 重大风险…），
// 无当前等级才是「正常监控」。
const RISK_LEVEL_BADGE_CLASS: Record<RiskLevel, string> = {
  P1: 'bg-red-100 text-red-700 dark:bg-red-950/60 dark:text-red-300',
  P2: 'bg-amber-100 text-amber-700 dark:bg-amber-950/60 dark:text-amber-300',
  P3: 'bg-blue-100 text-blue-700 dark:bg-blue-950/60 dark:text-blue-300',
  P4: 'bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300',
};
const levelBadge = (level: RiskLevel) => ({label: riskLevelName(level), className: RISK_LEVEL_BADGE_CLASS[level]});

const NO_RISK_BADGE = {
  label: '正常监控',
  className: 'bg-emerald-100 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300',
};

const PLAN_TASK_LABEL: Record<string, string> = {
  risk_explain: '风险解释',
  supplier_profile: '供应商全景',
  region_impact: '区域影响',
  trend: '风险趋势',
  policy_research: '政策与研究',
  system_status: '系统状态',
  general_query: '通用查询',
};

const CONCLUSION_KIND_LABEL: Record<string, string> = {
  fact: '事实',
  inference: '推断',
  prediction: '预测',
};

const CONCLUSION_KIND_CLASS: Record<string, string> = {
  fact: 'bg-emerald-100 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300',
  inference: 'bg-amber-100 text-amber-700 dark:bg-amber-950/60 dark:text-amber-300',
  prediction: 'bg-blue-100 text-blue-700 dark:bg-blue-950/60 dark:text-blue-300',
};

const SAFE_MARKDOWN_PROTOCOLS = new Set(['http:', 'https:', 'mailto:']);

// 只允许 http/https/mailto 与站内锚点；其余协议返回空字符串，由链接组件降级为纯文本。
const safeMarkdownUrl = (url: string): string => {
  const trimmed = url.trim();
  if (!trimmed) return '';
  if (trimmed.startsWith('#')) return trimmed;
  try {
    const parsed = new URL(trimmed, window.location.origin);
    return SAFE_MARKDOWN_PROTOCOLS.has(parsed.protocol) ? trimmed : '';
  } catch {
    return '';
  }
};

const MARKDOWN_COMPONENTS: Components = {
  h1: ({children}) => (
    <h1 className="mb-1.5 mt-3 text-[16px] font-extrabold leading-snug text-[#101d28] first:mt-0 dark:text-white">
      {children}
    </h1>
  ),
  h2: ({children}) => (
    <h2 className="mb-1.5 mt-3 text-[15px] font-extrabold leading-snug text-[#101d28] first:mt-0 dark:text-white">
      {children}
    </h2>
  ),
  h3: ({children}) => (
    <h3 className="mb-1 mt-2.5 text-[14px] font-extrabold leading-snug text-[#101d28] first:mt-0 dark:text-white">
      {children}
    </h3>
  ),
  p: ({children}) => <p className="mb-2 last:mb-0">{children}</p>,
  strong: ({children}) => (
    <strong className="font-bold text-[#101d28] dark:text-white">{children}</strong>
  ),
  em: ({children}) => <em className="italic">{children}</em>,
  ul: ({children}) => (
    <ul className="my-1.5 list-disc space-y-1 pl-5">{children}</ul>
  ),
  ol: ({children}) => (
    <ol className="my-1.5 list-decimal space-y-1 pl-5">{children}</ol>
  ),
  li: ({children}) => <li className="pl-0.5">{children}</li>,
  blockquote: ({children}) => (
    <blockquote className="my-2 rounded-r-lg border-l-[3px] border-[#d6e4f3] bg-[#eef6ff] px-2.5 py-1.5 text-[#424751] dark:border-blue-900 dark:bg-blue-950/40 dark:text-slate-300">
      {children}
    </blockquote>
  ),
  code: ({className, children}) => {
    const isBlock = Boolean(className) || String(children).includes('\n');
    return isBlock ? (
      <code className="font-mono text-[12px]">{children}</code>
    ) : (
      <code className="rounded border border-slate-200 bg-slate-100 px-1 py-0.5 font-mono text-[12px] text-[#101d28] dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100">
        {children}
      </code>
    );
  },
  pre: ({children}) => (
    <pre className="my-2 overflow-x-auto rounded-lg bg-slate-900 p-3 text-[12px] leading-relaxed text-slate-100">
      {children}
    </pre>
  ),
  a: ({href, children}) => (
    href ? (
      <a
        href={href}
        target="_blank"
        rel="noopener noreferrer"
        className="font-medium text-[#004782] underline underline-offset-2 dark:text-blue-300"
      >
        {children}
      </a>
    ) : (
      <span>{children}</span>
    )
  ),
  table: ({children}) => (
    <div className="my-2 overflow-x-auto">
      <table className="w-full border-collapse text-[12px] leading-relaxed">
        {children}
      </table>
    </div>
  ),
  thead: ({children}) => (
    <thead className="bg-slate-50 dark:bg-slate-800">{children}</thead>
  ),
  th: ({children}) => (
    <th className="border border-slate-200 px-1.5 py-1 text-left font-bold dark:border-slate-700">
      {children}
    </th>
  ),
  td: ({children}) => (
    <td className="border border-slate-200 px-1.5 py-1 dark:border-slate-700">
      {children}
    </td>
  ),
  hr: () => <hr className="my-3 border-slate-200 dark:border-slate-700" />,
  img: ({alt}) => (
    <span className="text-[12px] text-slate-500 dark:text-slate-400">
      [图片{alt ? `：${alt}` : ''}]
    </span>
  ),
};

interface AskTemplateCategory {
  title: string;
  items: string[];
}

// 常用提问模板；点击只填入输入框，保留【】占位符，不自动发送。
const ASK_TEMPLATES: AskTemplateCategory[] = [
  {
    title: '当前风险速览',
    items: [
      '列出当前所有 P1、P2 风险提醒，按等级和更新时间排序。',
      '当前有哪些 P1 风险？只显示供应商、事件摘要和有效期。',
      '查询【城市】当前有效的 P1–P4 提醒。',
      '筛选供应【产品/物料】的供应商当前有哪些风险提醒。',
      '当前风险里，哪些供应商同时命中了两条以上提醒？',
    ],
  },
  {
    title: '单条风险解释',
    items: [
      '为什么【供应商】当前是 P1？列出评分明细、匹配理由和来源链接。',
      '解释【供应商】最新一条 P2 提醒：事件是什么、为什么匹配到它、证据有哪些。',
      '这条提醒的有效期和复核时间是什么？到期后会自动失效吗？',
      '把这条提醒的评分拆开讲：严重性、关联强度、来源可信度、时效性、产品相关性各占多少。',
      '这条提醒有哪些原始来源？给出标题和链接。',
    ],
  },
  {
    title: '供应商全景',
    items: [
      '查一下【供应商】的完整档案：站点、产品、当前告警和近期事件。',
      '【供应商】有哪些生产地点？分别在哪个城市/区县？',
      '【供应商】供应哪些产品？对应的风险提醒有哪些？',
      '【供应商】最近 90 天发生过哪些风险事件？',
      '【供应商】最近一次天眼查核查证据是什么？只读展示，不要写告警。',
    ],
  },
  {
    title: '地区/产品影响',
    items: [
      '如果【地区】发生【台风/地震/出口管制/罢工】事件，哪些供应商和站点可能受影响？按行政区近似，列出覆盖率和缺口。',
      '【城市】有哪些供应商站点？当前有哪些风险提醒覆盖这些站点？',
      '供应【产品】的供应商分布在哪些地区？哪些地区当前风险最集中？',
      '对比【地区A】和【地区B】的当前风险数量和等级分布。',
    ],
  },
  {
    title: '趋势与对比',
    items: [
      '最近 30 天当前有效提醒的按天趋势是什么？按 P 等级拆开。',
      '最近 90 天风险提醒在地区上的分布有什么变化？',
      '按事件类型统计当前提醒，哪类事件最多？',
      '对比【供应商A】和【供应商B】当前的风险等级、站点和产品，说明差异证据。',
      '本周和上周相比，P1/P2 提醒是变多还是变少？',
    ],
  },
  {
    title: '政策/行业情报',
    items: [
      '最近有哪些关于【主题】的政策情报？只列已生成的报告。',
      '查询【行业】相关的行业情报，给出事件摘要和建议。',
      '最近政策情报里，哪些可能影响【产品/原材料】的供应？',
      '把【主题】的情报报告按时间倒序列出，最多 10 条。',
    ],
  },
  {
    title: '研究报告',
    items: [
      '有没有关于【供应商/主题】的研究报告？列出标题、时间和引用数量。',
      '打开第 1 份研究报告，给我事实、推断、预测和引用要点。',
      '这份研究里哪些结论有引用支持？哪些只是推断？',
      '把研究报告和当前风险提醒对照，哪些结论能互相印证？',
      '研究报告里提到的风险，有没有已经进入正式 P1–P4 提醒？',
    ],
  },
  {
    title: '系统运行状态',
    items: [
      '今天为什么没有新提醒？查一下来源健康、待处理队列和调度器最近执行。',
      '哪些信息源最近采集失败了？失败原因是什么？',
      '当前待处理信号有多少？最久的一条等了多久？',
      '调度器最近一次执行是什么时候？成功了吗？',
      '天眼查今天和本月还剩多少额度？',
    ],
  },
  {
    title: '外部企业核查',
    items: [
      '核查【清单外公司全称】的工商信息、登记状态和风险记录。',
      '查一下【公司】的统一社会信用代码和经营状态，并列出匹配候选。',
      '【清单内供应商】最近一次天眼查证据是什么？如果要实时完整核查，应该去哪里确认？',
    ],
  },
  {
    title: '多轮追问',
    items: [
      '第二家呢？',
      '把上面三条按等级排序。',
      '只看广东的。',
      '第一条提醒的来源链接是什么？',
      '换成最近 90 天再看一次。',
      '这个结论有哪些证据？没有证据的部分标出来。',
    ],
  },
  {
    title: '组合分析',
    items: [
      '先列出当前 P1/P2，再对前两家做供应商全景，最后按地区汇总。',
      '查【供应商】当前风险，再解释最高等级那条提醒的证据链。',
      '如果【地区】发生【事件】，列出受影响供应商；对第一家说明当前风险和站点分布。',
      '对比【供应商A】和【供应商B】的当前告警、站点和产品，给出下一步核查建议。',
    ],
  },
];

interface TemplatePanelProps {
  onPick: (text: string) => void;
  onClose?: () => void;
  className?: string;
  variant?: 'panel' | 'sheet';
}

const TemplatePanel: React.FC<TemplatePanelProps> = ({onPick, onClose, className, variant = 'panel'}) => {
  const [closedCategories, setClosedCategories] = useState<Record<number, boolean>>({});
  const shell = variant === 'sheet'
    ? 'rounded-none border-0 shadow-none'
    : 'rounded-2xl border border-slate-200/80 shadow-sm dark:border-slate-800';

  return (
    <div className={`flex min-h-0 flex-col overflow-hidden bg-white dark:bg-[#101d28] ${shell} ${className ?? ''}`}>
      <div className="flex-shrink-0 border-b border-[#c2c6d2] bg-[#ecf4ff] px-4 py-3 dark:border-slate-800 dark:bg-slate-900/80">
        <div className="flex items-center justify-between gap-2">
          <h2 className="text-[13px] font-extrabold leading-none text-[#101d28] dark:text-white">
            提问模板
          </h2>
          {onClose && (
            <button
              type="button"
              onClick={onClose}
              aria-label="关闭提问模板"
              className="text-[#424751] transition-colors hover:text-[#004782] dark:text-slate-300 dark:hover:text-blue-300"
            >
              <span className="material-symbols-outlined text-[18px]">close</span>
            </button>
          )}
        </div>
        <p className="mt-1 text-[10px] text-[#727782] dark:text-slate-400">
          点击填入输入框，不自动发送
        </p>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto p-1.5">
        {ASK_TEMPLATES.map((category, index) => {
          const isOpen = !(closedCategories[index] ?? false);
          return (
            <div
              key={category.title}
              className="border-b border-slate-100 last:border-b-0 dark:border-slate-800/80"
            >
              <button
                type="button"
                onClick={() => setClosedCategories((prev) => ({...prev, [index]: isOpen}))}
                aria-expanded={isOpen}
                className="flex w-full items-center gap-2 rounded-lg px-2 py-2 text-left text-[13px] font-bold text-[#424751] transition-colors hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800"
              >
                <span className="min-w-0 flex-1 truncate">{category.title}</span>
                <span className={`material-symbols-outlined text-[16px] text-[#727782] transition-transform dark:text-slate-400 ${isOpen ? 'rotate-90' : ''}`}>
                  chevron_right
                </span>
              </button>
              {isOpen && (
                <div className="pb-1">
                  {category.items.map((item) => (
                    <button
                      key={item}
                      type="button"
                      onClick={() => onPick(item)}
                      className="block w-full rounded-lg px-3 py-2 text-left text-[13px] leading-relaxed text-[#424751] transition-colors hover:bg-[#ecf4ff] hover:text-[#004782] dark:text-slate-300 dark:hover:bg-slate-800 dark:hover:text-blue-300"
                    >
                      {item}
                    </button>
                  ))}
                </div>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
};

// 额度徽标复用与 RISK_LEVEL_BADGE_CLASS 相同的「状态 → 文案 + 样式」映射模式。
// 文案与颜色统一由 quotaCard.status 驱动，避免右上角写死绿色「额度充裕」而与真实额度脱节。
// normal=充裕（绿）、warning=不足（琥珀，仅当数据源已给出该状态）、exceeded=耗尽（红）。
const QUOTA_STATUS_BADGE: Record<TianYanChaQuota['status'], {label: string; className: string}> = {
  normal: {label: '额度充裕', className: 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300'},
  warning: {label: '额度不足', className: 'bg-amber-100 text-amber-800 dark:bg-amber-950 dark:text-amber-300'},
  exceeded: {label: '额度已耗尽', className: 'bg-red-100 text-red-800 dark:bg-red-950 dark:text-red-300'},
};

interface RiskAssistantViewProps {
  riskItems: RiskItem[];
  suppliers: Supplier[];
  agentStatus: AgentStatusRead | null;
  onSelectRisk: (risk: RiskItem) => void;
  onSelectSupplier: (supplier: Supplier) => void;
  pendingQuery?: string | null;
  onClearPendingQuery?: () => void;
  // 历史/未来写核查可能创建或更新正式告警；若工具返回 alert_ids，由父级重取风险列表，
  // 避免页面停留在核查前的旧快照。当前助手默认只读，正常对话不会触发。
  onAlertsChanged?: () => Promise<void>;
}

// 历史/未来写核查（verify_company）若返回 alert_ids，才说明正式告警被创建或更新；
// 当前助手默认加载只读核查工具，不会产生 alert_ids，因此正常对话不会触发重取。
const writesRiskAlerts = (calls: readonly ToolCallRead[]): boolean =>
  calls.some((call) => {
    if (call.name !== 'verify_company') return false;
    const alertIds = call.result.alert_ids;
    return Array.isArray(alertIds) && alertIds.length > 0;
  });

export const RiskAssistantView: React.FC<RiskAssistantViewProps> = ({
  riskItems,
  suppliers,
  agentStatus,
  onSelectRisk,
  onSelectSupplier,
  pendingQuery,
  onClearPendingQuery,
  onAlertsChanged,
}) => {
  const welcomeMessage = (): ChatMessage => ({
    id: 'msg-welcome',
    sender: 'assistant',
    timestamp: new Date().toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' }),
    content: `您好！我是 **SR 风险查询助手**。我可以帮助您查询当前启用的重点供应商、生产地点、供应产品，筛选当前有效的 P1–P4 风险提醒，解释单条提醒的评分明细与证据链，以及查看单家供应商的当前告警和近期事件。天眼查网关启用后，还可执行只读企业核查并查询调用额度。`,
  });

  const [messages, setMessages] = useState<ChatMessage[]>(() => [welcomeMessage()]);
  const [input, setInput] = useState('');
  const [isTyping, setIsTyping] = useState(false);
  const [expandedTools, setExpandedTools] = useState<Record<string, boolean>>({});
  const [sessionId, setSessionId] = useState<number | null>(null);
  const [quota, setQuota] = useState<TianYanChaQuota | null>(null);
  const [sessionsOpen, setSessionsOpen] = useState(false);
  const [sessions, setSessions] = useState<AgentSessionListItem[] | null>(null);
  const [sessionsLoading, setSessionsLoading] = useState(false);
  const [sessionsError, setSessionsError] = useState<string | null>(null);
  const [cancelling, setCancelling] = useState(false);
  const [templatesOpen, setTemplatesOpen] = useState(false);

  const chatEndRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const consumedPendingQueryRef = useRef<string | null>(null);
  const activeRunTokenRef = useRef<string | null>(null);
  // 运行期真实步骤时间线：轮询、合并与逐行展开全部由该控制器收口，
  // 回答返回 / 重置对话 / 组件卸载都通过 stop() 作废在途响应并清理定时器。
  const stepTimeline = useRiskAssistantStepTimeline();
  const stepRows = stepTimeline.rows;
  const stopStepsPolling = stepTimeline.stop;
  const pushStep = stepTimeline.push;

  const scrollToBottom = () => {
    chatEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  };

  useEffect(() => {
    scrollToBottom();
  }, [messages, isTyping, stepRows.length]);

  const toggleToolExpand = (msgId: string) => {
    setExpandedTools((prev) => ({ ...prev, [msgId]: !prev[msgId] }));
  };

  // Preset query shortcuts
  const presetQueries = [
    '查询当前启用的所有 P1 重大风险提醒',
    '查询深圳和苏州地区的重点供应商及供应产品',
    '核查【杭州智造科技有限公司】的工商登记信息（清单外）',
    '查询天眼查 API 今日和本月调用额度',
    '筛选供应【微电子元件】与【特种溶剂】的供应商',
  ];

  const asRecord = (value: unknown): Record<string, unknown> | null =>
    value !== null && typeof value === 'object' && !Array.isArray(value)
      ? value as Record<string, unknown>
      : null;

  const asRecords = (value: unknown): Array<Record<string, unknown>> =>
    Array.isArray(value) ? value.map(asRecord).filter((item): item is Record<string, unknown> => item !== null) : [];

  const mapQuota = (value: Record<string, unknown>): TianYanChaQuota | null => {
    const dailyLimit = Number(value.daily_limit);
    const monthlyLimit = Number(value.monthly_limit);
    if (!Number.isFinite(dailyLimit) || !Number.isFinite(monthlyLimit)) return null;
    const dailyUsed = Number(value.daily_used ?? 0);
    const monthlyUsed = Number(value.monthly_used ?? 0);
    return {
      dailyUsed,
      dailyLimit,
      monthlyUsed,
      monthlyLimit,
      lastResetTime: '北京时间每日及每月自动重置',
      status: dailyUsed >= dailyLimit || monthlyUsed >= monthlyLimit ? 'exceeded' : 'normal',
    };
  };

  // 清单内供应商的核查只读库内已采集信号（source=database），工商字段仅存在于 content 文本
  // （格式：企业：X；统一社会信用代码：Y；登记状态：Z；候选1：...），需解析文本补齐卡片。
  const parseExternalCheckContent = (value: unknown): {
    companyName?: string;
    creditCode?: string;
    regStatus?: string;
    candidateNames: string[];
  } | null => {
    if (typeof value !== 'string' || value.trim() === '') return null;
    const fields: {companyName?: string; creditCode?: string; regStatus?: string; candidateNames: string[]} = {
      candidateNames: [],
    };
    for (const segment of value.split('；')) {
      const separator = segment.indexOf('：');
      if (separator <= 0) continue;
      const key = segment.slice(0, separator).trim();
      const fieldValue = segment.slice(separator + 1).trim();
      if (fieldValue === '') continue;
      if (key === '企业') fields.companyName = fieldValue;
      else if (key === '统一社会信用代码') fields.creditCode = fieldValue;
      else if (key === '登记状态') fields.regStatus = fieldValue;
      else if (/^候选\d+$/.test(key)) fields.candidateNames.push(fieldValue);
    }
    return fields;
  };

  // 主字段回退顺序：结构化顶层 → content 文本 → 结构化候选 → 占位。
  // 候选映射里的「未披露」只是占位而非真实值，必须跳过，否则会掩盖 content 解析结果。
  const firstExternalField = (fallback: string, ...values: Array<unknown>): string => {
    for (const value of values) {
      if (typeof value === 'string' && value.trim() !== '' && value !== '未披露') return value;
    }
    return fallback;
  };

  const mapExternalCheck = (result: Record<string, unknown>): ExternalCompanyCheck | undefined => {
    if (result.status !== 'success') return undefined;
    const candidates = asRecords(result.candidates).map((candidate) => ({
      name: String(candidate.name ?? '未披露'),
      creditCode: String(candidate.credit_code ?? '未披露'),
      status: String(candidate.reg_status ?? '未披露'),
    }));
    const contentFields = parseExternalCheckContent(result.content);
    // 库内信号没有结构化候选：候选列表用 content 文本中解析出的候选名补齐。
    const resolvedCandidates = candidates.length > 0
      ? candidates
      : (contentFields?.candidateNames ?? []).map((name) => ({name, creditCode: '未披露', status: '未披露'}));
    const scope = result.scope === 'monitored_supplier'
      || (result.scope === undefined && result.source === 'database')
      ? 'monitored_supplier'
      : 'external';
    return {
      companyName: firstExternalField('核查企业', result.company_name, contentFields?.companyName, candidates[0]?.name),
      registrationNo: firstExternalField('未披露', result.credit_code, contentFields?.creditCode, candidates[0]?.creditCode),
      operatingStatus: firstExternalField('未披露', result.reg_status, contentFields?.regStatus, candidates[0]?.status),
      candidates: resolvedCandidates,
      checkTime: new Date().toLocaleString('zh-CN'),
      source: result.source === 'database' ? '库内已采集核查' : '天眼查 MCP 实时核查',
      isExternal: scope === 'external',
      scope,
    };
  };

  const toolDescription: Record<string, string> = {
    query_suppliers: '检索启用中的重点供应商、地点与产品',
    query_current_alerts: '检索当前有效的 P1–P4 风险提醒',
    get_alert_detail: '查看单条提醒的评分明细与证据链',
    get_supplier_360: '查看供应商档案、当前告警与近期事件',
    query_alert_trend: '查看风险趋势与分布',
    get_monitoring_status: '查看监控运行状态',
    query_intelligence: '检索政策/行业情报',
    list_research_reports: '检索研究报告',
    get_research_report: '读取研究报告引用',
    analyze_region_impact: '按地区近似分析影响',
    verify_company: '只读企业核查（清单内返回已采集证据）',
    get_budget: '查询天眼查真实调用额度',
  };

  // 运行期步骤文案与合并规则已收敛到 useRiskAssistantStepTimeline，视图不再重复维护。

  // 运行令牌：优先随机 UUID；旧环境无 crypto.randomUUID 时退化为时间戳 + 随机串，保证非空。
  const createRunToken = (): string =>
    crypto.randomUUID?.() ?? `run-${Date.now()}-${Math.random().toString(36).slice(2)}`;

  const buildResponseMessage = (
    answer: string,
    calls: ToolCallRead[],
    plan?: AgentPlanRead | null,
    answerDetail?: AgentAnswerRead | null,
  ): ChatMessage => {
    const toolCalls: ToolCall[] = calls.map((call, index) => ({
      id: `tool-${Date.now()}-${index}`,
      toolName: call.name,
      description: toolDescription[call.name] ?? '执行只读查询工具',
      params: call.arguments,
      result: call.result,
      durationMs: 0,
      status: call.result.status === 'error' ? 'failed' : call.result.status === 'not_configured' || call.result.status === 'quota_exhausted' ? 'warning' : 'success',
      resultCount: typeof call.result.total === 'number' ? call.result.total : undefined,
    }));
    const alertIds = new Set(calls
      .filter((call) => call.name === 'query_current_alerts')
      .flatMap((call) => asRecords(call.result.items))
      .map((item) => String(item.alert_id)));
    const supplierIds = new Set(calls
      .filter((call) => call.name === 'query_suppliers')
      .flatMap((call) => asRecords(call.result.items))
      .map((item) => String(item.id)));
    const verifyResult = calls.find((call) => call.name === 'verify_company')?.result;
    // 额度快照必须取「时间上最后一次」提供额度的调用：同一轮里 Agent 往往先调
    // get_budget 查额度、再调 verify_company 核查，而核查会消耗额度。若固定取第一个
    // get_budget，卡片会把核查前的过期余量画进去，与报告叙述的核查后额度对不上。
    // engine.run_agent 按时间顺序保留全部工具调用，故反向扫描取最新可用快照。
    const quotaSnapshots = calls
      .filter((call) => call.name === 'get_budget' || call.name === 'verify_company')
      .map((call) => (call.name === 'get_budget' ? call.result : asRecord(call.result.usage)));
    let nextQuota: TianYanChaQuota | null = null;
    for (let index = quotaSnapshots.length - 1; index >= 0; index -= 1) {
      const snapshot = quotaSnapshots[index];
      nextQuota = snapshot ? mapQuota(snapshot) : null;
      if (nextQuota) break;
    }
    if (nextQuota) setQuota(nextQuota);
    return {
      id: `asst-${Date.now()}`,
      sender: 'assistant',
      timestamp: new Date().toLocaleTimeString('zh-CN', {hour: '2-digit', minute: '2-digit'}),
      content: answer,
      toolCalls,
      plan: plan ?? null,
      answerDetail: answerDetail ?? null,
      data: {
        riskCards: riskItems.filter((risk) => alertIds.has(risk.id)),
        supplierCards: suppliers.filter((supplier) => supplierIds.has(supplier.id)),
        externalCheckCard: verifyResult ? mapExternalCheck(verifyResult) : undefined,
        quotaCard: nextQuota ?? undefined,
      },
    };
  };

  const handleSend = useCallback(async (textToSend?: string) => {
    const queryText = (textToSend || input).trim();
    if (!queryText || isTyping) return;

    const userMsg: ChatMessage = {
      id: `user-${Date.now()}`,
      sender: 'user',
      timestamp: new Date().toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' }),
      content: queryText,
    };

    setMessages((prev) => [...prev, userMsg]);
    if (!textToSend) setInput('');
    setIsTyping(true);

    // 每次发送使用新的运行令牌；start 内部会先作废上一轮并清空旧步骤，再按 700ms 增量轮询。
    const runToken = createRunToken();
    const assistantId = `asst-${runToken}`;
    activeRunTokenRef.current = runToken;
    setCancelling(false);
    // 流式路径直接消费 SSE step 事件，不再启动 700ms 步骤轮询。
    stopStepsPolling();
    setMessages((prev) => [...prev, {
      id: assistantId,
      sender: 'assistant',
      timestamp: new Date().toLocaleTimeString('zh-CN', {hour: '2-digit', minute: '2-digit'}),
      content: '',
      streaming: true,
    }]);

    try {
      await api.streamChat(queryText, sessionId, runToken, {
        onPlan: (plan) => {
          if (activeRunTokenRef.current !== runToken) return;
          setMessages((prev) => prev.map((message) => (
            message.id === assistantId ? {...message, plan} : message
          )));
        },
        onStep: (step) => {
          if (activeRunTokenRef.current !== runToken) return;
          pushStep(step.kind, step.tool);
        },
        onToken: (text) => {
          if (activeRunTokenRef.current !== runToken) return;
          setMessages((prev) => prev.map((message) => (
            message.id === assistantId
              ? {...message, content: `${message.content}${text}`}
              : message
          )));
        },
        onDone: (response) => {
          if (activeRunTokenRef.current !== runToken) return;
          setSessionId(response.session_id);
          const responseMsg = buildResponseMessage(
            response.answer,
            response.tool_calls,
            response.plan,
            response.answer_detail,
          );
          setMessages((prev) => prev.map((message) => (
            message.id === assistantId ? {...responseMsg, id: assistantId} : message
          )));
          // 核查已写入告警：立即重取风险列表，不必等浏览器刷新。
          // 刷新失败只追加次级提示，不得把已成功的核查改写成查询失败。
          if (onAlertsChanged && writesRiskAlerts(response.tool_calls)) {
            void onAlertsChanged().catch((caught) => {
              const reason = caught instanceof Error ? caught.message : '未知原因';
              setMessages((prev) => [...prev, {
                id: `asst-refresh-${Date.now()}`,
                sender: 'assistant',
                timestamp: new Date().toLocaleTimeString('zh-CN', {hour: '2-digit', minute: '2-digit'}),
                content: `风险列表刷新失败：${reason}。全部风险事件页仍显示核查前的数据，请手动刷新页面。`,
              }]);
            });
          }
        },
        onError: (message) => {
          if (activeRunTokenRef.current !== runToken) return;
          setMessages((prev) => prev.map((item) => (
            item.id === assistantId
              ? {
                ...item,
                content: item.content
                  ? `${item.content}\n\n查询中断：${message}`
                  : `查询失败：${message}。请检查服务状态后重试。`,
              }
              : item
          )));
        },
      });
    } catch (caught) {
      if (activeRunTokenRef.current === runToken) {
        setMessages((prev) => prev.map((message) => (
          message.id === assistantId
            ? {
              ...message,
              content: `查询失败：${caught instanceof Error ? caught.message : '助手服务暂时不可用'}。请检查服务状态后重试。`,
            }
            : message
        )));
      }
    } finally {
      // 只有当前运行仍属于本轮时才收口；重置/新发送后迟到的旧响应不得停掉新轮询。
      if (activeRunTokenRef.current === runToken) {
        stopStepsPolling();
        activeRunTokenRef.current = null;
        setCancelling(false);
        setIsTyping(false);
      }
    }
  }, [input, isTyping, onAlertsChanged, pushStep, riskItems, sessionId, suppliers, stopStepsPolling]);

  const mapHistoryMessage = (message: AgentMessageRead): ChatMessage => {
    const toolCalls: ToolCall[] = (message.tool_calls ?? []).map((call, index) => ({
      id: `hist-${message.id}-${index}`,
      toolName: call.name,
      description: toolDescription[call.name] ?? '执行查询工具',
      params: call.arguments,
      result: call.result,
      durationMs: 0,
      status: call.result.status === 'error'
        ? 'failed'
        : call.result.status === 'not_configured' || call.result.status === 'quota_exhausted'
          ? 'warning'
          : 'success',
      resultCount: typeof call.result.total === 'number' ? call.result.total : undefined,
    }));
    return {
      id: `hist-${message.id}`,
      sender: message.role,
      timestamp: new Date(message.created_at).toLocaleTimeString('zh-CN', {hour: '2-digit', minute: '2-digit'}),
      content: message.content,
      toolCalls,
      answerDetail: message.answer_detail && typeof message.answer_detail.summary === 'string'
        ? message.answer_detail
        : null,
    };
  };

  const loadSession = async (targetSessionId: number) => {
    setSessionsOpen(false);
    stopStepsPolling();
    activeRunTokenRef.current = null;
    setIsTyping(false);
    setSessionsError(null);
    try {
      const data = await api.agentSession(targetSessionId);
      setSessionId(data.id);
      setMessages(data.messages.map(mapHistoryMessage));
      setExpandedTools({});
      setQuota(null);
    } catch (caught) {
      setSessionsError(caught instanceof Error ? caught.message : '加载会话失败');
      setSessionsOpen(true);
    }
  };

  const toggleSessions = async () => {
    const next = !sessionsOpen;
    setSessionsOpen(next);
    if (!next) return;
    setSessionsError(null);
    setSessionsLoading(true);
    try {
      const data = await api.agentSessions();
      setSessions(data.items);
    } catch (caught) {
      setSessionsError(caught instanceof Error ? caught.message : '加载历史会话失败');
    } finally {
      setSessionsLoading(false);
    }
  };

  const handleStop = async () => {
    const token = activeRunTokenRef.current;
    if (!token || cancelling) return;
    setCancelling(true);
    try {
      await api.cancelChatRun(token);
    } catch {
      // 运行可能已自然结束；以主请求返回为准。
    } finally {
      setCancelling(false);
    }
  };

  const applyTemplate = (text: string) => {
    setInput(text);
    setTemplatesOpen(false);
    // 只填入，不自动发送；聚焦后用户可以直接修改【】占位符。
    inputRef.current?.focus();
  };

  useEffect(() => {
    const query = pendingQuery?.trim();
    if (!query) {
      consumedPendingQueryRef.current = null;
      return;
    }
    // 同一 pendingQuery 只消费一次，避免回调身份变化导致重复预填/重复清理。
    if (consumedPendingQueryRef.current === query) return;
    consumedPendingQueryRef.current = query;
    setInput(pendingQuery ?? '');
    onClearPendingQuery?.();
  }, [onClearPendingQuery, pendingQuery]);

  const getRiskBadgeColor = (level: string) => {
    switch (level) {
      case 'P1':
        return 'bg-red-100 text-[#C92A2A] dark:bg-red-950/60 dark:text-red-300 border-red-200 dark:border-red-900';
      case 'P2':
        return 'bg-amber-100 text-[#D97706] dark:bg-amber-950/60 dark:text-amber-300 border-amber-200 dark:border-amber-900';
      case 'P3':
        return 'bg-yellow-100 text-yellow-800 dark:bg-yellow-950/60 dark:text-yellow-300 border-yellow-200 dark:border-yellow-900';
      default:
        return 'bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300 border-slate-200 dark:border-slate-700';
    }
  };

  return (
    <div className="flex w-full flex-col gap-5 lg:h-[calc(100vh-120px)] lg:min-h-[600px]">
      <div className="grid min-h-0 gap-5 lg:h-full lg:grid-cols-[minmax(0,1fr)_300px]">
        {/* MAIN COLUMN: Chat Assistant */}
        <div className="flex min-w-0 h-[calc(100dvh-150px)] min-h-[520px] flex-col overflow-hidden rounded-2xl border border-slate-200/80 bg-white shadow-sm dark:border-slate-800 dark:bg-[#101d28] lg:h-full">
        {/* Assistant Top Banner */}
        <div className="relative bg-[#ecf4ff] dark:bg-slate-900/80 px-4 py-3 border-b border-[#c2c6d2] dark:border-slate-800 flex items-center justify-between gap-3 flex-shrink-0">
          <div className="flex items-center gap-3">
            <div className="w-9 h-9 rounded-xl bg-[#004782] text-white flex items-center justify-center font-bold shadow-xs">
              <span className="material-symbols-outlined text-[20px]">smart_toy</span>
            </div>
            <div>
              <div className="flex items-center gap-2">
                <h2 className="font-extrabold text-[15px] text-[#101d28] dark:text-white leading-none">
                  风险查询助手
                </h2>
                <span className="text-[10px] font-bold px-2 py-0.5 rounded-full bg-blue-100 dark:bg-blue-900/50 text-[#004782] dark:text-blue-300 border border-blue-200 dark:border-blue-800">
                  只读查询
                </span>
              </div>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <button
              onClick={toggleSessions}
              disabled={isTyping}
              className="text-[#424751] dark:text-slate-300 hover:text-[#004782] p-1.5 rounded-lg hover:bg-slate-200 dark:hover:bg-slate-800 transition-colors text-[12px] flex items-center gap-1 disabled:cursor-not-allowed disabled:opacity-50"
              title="历史会话"
              aria-label="历史会话"
              aria-expanded={sessionsOpen}
            >
              <span className="material-symbols-outlined text-[18px]">history</span>
              <span className="hidden md:inline">历史</span>
            </button>
            <button
              onClick={() => {
                stopStepsPolling();
                activeRunTokenRef.current = null;
                setIsTyping(false);
                setCancelling(false);
                setMessages([welcomeMessage()]);
                setSessionId(null);
                setQuota(null);
                setExpandedTools({});
                setSessionsOpen(false);
              }}
              className="text-[#424751] dark:text-slate-300 hover:text-[#004782] p-1.5 rounded-lg hover:bg-slate-200 dark:hover:bg-slate-800 transition-colors text-[12px] flex items-center gap-1"
              title="清空对话记录"
            >
              <span className="material-symbols-outlined text-[18px]">refresh</span>
              <span className="hidden md:inline">重置对话</span>
            </button>
          </div>

          {sessionsOpen && (
            <div className="absolute right-3 top-full z-30 mt-2 max-h-96 w-80 overflow-y-auto rounded-xl border border-slate-200 bg-white p-2 shadow-lg dark:border-slate-700 dark:bg-slate-900">
              <div className="px-2 py-1 text-[11px] font-bold text-slate-500 dark:text-slate-400">历史会话</div>
              {sessionsLoading && <div className="px-2 py-3 text-[12px] text-slate-500">加载中…</div>}
              {sessionsError && <div className="px-2 py-3 text-[12px] text-red-600 dark:text-red-400">{sessionsError}</div>}
              {!sessionsLoading && !sessionsError && sessions?.length === 0 && (
                <div className="px-2 py-3 text-[12px] text-slate-500">暂无历史会话</div>
              )}
              {sessions?.map((item) => (
                <button
                  key={item.id}
                  onClick={() => { void loadSession(item.id); }}
                  className={`w-full rounded-lg px-2 py-2 text-left transition-colors hover:bg-slate-100 dark:hover:bg-slate-800 ${
                    sessionId === item.id ? 'bg-slate-100 dark:bg-slate-800' : ''
                  }`}
                >
                  <div className="truncate text-[12px] font-medium text-slate-800 dark:text-slate-100">{item.title}</div>
                  <div className="mt-0.5 text-[10px] text-slate-500 dark:text-slate-400">
                    {item.message_count} 条消息 · {new Date(item.updated_at).toLocaleString('zh-CN', {
                      month: '2-digit',
                      day: '2-digit',
                      hour: '2-digit',
                      minute: '2-digit',
                    })}
                  </div>
                </button>
              ))}
            </div>
          )}
        </div>

        {/* Chat Messages Scroll Container */}
        <div className="flex-1 overflow-y-auto p-4 sm:p-5 space-y-5 bg-[#f7f9ff]/50 dark:bg-[#101d28]/30">
          <AnimatePresence initial={false}>
            {messages.map((msg) => (
              <motion.div
                key={msg.id}
                initial={{ opacity: 0, y: 14, scale: 0.98 }}
                animate={{ opacity: 1, y: 0, scale: 1 }}
                exit={{ opacity: 0, scale: 0.96 }}
                transition={{ duration: 0.25, ease: 'easeOut' }}
                className={`flex flex-col ${
                  msg.sender === 'user' ? 'items-end' : 'items-start'
                } space-y-2 max-w-full`}
              >
                {/* Message Header */}
                <div className="flex items-center gap-2 px-1 text-[11px] text-[#727782] dark:text-slate-400">
                  <span className="font-semibold">
                    {msg.sender === 'user' ? '采购决策员' : 'SR 风险查询助手'}
                  </span>
                  <span>•</span>
                  <span>{msg.timestamp}</span>
                </div>

                {/* Message Bubble */}
                <div
                  className={`p-4 rounded-2xl text-[13px] leading-relaxed shadow-xs max-w-[92%] sm:max-w-[85%] ${
                    msg.sender === 'user'
                      ? 'bg-[#185fa5] text-white rounded-tr-none'
                      : 'bg-white dark:bg-slate-900 border border-[#c2c6d2] dark:border-slate-800 text-[#101d28] dark:text-slate-100 rounded-tl-none'
                  }`}
                >
                  {msg.sender === 'assistant' && msg.plan && msg.plan.steps.length > 0 && (
                    <details className="mb-3 rounded-lg border border-slate-200 bg-slate-50/80 px-3 py-2 text-[12px] dark:border-slate-800 dark:bg-slate-950/60">
                      <summary className="cursor-pointer select-none font-semibold text-[#004782] dark:text-blue-300">
                        执行计划 · {PLAN_TASK_LABEL[msg.plan.task_type] ?? '研判'}
                      </summary>
                      <div className="mt-2 space-y-1 text-slate-600 dark:text-slate-300">
                        {msg.plan.entities.length > 0 && <div>对象：{msg.plan.entities.join('、')}</div>}
                        {msg.plan.time_window && <div>时间窗：{msg.plan.time_window}</div>}
                        <ol className="list-decimal space-y-0.5 pl-4">
                          {msg.plan.steps.map((step, index) => (
                            <li key={index}>{step}</li>
                          ))}
                        </ol>
                      </div>
                    </details>
                  )}

                  {/* Formatted Text Content */}
                  {msg.sender === 'assistant' && !msg.streaming ? (
                    <div className="markdown-answer break-words">
                      <ReactMarkdown
                        remarkPlugins={[remarkGfm]}
                        components={MARKDOWN_COMPONENTS}
                        urlTransform={safeMarkdownUrl}
                      >
                        {msg.content}
                      </ReactMarkdown>
                    </div>
                  ) : (
                    <div className="whitespace-pre-wrap">{msg.content}</div>
                  )}

                  {msg.sender === 'assistant' && msg.answerDetail && (
                    <div className="mt-3 space-y-2 rounded-lg border border-slate-200 bg-slate-50/80 p-3 text-[12px] dark:border-slate-800 dark:bg-slate-950/60">
                      <div className="text-[11px] font-bold text-[#424751] dark:text-slate-400">
                        结构化研判
                      </div>
                      {msg.answerDetail.conclusions.length > 0 && (
                        <div className="space-y-1.5">
                          {msg.answerDetail.conclusions.map((conclusion, index) => (
                            <div key={index} className="flex items-start gap-2">
                              <span className={`mt-0.5 shrink-0 rounded px-1.5 py-0.5 text-[10px] font-bold ${CONCLUSION_KIND_CLASS[conclusion.kind] ?? CONCLUSION_KIND_CLASS.inference}`}>
                                {CONCLUSION_KIND_LABEL[conclusion.kind] ?? '推断'}
                              </span>
                              <span className="text-slate-700 dark:text-slate-200">
                                {conclusion.text}
                                {conclusion.evidence_refs.length > 0 && (
                                  <span className="ml-1 text-[10px] text-slate-400">
                                    证据 {conclusion.evidence_refs.join('、')}
                                  </span>
                                )}
                              </span>
                            </div>
                          ))}
                        </div>
                      )}
                      {msg.answerDetail.gaps.length > 0 && (
                        <div className="rounded-lg bg-amber-50 px-2 py-1.5 text-[11px] text-amber-800 dark:bg-amber-950/40 dark:text-amber-300">
                          <span className="font-bold">证据缺口：</span>
                          {msg.answerDetail.gaps.join('；')}
                        </div>
                      )}
                      {msg.answerDetail.next_questions.length > 0 && (
                        <div className="flex flex-wrap gap-1.5 pt-1">
                          {msg.answerDetail.next_questions.map((question, index) => (
                            <button
                              key={index}
                              type="button"
                              disabled={isTyping}
                              onClick={() => { void handleSend(question); }}
                              className="rounded-full border border-[#c2c6d2] bg-white px-2.5 py-1 text-[11px] text-[#004782] transition-colors hover:bg-[#ecf4ff] disabled:opacity-50 dark:border-slate-700 dark:bg-slate-900 dark:text-blue-300 dark:hover:bg-slate-800"
                            >
                              {question}
                            </button>
                          ))}
                        </div>
                      )}
                    </div>
                  )}

                  {/* Collapsible Tool Call / Query Evidence Accordion */}
                  {msg.toolCalls && msg.toolCalls.length > 0 && (
                    <div className="mt-3 pt-3 border-t border-[#c2c6d2]/50 dark:border-slate-800">
                      <button
                        onClick={() => toggleToolExpand(msg.id)}
                        className="w-full flex items-center justify-between p-2 rounded-lg bg-[#ecf4ff]/80 dark:bg-slate-800/80 hover:bg-[#d6e4f3] dark:hover:bg-slate-800 transition-all text-[12px] font-medium text-[#004782] dark:text-blue-300"
                      >
                        <div className="flex items-center gap-2">
                          <span className="material-symbols-outlined text-[16px]">build_circle</span>
                          <span>查询依据与工具调用 ({msg.toolCalls.length} 项)</span>
                        </div>
                        <span className="material-symbols-outlined text-[18px]">
                          {expandedTools[msg.id] ? 'expand_less' : 'expand_more'}
                        </span>
                      </button>

                      <AnimatePresence>
                        {expandedTools[msg.id] && (
                          <motion.div
                            initial={{ height: 0, opacity: 0 }}
                            animate={{ height: 'auto', opacity: 1 }}
                            exit={{ height: 0, opacity: 0 }}
                            transition={{ duration: 0.2 }}
                            className="mt-2 space-y-2 p-2.5 rounded-lg bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 text-[11px] font-mono overflow-hidden"
                          >
                            {msg.toolCalls.map((tool) => (
                              <div
                                key={tool.id}
                                className="p-2 rounded bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 space-y-1"
                              >
                                <div className="flex justify-between items-center font-bold text-[#004782] dark:text-blue-400">
                                  <span className="flex items-center gap-1">
                                    <span className="material-symbols-outlined text-[14px]">terminal</span>
                                    {tool.toolName}
                                  </span>
                                  <span className={`text-[10px] ${tool.status === 'success' ? 'text-emerald-600 dark:text-emerald-400' : tool.status === 'warning' ? 'text-amber-600 dark:text-amber-400' : 'text-red-600 dark:text-red-400'}`}>
                                    {tool.status === 'success' ? '调用完成' : tool.status === 'warning' ? '能力受限' : '调用失败'}
                                  </span>
                                </div>
                                <div className="text-slate-600 dark:text-slate-300">
                                  描述: {tool.description}
                                </div>
                                <div className="text-slate-400 dark:text-slate-500 truncate">
                                  参数: {JSON.stringify(tool.params)}
                                </div>
                              </div>
                            ))}
                          </motion.div>
                        )}
                      </AnimatePresence>
                    </div>
                  )}

                {/* Structured Cards Render Engine */}
                {msg.data && (
                  <div className="mt-4 space-y-3">
                    {/* 1. Risk Cards */}
                    {msg.data.riskCards && msg.data.riskCards.length > 0 && (
                      <div className="space-y-2">
                        <div className="text-[12px] font-bold text-[#424751] dark:text-slate-400 flex items-center gap-1.5">
                          <span className="material-symbols-outlined text-[16px] text-[#C92A2A]">
                            warning
                          </span>
                          <span>核心风险提醒卡片 ({msg.data.riskCards.length} 条)</span>
                        </div>
                        <div className="grid grid-cols-1 gap-2.5">
                          {msg.data.riskCards.map((risk) => (
                            <div
                              key={risk.id}
                              className="p-3.5 rounded-xl bg-white dark:bg-slate-900 border border-[#c2c6d2] dark:border-slate-800 shadow-xs hover:border-[#004782] dark:hover:border-blue-700 transition-all"
                            >
                              <div className="flex items-start justify-between gap-2">
                                <div className="flex items-center gap-2">
                                  <span
                                    className={`text-[11px] font-bold px-2 py-0.5 rounded-md border ${getRiskBadgeColor(
                                      risk.level
                                    )}`}
                                  >
                                    {risk.level} {risk.levelName}
                                  </span>
                                  <h4 className="font-bold text-[14px] text-[#101d28] dark:text-white">
                                    {risk.companyName}
                                  </h4>
                                </div>
                                <span className="text-[11px] text-slate-400">{risk.updatedTime}</span>
                              </div>

                              <p className="text-[12px] text-slate-600 dark:text-slate-300 mt-2 line-clamp-2">
                                {risk.summary}
                              </p>

                              <div className="mt-3 pt-2.5 border-t border-slate-100 dark:border-slate-800 flex items-center justify-between text-[11px]">
                                <div className="flex items-center gap-3 text-slate-500">
                                  <span>地点: {risk.location || '不详'}</span>
                                  <span>AI 置信度: {risk.aiConfidence}%</span>
                                </div>
                                <button
                                  onClick={() => onSelectRisk(risk)}
                                  className="text-[#004782] dark:text-blue-400 font-bold hover:underline flex items-center gap-0.5"
                                >
                                  <span>查看详情</span>
                                  <span className="material-symbols-outlined text-[14px]">
                                    chevron_right
                                  </span>
                                </button>
                              </div>
                            </div>
                          ))}
                        </div>
                      </div>
                    )}

                    {/* 2. Supplier Cards */}
                    {msg.data.supplierCards && msg.data.supplierCards.length > 0 && (
                      <div className="space-y-2">
                        <div className="text-[12px] font-bold text-[#424751] dark:text-slate-400 flex items-center gap-1.5">
                          <span className="material-symbols-outlined text-[16px] text-[#004782]">
                            factory
                          </span>
                          <span>重点供应商台账 ({msg.data.supplierCards.length} 家)</span>
                        </div>
                        <div className="grid grid-cols-1 gap-2.5">
                          {msg.data.supplierCards.map((sup) => (
                            <div
                              key={sup.id}
                              className="p-3.5 rounded-xl bg-white dark:bg-slate-900 border border-[#c2c6d2] dark:border-slate-800 shadow-xs hover:border-[#004782] dark:hover:border-blue-700 transition-all"
                            >
                              <div className="flex items-start justify-between gap-2">
                                <div>
                                  <div className="flex items-center gap-2">
                                    <span className="text-[10px] font-mono font-bold bg-slate-100 dark:bg-slate-800 px-1.5 py-0.5 rounded text-slate-600 dark:text-slate-300">
                                      {sup.code}
                                    </span>
                                    <h4 className="font-bold text-[14px] text-[#101d28] dark:text-white">
                                      {sup.legalName}
                                    </h4>
                                  </div>
                                  <div className="text-[11px] text-slate-500 dark:text-slate-400 mt-1">
                                    生产地点: {sup.productionLocation} ｜ 供货: {sup.suppliedProduct}
                                  </div>
                                </div>
                                <span
                                  className={`text-[10px] font-bold px-2 py-0.5 rounded-full ${
                                    (sup.riskLevel ? levelBadge(sup.riskLevel) : NO_RISK_BADGE).className
                                  }`}
                                >
                                  {(sup.riskLevel ? levelBadge(sup.riskLevel) : NO_RISK_BADGE).label}
                                </span>
                              </div>

                              <div className="mt-3 pt-2.5 border-t border-slate-100 dark:border-slate-800 flex items-center justify-between text-[11px]">
                                <div className="flex items-center gap-2">
                                  <span className="bg-blue-50 text-[#004782] dark:bg-blue-950/60 dark:text-blue-300 px-2 py-0.5 rounded font-medium">
                                    {sup.tier}
                                  </span>
                                  <span className="text-slate-500">{sup.category}</span>
                                </div>
                                <button
                                  onClick={() => onSelectSupplier(sup)}
                                  className="text-[#004782] dark:text-blue-400 font-bold hover:underline flex items-center gap-0.5"
                                >
                                  <span>查看供应商档案</span>
                                  <span className="material-symbols-outlined text-[14px]">
                                    chevron_right
                                  </span>
                                </button>
                              </div>
                            </div>
                          ))}
                        </div>
                      </div>
                    )}

                    {/* 3. External Company Verification Card (天眼查 API) */}
                    {msg.data.externalCheckCard && (
                      <div className="p-4 rounded-xl bg-slate-50 dark:bg-slate-900/90 border-2 border-blue-200 dark:border-blue-900 shadow-sm space-y-3">
                        <div className="flex items-center justify-between border-b border-slate-200 dark:border-slate-800 pb-2">
                          <div className="flex items-center gap-2">
                            <span className="material-symbols-outlined text-[20px] text-blue-600">
                              verified
                            </span>
                            <span className="font-extrabold text-[15px] text-[#101d28] dark:text-white">
                              {msg.data.externalCheckCard.companyName}
                            </span>
                          </div>
                          <span className="text-[10px] font-bold px-2 py-0.5 rounded bg-blue-100 dark:bg-blue-900/60 text-[#004782] dark:text-blue-300">
                            {msg.data.externalCheckCard.source}
                          </span>
                        </div>

                        <div className="grid grid-cols-1 sm:grid-cols-3 gap-2 text-[11px]">
                          <div className="bg-white dark:bg-slate-800 p-2 rounded border border-slate-200 dark:border-slate-700">
                            <span className="text-slate-400 block">统一社会信用代码</span>
                            <span className="font-bold text-slate-800 dark:text-slate-100">
                              {msg.data.externalCheckCard.registrationNo}
                            </span>
                          </div>
                          <div className="bg-white dark:bg-slate-800 p-2 rounded border border-slate-200 dark:border-slate-700">
                            <span className="text-slate-400 block">经营状态</span>
                            <span className="font-bold text-emerald-600 dark:text-emerald-400">
                              {msg.data.externalCheckCard.operatingStatus}
                            </span>
                          </div>
                          <div className="bg-white dark:bg-slate-800 p-2 rounded border border-slate-200 dark:border-slate-700">
                            <span className="text-slate-400 block">核查时间</span>
                            <span className="font-bold text-slate-800 dark:text-slate-100">
                              {msg.data.externalCheckCard.checkTime}
                            </span>
                          </div>
                        </div>

                        {/* Candidate Companies */}
                        <div className="p-3 rounded-lg bg-white dark:bg-slate-800 border border-slate-200 dark:border-slate-700 space-y-1.5">
                          <div className="text-[11px] font-bold text-slate-600 dark:text-slate-300">
                            匹配候选企业：
                          </div>
                          <div className="space-y-1 text-[11px]">
                            {msg.data.externalCheckCard.candidates.map((candidate, index) => (
                              <div key={`${candidate.creditCode}-${index}`} className="flex items-center justify-between gap-2 px-2 py-1 bg-slate-50 dark:bg-slate-900 rounded">
                                <span className="font-medium text-slate-700 dark:text-slate-200 truncate">{candidate.name}</span>
                                <span className="text-slate-500 whitespace-nowrap">{candidate.status} · {candidate.creditCode}</span>
                              </div>
                            ))}
                          </div>
                        </div>

                        {/* Disclaimer */}
                        <div className="p-2.5 rounded-lg bg-amber-50 dark:bg-amber-950/40 border border-amber-200 dark:border-amber-900 text-[11px] text-amber-800 dark:text-amber-300 flex items-start gap-2">
                          <span className="material-symbols-outlined text-[16px] flex-shrink-0 mt-0.5">
                            info
                          </span>
                          <span>
                            {msg.data.externalCheckCard.isExternal
                              ? '此结果为清单外企业一次性核查快照，不自动加入内部常态监控，无对应内部供应商编码。'
                              : '该供应商在监控清单内；实时完整核查会写入正式告警，请在供应商页确认后执行。以下为最近一次已采集证据。'}
                          </span>
                        </div>
                      </div>
                    )}

                    {/* 4. TianYanCha Quota Card */}
                    {msg.data.quotaCard && (
                      <div className="p-4 rounded-xl bg-white dark:bg-slate-900 border border-[#c2c6d2] dark:border-slate-800 shadow-xs space-y-3">
                        <div className="flex items-center justify-between border-b border-slate-100 dark:border-slate-800 pb-2">
                          <div className="flex items-center gap-2">
                            <span className="material-symbols-outlined text-[18px] text-[#004782]">
                              account_balance_wallet
                            </span>
                            <span className="font-bold text-[14px] text-[#101d28] dark:text-white">
                              天眼查 API 接口调用配额
                            </span>
                          </div>
                          <span
                            className={`text-[10px] font-bold px-2 py-0.5 rounded-full ${
                              QUOTA_STATUS_BADGE[msg.data.quotaCard.status].className
                            }`}
                          >
                            {QUOTA_STATUS_BADGE[msg.data.quotaCard.status].label}
                          </span>
                        </div>

                        <div className="space-y-2.5 text-[12px]">
                          <div>
                            <div className="flex justify-between text-[#424751] dark:text-slate-400 mb-1">
                              <span>今日额度消耗</span>
                              <span className="font-mono font-bold text-[#101d28] dark:text-white">
                                {msg.data.quotaCard.dailyUsed} / {msg.data.quotaCard.dailyLimit} 次 (
                                {Math.round(
                                  (msg.data.quotaCard.dailyUsed / msg.data.quotaCard.dailyLimit) * 100
                                )}
                                %)
                              </span>
                            </div>
                            <div className="w-full h-2 bg-slate-100 dark:bg-slate-800 rounded-full overflow-hidden">
                              <div
                                className="h-full bg-[#185fa5] rounded-full transition-all duration-300"
                                style={{
                                  width: `${
                                    (msg.data.quotaCard.dailyUsed / msg.data.quotaCard.dailyLimit) *
                                    100
                                  }%`,
                                }}
                              ></div>
                            </div>
                          </div>

                          <div>
                            <div className="flex justify-between text-[#424751] dark:text-slate-400 mb-1">
                              <span>本月额度消耗</span>
                              <span className="font-mono font-bold text-[#101d28] dark:text-white">
                                {msg.data.quotaCard.monthlyUsed} / {msg.data.quotaCard.monthlyLimit} 次 (
                                {Math.round(
                                  (msg.data.quotaCard.monthlyUsed /
                                    msg.data.quotaCard.monthlyLimit) *
                                    100
                                )}
                                %)
                              </span>
                            </div>
                            <div className="w-full h-2 bg-slate-100 dark:bg-slate-800 rounded-full overflow-hidden">
                              <div
                                className="h-full bg-indigo-600 rounded-full transition-all duration-300"
                                style={{
                                  width: `${
                                    (msg.data.quotaCard.monthlyUsed /
                                      msg.data.quotaCard.monthlyLimit) *
                                    100
                                  }%`,
                                }}
                              ></div>
                            </div>
                          </div>
                        </div>

                        <div className="text-[11px] text-slate-400 pt-1 flex justify-between">
                          <span>重置时间: {msg.data.quotaCard.lastResetTime}</span>
                          <span>剩余每日额度: {msg.data.quotaCard.dailyLimit - msg.data.quotaCard.dailyUsed} 次</span>
                        </div>
                      </div>
                    )}
                  </div>
                )}
              </div>
            </motion.div>
          ))}
        </AnimatePresence>

          {/* 运行步骤时间线：每步一行、无行首图标；回答返回即整体撤下，不等展开队列。 */}
          {isTyping && <RiskAssistantStepTimeline rows={stepRows} />}

          <div ref={chatEndRef} />
        </div>

        {/* Chat Input Bar */}
        <div className="p-3 bg-white dark:bg-[#101d28] border-t border-[#c2c6d2] dark:border-slate-800 flex-shrink-0">
          <div className="pb-2 lg:hidden">
            <button
              type="button"
              onClick={() => setTemplatesOpen(true)}
              aria-haspopup="dialog"
              aria-expanded={templatesOpen}
              aria-label="打开提问模板"
              className="inline-flex items-center gap-1 rounded-full border border-[#c2c6d2] bg-white px-3 py-1 text-[11px] font-bold text-[#004782] shadow-xs transition-colors hover:bg-[#ecf4ff] dark:border-slate-700 dark:bg-slate-900 dark:text-blue-300 dark:hover:bg-slate-800"
            >
              <span className="material-symbols-outlined text-[14px]">list_alt</span>
              提问模板
            </button>
          </div>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              handleSend();
            }}
            className="flex items-center gap-2"
          >
            <input
              ref={inputRef}
              type="text"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              placeholder="请输入自然语言对话查询"
              className="flex-1 bg-[#f7f9ff] dark:bg-slate-800 border border-[#c2c6d2] dark:border-slate-700 rounded-xl px-4 py-2.5 text-[14px] text-[#101d28] dark:text-white focus:outline-none focus:ring-2 focus:ring-[#004782] transition-all"
            />

            {isTyping && (
              <button
                type="button"
                onClick={() => { void handleStop(); }}
                disabled={cancelling}
                className="border border-[#c2c6d2] dark:border-slate-700 text-[#424751] dark:text-slate-200 font-bold px-4 py-2.5 rounded-xl transition-all flex items-center gap-1.5 flex-shrink-0 disabled:opacity-50 hover:bg-slate-100 dark:hover:bg-slate-800"
              >
                <span>{cancelling ? '停止中' : '停止'}</span>
                <span className="material-symbols-outlined text-[18px]">stop_circle</span>
              </button>
            )}

            <button
              type="submit"
              disabled={!input.trim() || isTyping}
              className="bg-[#004782] hover:bg-[#185fa5] disabled:opacity-50 text-white font-bold px-5 py-2.5 rounded-xl transition-all flex items-center gap-1.5 shadow-xs flex-shrink-0"
            >
              <span>发送</span>
              <span className="material-symbols-outlined text-[18px]">send</span>
            </button>
          </form>
        </div>
      </div>

      <aside className="hidden min-h-0 lg:flex">
        <TemplatePanel onPick={applyTemplate} className="h-full w-full" />
      </aside>
      </div>

      {templatesOpen && (
        <div className="fixed inset-0 z-50 lg:hidden" role="dialog" aria-modal="true" aria-label="提问模板">
          <button
            type="button"
            className="absolute inset-0 bg-slate-900/40"
            aria-label="关闭提问模板"
            onClick={() => setTemplatesOpen(false)}
          />
          <div className="absolute inset-x-0 bottom-0 flex max-h-[72vh] flex-col overflow-hidden rounded-t-2xl border-t border-[#c2c6d2] bg-white shadow-2xl dark:border-slate-800 dark:bg-[#101d28]">
            <div className="mx-auto mt-2 h-1 w-10 rounded-full bg-slate-300 dark:bg-slate-600" />
            <TemplatePanel
              onPick={applyTemplate}
              onClose={() => setTemplatesOpen(false)}
              variant="sheet"
              className="min-h-0 flex-1"
            />
          </div>
        </div>
      )}
    </div>
  );
};
