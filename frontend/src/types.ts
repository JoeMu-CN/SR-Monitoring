export type RiskLevel = 'P1' | 'P2' | 'P3' | 'P4';

export interface RiskItem {
  id: string;
  companyName: string;
  vendorId?: string;
  location?: string;
  country?: string;
  level: RiskLevel;
  levelName: string; // 等级中文名，统一取自 riskLevels：P1 重大风险 / P2 高风险 / P3 中风险 / P4 低风险
  riskType: string; // 事件类型中文标签，e.g. "自然灾害", "司法风险"
  /** 事件类型原始码（后端 event_type），用于按风险类型筛选；历史数据可能缺失。 */
  eventType?: string;
  summary: string;
  aiConfidence: number; // e.g. 99.8
  updatedTime: string;
  matchType?: string; // e.g. "语义提取", "实体识别", "关键词匹配"
  source?: string; // e.g. "Reuters", "Gov API", "Bloomberg"
  tags?: string[];
  status: 'valid' | 'invalid';

  // 有效期派生状态（来自提醒/事件/信号的有效期字段）
  validityState?: string | null; // active|expired|revoked|superseded|conflicted|legacy（历史兼容：pending_classification|irrelevant）
  processingState?: string | null; // pending_classification|analyzed|filtered|no_trigger|classification_failed
  eventStartAt?: string | null; // 有效期起点（信号发布/采集时间优先）
  validUntil?: string | null; // 截止时间
  reviewDueAt?: string | null; // 复核时间
  validityReason?: {code: string; anchor_source: string; details: Record<string, unknown>};
  validityPolicyVersion?: string | null; // 策略版本指纹
  
  // Detailed information
  overallScore?: number; // e.g. 85 or 92
  eventCategory?: string; // e.g. "供应链 - 产能下降"
  impactScope?: string; // e.g. "华东区交付延迟 2-4 周"
  
  // Evidence chain
  evidenceChain?: {
    sourceName: string;
    sourceType: string;
    eventSummary: string;
    matchStatus: string;
    ruleTriggered: string;
    calculatedScore: number;
  };
  
  timeline?: {
    time: string;
    stage: string;
    title: string;
    description: string;
    details?: Record<string, string>;
  }[];
  
  scoreBreakdown?: {
    category: string;
    score: number;
    maxScore: number;
    weightPercent: number;
    contribution: number;
  }[];
  
  originalSignals?: {
    title: string;
    source: string;
    time: string;
  }[];
  
  matchReasons?: {
    entityMatch: string;
    locationMatch: string;
    keywords: string[];
  };

  // 组级口径（同供应商 + 同区域 + 同事件类型的合并组）；后端未部署时缺失。
  groupStatus?: string | null; // active|partially_expired|expired
  groupEventCount?: number;
  groupSourceCount?: number;
  groupExpiresMin?: string | null;
  groupExpiresMax?: string | null;
  /** 组内其他事件，供有效期甘特按成员展开。 */
  mergedEvents?: RiskItemMergedEvent[];
}

/**
 * 合并组内单个事件的前端结构。
 *
 * 字段与 EventValidityGantt 的 GanttMember 对齐（alertId/startAt/status/superseded），
 * 由后端 MergedEventRead 映射而来；有效区间缺失时回落到事件起止时间。
 */
export type RiskItemMergedEvent = {
  alertId: number;
  eventId: number;
  summary: string;
  sourceTitle: string;
  level: RiskLevel;
  /** 优先事件生效时间，回退发布时间。 */
  startAt: string | null;
  /** 提醒有效期截止时间。 */
  expiresAt: string | null;
  status: 'current' | 'expired';
  superseded?: boolean;
  /** 事件影响的供应商数；字段未落地时为 null。 */
  affectedSupplierCount?: number | null;
};

export interface Supplier {
  id: string;
  code: string; // e.g. VND-88392
  legalName: string; // 法人主体
  registrationNo: string; // 注册号
  registrationAddress?: string; // 工商注册地址
  productionLocation: string; // 生产地点
  productionAddress?: string;
  productionRegion?: string;
  productionCity?: string;
  productionDistrict?: string;
  countryRegion?: string;
  tier: string;
  category: string; // e.g. 微电子元件, 特种溶剂
  suppliedProduct: string; // 供应产品
  monitoringStatus: 'normal' | 'high_risk' | 'paused'; // 正常监控 | 存在当前风险 | 暂停监控
  riskLevel?: RiskLevel;
  riskScore?: number;
  lastUpdated: string;
}

export interface DataSource {
  id: string;
  code: string;
  name: string; // e.g. 工商数据接口, 司法诉讼爬虫
  type: string;
  credibility: number;
  schedule: string | null;
  endpointUrl: string | null;
  authType: 'none' | 'api_key' | 'bearer' | 'basic' | 'oauth2' | 'custom';
  loginConfig: Record<string, unknown>;
  credentialRef: string | null;
  apiKeyConfigured: boolean;
  apiKeyHint: string | null;
  description: string | null;
  adapterConfig: Record<string, unknown>;
  adapterStatus: 'builtin' | 'unconfigured' | 'draft' | 'published' | 'invalid';
  adapterVersion: number;
  adapterPublishedAt: string | null;
  accessStatus: 'ready' | 'throttled' | 'busy' | 'cooldown';
  accessCooldownUntil: string | null;
  accessLastHttpStatus: number | null;
  accessLastErrorKind: string | null;
  enabled: boolean;
  status: 'normal' | 'running' | 'warning' | 'error' | 'disabled';
  latency: string; // e.g. "正常运行", "运行中", "延迟 2h"
  lastSyncTime: string;
  itemCount: number; // 最近一次采集新增数
  totalSignalCount: number; // 累计信号数（历史存量）
  validSignalCount: number; // 有效期内信号数
  signalValidityDays: number | null; // 信源级信号有效期（天），null=永久
  validityMode: string | null; // 有效期模式：fixed_days|until_superseded|until_revoked|event_end_plus_grace|indefinite|null
  validityPolicy: import('./api').SourceValidityPolicy | null; // 完整有效期策略对象
  validityPolicyVersion: string | null; // 服务端生成的策略版本指纹
}

export interface MonitoringDimension {
  id: string;
  name: string; // e.g. 自然环境, 地缘政治, 法律合规, 财务健康
  icon: string;
  enabled: boolean;
  ruleId: string;
  severityScores: Record<string, number>; // 严重程度分值，0-35
  associationScores: Record<string, number>; // 关联类型分值，0-30
  impactScores?: Record<string, number>; // v2 影响强度代表分（0-100，内部兼容）
  certaintyCeilings?: Record<string, string>; // v2 关联确定性上限（P1-P4）
  impactMechanisms?: Record<string, number>; // v2 当前有效提醒按影响机制聚合的命中数
  impactPolicies?: Array<{mechanism: string; band: string; factor: string}>; // v2 该维度声明的影响机制表
  thresholds: {
    p1: number; // >= 85
    p2: number; // >= 65
    p3: number; // >= 40
  };
  matchColumns: string[]; // 启用的匹配柱（entity/location/product/country/industry）
  eventTypes: string[]; // 接管的事件类型
  forcedRules: import('./api').ForcedRuleRead[]; // 强制规则（只读展示）
  contentItems: string[];
  dataSources: Array<{
    code: string;
    name: string;
    status: 'connected' | 'planned' | 'external_tool';
    linked: boolean;
    enabled: boolean | null;
    adapterStatus: string | null;
    lastCollectedAt: string | null;
    validSignalCount: number | null;
  }>;
  source?: import('./api').DimensionRead;
}

export interface RuleEngineConfig {
  dimensions: MonitoringDimension[];
}

export interface ToolCall {
  id: string;
  toolName: string; // e.g. "query_suppliers_database", "external_check_tianyancha"
  description: string; // e.g. "调用重点供应商核心库"
  params: Record<string, unknown>;
  result?: Record<string, unknown>;
  durationMs: number;
  status: 'success' | 'warning' | 'failed';
  resultCount?: number;
}

export interface ExternalCompanyCheck {
  companyName: string;
  registrationNo: string;
  operatingStatus: string;
  candidates: Array<{name: string; creditCode: string; status: string}>;
  checkTime: string;
  source: string;
  isExternal: boolean;
  /** monitored_supplier：清单内供应商的已采集证据；external：清单外一次性核查。 */
  scope?: 'external' | 'monitored_supplier';
}

export interface TianYanChaQuota {
  dailyUsed: number;
  dailyLimit: number;
  monthlyUsed: number;
  monthlyLimit: number;
  lastResetTime: string;
  status: 'normal' | 'warning' | 'exceeded';
}

export interface ChatMessage {
  id: string;
  sender: 'user' | 'assistant';
  timestamp: string;
  content: string;
  toolCalls?: ToolCall[];
  plan?: import('./api').AgentPlanRead | null;
  answerDetail?: import('./api').AgentAnswerRead | null;
  data?: {
    riskCards?: RiskItem[];
    supplierCards?: Supplier[];
    externalCheckCard?: ExternalCompanyCheck;
    quotaCard?: TianYanChaQuota;
  };
}
