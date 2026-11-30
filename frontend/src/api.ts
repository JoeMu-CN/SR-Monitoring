import {riskLevelName} from './riskLevels';
import type {DataSource, MonitoringDimension, RiskItem, RiskLevel, Supplier} from './types';

/* ── 有效期策略类型（任务 8-10 后端已实现，任务 11 前端对齐） ───────── */

export type ValidityMode = 'fixed_days' | 'until_superseded' | 'until_revoked' | 'event_end_plus_grace' | 'indefinite';

/**
 * 生命周期状态。前 6 个是当前语义；`pending_classification` / `irrelevant`
 * 仅用于未迁移环境的历史数据兼容，不再由新写入产生。
 */
export type ValidityState = 'active' | 'expired' | 'superseded' | 'revoked' | 'conflicted' | 'legacy' | 'pending_classification' | 'irrelevant';

/** 处理状态：与生命周期正交，由后端 `processing_state` 列维护。 */
export type ProcessingState = 'pending_classification' | 'analyzed' | 'filtered' | 'no_trigger' | 'classification_failed';

export type LifecycleAction = 'assert' | 'confirm' | 'revoke' | 'supersede';

export type ValidityProfile = string;

export interface SourceValidityPolicy {
  readonly profile?: ValidityProfile | null;
  readonly mode: ValidityMode;
  readonly fixed_days?: number | null;
  readonly grace_days?: number | null;
  readonly critical_grace_days?: number | null;
}

export type ValidityAnchorSource = 'published_at' | 'collected_at' | 'official_valid_until' | 'event_end' | 'legacy';

export interface ValidityReasonRead {
  readonly code: string;
  readonly anchor_source: ValidityAnchorSource;
  readonly details: Record<string, unknown>;
}

export const VALIDITY_MODE_LABELS: Record<ValidityMode, string> = {
  fixed_days: '固定天数',
  until_superseded: '替代时失效',
  until_revoked: '撤销时失效',
  event_end_plus_grace: '事件结束+宽限',
  indefinite: '长期有效',
};

export const VALIDITY_STATE_LABELS: Record<ValidityState, string> = {
  active: '有效',
  expired: '已过期',
  superseded: '已替代',
  revoked: '已撤销',
  conflicted: '冲突',
  legacy: '旧版兼容',
  /** 历史兼容：旧数据可能仍带此生命周期值，读取时不应报错。 */
  pending_classification: '待分类',
  /** 历史兼容：旧终态“不相关/预筛不相关”，现统一表述为「已过滤」。 */
  irrelevant: '已过滤',
};

/** 处理状态中文映射（与生命周期徽标并列展示）。 */
export const PROCESSING_STATE_LABELS: Record<ProcessingState, string> = {
  pending_classification: '待分析',
  analyzed: '已分析',
  filtered: '已过滤',
  no_trigger: '未触发（数据积累中）',
  classification_failed: '分类失败',
};

/** 有效期原因码中文映射；覆盖后端 risks/signals 实际写入的全部原因码。 */
export const VALIDITY_REASON_LABELS: Record<string, string> = {
  active: '有效',
  effective_signal_support: '存在有效信号支撑',
  no_effective_signal_support: '无有效信号支撑',
  deadline_reached: '已到有效期截止',
  classification_failed: '分类失败待复核',
  classification_resolved: '分类已确认',
  pending_classification: '等待分类',
  anchor_fallback: '时间锚点降级',
  policy_resolved: '策略已解析',
  superseded_by_newer_version: '被更新版本取代',
  same_authority_time_conflict: '权威时间冲突',
  quarantine_promoted: '隔离后恢复采集',
  two_consecutive_misses: '连续两次未命中',
  legacy_unmigrated: '历史数据未迁移',
  filtered_out: '已过滤',
};

/**
 * 未知原因码不裸露英文码，统一回落到中文说明。
 * 行情只做记录、不做分析：新行情信号被后端放行到「仅记录」终态时，
 * 过滤细节是 `filtered_out / field=market_recorded`，必须读成「仅记录（未判定）」，
 * 不能被读成「已过滤/不相关」。旧的 `market_indicator/accumulating` 继续保留兼容。
 */
export const formatValidityReasonLabel = (code: string, details?: Record<string, unknown>): string => {
  if (code === 'filtered_out' && details?.filter === 'market_recorded') {
    return '仅记录（未判定）';
  }
  if (code === 'filtered_out' && details?.filter === 'market_indicator' && details?.reason === 'accumulating') {
    return '数据积累中';
  }
  return VALIDITY_REASON_LABELS[code] ?? '其他原因';
};

/** 未知有效期状态不裸露英文码，统一回落到中文说明；与原因码兜底同一原则。 */
export const formatValidityState = (state: string): string => VALIDITY_STATE_LABELS[state as ValidityState] ?? '其他状态';

/** 未知处理状态不裸露英文码，统一回落到中文说明。 */
export const formatProcessingState = (state: string): string => PROCESSING_STATE_LABELS[state as ProcessingState] ?? '其他处理状态';

export type ResearchTaskType = 'manual' | 'daily' | 'weekly';
export type ResearchTaskStatus = 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled';
export type ResearchTaskEventStatus = 'pending' | 'running' | 'succeeded' | 'failed' | 'skipped' | 'info';
export type ResearchReportStatus = 'draft' | 'submitted' | 'rejected';
export type ResearchReviewStatus = 'pending' | 'approved' | 'rejected';
export type ResearchWorkerRuntimeStatus = 'online' | 'stale' | 'stopped';
export type ResearchWorkerOverallStatus = 'online' | 'stale' | 'offline';

export interface ResearchTaskRead {
  id: number;
  owner_user_id: number;
  task_type: ResearchTaskType;
  topic: string;
  supplier_scope: number[];
  source_urls: string[];
  budget_snapshot: Record<string, unknown>;
  search_queries_used: number;
  search_results_used: number;
  input_tokens_used: number;
  output_tokens_used: number;
  cost_amount: string;
  current_step: string | null;
  status: ResearchTaskStatus;
  execution_requested_at: string | null;
  cancel_requested_at: string | null;
  worker_id: string | null;
  lease_until: string | null;
  attempts: number;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  error: string | null;
}

export interface ResearchTaskEventRead {
  id: number;
  task_id: number;
  event_type: string;
  node_key: string;
  parent_node_key: string | null;
  status: ResearchTaskEventStatus;
  label: string;
  detail: Record<string, unknown>;
  occurred_at: string;
}

export interface ResearchWorkerRead {
  worker_id: string;
  mode: string;
  orchestrator: 'legacy' | 'langgraph';
  status: ResearchWorkerRuntimeStatus;
  started_at: string;
  last_seen_at: string;
  stopped_at: string | null;
}

export interface ResearchWorkerStatusRead {
  checked_at: string;
  stale_after_seconds: number;
  status: ResearchWorkerOverallStatus;
  workers: ResearchWorkerRead[];
}

export interface ResearchSourceRead {
  id: number;
  task_id: number;
  url: string;
  title: string | null;
  source_type: string;
  credibility_tier: string;
  http_status: number | null;
  content_excerpt: string | null;
  retrieved_at: string;
}

export interface ResearchClaimDraft {
  claim_id: string;
  claim_type: 'fact' | 'inference' | 'forecast';
  text: string;
  citation_ids: string[];
  confidence: number | null;
}

export interface ResearchCitationDraft {
  citation_id: string;
  url: string;
  quote: string;
  verified: boolean;
}

export interface ResearchReportDraft {
  title: string;
  disclaimer: string;
  facts: ResearchClaimDraft[];
  inferences: ResearchClaimDraft[];
  forecasts: ResearchClaimDraft[];
  citations: ResearchCitationDraft[];
}

export interface ResearchReportRead {
  id: number;
  task_id: number;
  title: string;
  draft: ResearchReportDraft;
  status: ResearchReportStatus;
  review_status: ResearchReviewStatus;
  model_version: string | null;
  created_at: string;
  updated_at: string;
}

export interface RiskAlertRead {
  id: number;
  level: RiskLevel;
  score: number;
  score_detail: Record<string, unknown>;
  status: string;
  supplier_id: number;
  supplier_name: string;
  event_id: number;
  event_type: string;
  event_subtype: string | null;
  event_summary: string;
  event_start_at: string | null;
  event_end_at: string | null;
  confidence: number;
  match_type: string;
  match_reasons: string[];
  match_evidence: Array<Record<string, unknown>>;
  source_title: string;
  source_url: string | null;
  published_at: string | null;
  updated_at: string;
  expires_at: string | null;
  expiry_kind: string;
  validity_state: ValidityState | null;
  /** 代表信号的处理状态；后端无法确定时为 null。 */
  processing_state?: ProcessingState | null;
  valid_until: string | null;
  /** 提醒有效期起点：信号发布时间/采集时间优先，缺失时回退事件开始/创建时间。 */
  valid_from?: string | null;
  review_due_at: string | null;
  validity_policy_version: string | null;
  validity_reason: ValidityReasonRead;
  /** 同供应商 + 同区域 + 时间重叠 + 同事件类型的提醒合并展示数（含自身）。 */
  merged_count?: number;
  /** 组内其他事件；不含当前这条提醒自身的事件。 */
  merged_events?: MergedEventRead[];
  // 组级口径：同供应商 + 同区域 + 同事件类型的合并组。后端未部署时整体缺失，页面按缺省降级。
  /** 合并组生命周期状态（active / partially_expired / expired）。 */
  group_status?: string | null;
  /** 合并组内事件数。 */
  group_event_count?: number | null;
  /** 合并组内信源数。 */
  group_source_count?: number | null;
  /** 合并组内最早有效期截止时间。 */
  group_expires_min?: string | null;
  /** 合并组内最晚有效期截止时间。 */
  group_expires_max?: string | null;
}

/** 合并展示组内的单个事件（事件与提醒都保留，仅展示层聚合）。 */
export interface MergedEventRead {
  alert_id: number;
  event_id: number;
  level: RiskLevel;
  score: number;
  event_type: string;
  event_subtype: string | null;
  event_summary: string;
  event_start_at: string | null;
  event_end_at: string | null;
  source_title: string;
  source_url: string | null;
  published_at: string | null;
  // 增量字段：供供应商视图的有效期甘特使用；后端未部署时缺失。
  valid_from?: string | null;
  expires_at?: string | null;
  validity_state?: ValidityState | null;
  status?: string | null;
  version_superseded?: boolean | null;
  supplier_count?: number | null;
}

export interface EventSignalEvidence {
  readonly signal_id: number;
  readonly title: string;
  readonly content: string;
  readonly url: string | null;
  readonly published_at: string | null;
  readonly collected_at: string;
  readonly validity_state: ValidityState | null;
  readonly processing_state?: ProcessingState | null;
}

export interface EventEntityEvidence {
  readonly name: string;
  readonly normalized_name: string | null;
  readonly registry_no: string | null;
}

export interface EventLocationEvidence {
  readonly name: string;
  readonly country_code: string | null;
  readonly region: string | null;
  readonly city: string | null;
  readonly district: string | null;
  readonly latitude: number | null;
  readonly longitude: number | null;
  readonly radius_km: number | null;
}

export interface EventDetailRead {
  readonly id: number;
  readonly dedup_key: string;
  readonly event_type: string;
  readonly event_subtype: string | null;
  readonly severity: string;
  readonly summary: string;
  readonly start_at: string | null;
  readonly end_at: string | null;
  readonly confidence: number;
  readonly created_at: string;
  readonly signals: readonly EventSignalEvidence[];
  readonly entities: readonly EventEntityEvidence[];
  readonly locations: readonly EventLocationEvidence[];
  readonly validity_state: ValidityState | null;
  readonly valid_until: string | null;
  readonly review_due_at: string | null;
  readonly validity_policy_version: string | null;
  readonly validity_reason: ValidityReasonRead;
  /** 受影响供应商；后端未部署该增量字段时缺失，页面按空态降级。 */
  readonly suppliers?: readonly EventSupplierAlert[];
}

/** 事件详情内的受影响供应商（事件级展示，一行一个供应商的当前提醒）。 */
export interface EventSupplierAlert {
  readonly supplier_id: number;
  readonly supplier_name: string;
  readonly level: RiskLevel;
  readonly score: number;
  /** 提醒状态原始码（current / expired 等）。 */
  readonly alert_status: string;
  readonly expires_at: string | null;
  /** 该供应商的提醒是否已被新版本事件替代。 */
  readonly version_superseded: boolean;
  /**
   * 对应提醒 ID，用于跳转 /risks/:alertId。
   * 契约未声明该字段：缺失时供应商行不可点击，只做展示。
   */
  readonly alert_id?: number | null;
}

interface RiskAlertListResponse { items: RiskAlertRead[]; total: number }

/**
 * 当前提醒全量分级计数（GET /api/v1/risk-alerts/summary）。
 *
 * 与列表接口的区别：列表只返回单页（前端固定 limit=100）行数，本接口按全库当前
 * 口径聚合，不受分页影响；与 /dashboard/summary 的当前统计共用同一判活条件。
 */
export interface RiskAlertSummary {
  /** 当前有效快照下的 P1–P4 计数，恒含四档、顺序固定。 */
  readonly level_counts: readonly DashboardLevelCount[];
  /** 当前有效提醒总数，等于 level_counts 之和。 */
  readonly total_current: number;
  /** 当前有效事件数（增量字段；后端未部署时缺失，调用方回落 total_current）。 */
  readonly total_events?: number;
  /** 当前受影响供应商数（增量字段；后端未部署时缺失）。 */
  readonly total_suppliers?: number;
}

/* ── 风险事件簇契约（GET /api/v1/risk-event-clusters） ─────────────────────── */

/** 事件簇查询口径：current=当前有效簇，expired=已失效簇。 */
export type RiskEventState = 'current' | 'expired';

/** 事件簇状态：全活跃 / 部分成员失效 / 全部失效。 */
export type RiskEventClusterStatus = 'active' | 'partially_expired' | 'expired';

/** 簇内的单个成员事件（一个事件可对应多条信源与多个供应商）。 */
export interface RiskEventClusterMember {
  event_id: number;
  summary: string;
  source_code: string;
  source_title: string;
  published_at: string | null;
  valid_from: string | null;
  expires_at: string | null;
  validity_state: ValidityState | null;
  supplier_count: number;
  max_level: RiskLevel;
  /** 失效原因；仍有效时为 null。 */
  expired_reason: 'event_expired' | 'alert_expired' | 'version_superseded' | null;
  /**
   * 该成员事件涉及的供应商清单（事件级）。
   * 后端按等级 P1→P4、同级按供应商名排序并已去重；字段缺失或为空时前端回落到 `supplier_count` 计数。
   */
  suppliers?: EventSupplierAlert[];
}

/** 风险事件簇：同事件类型 + 同地区 + 同时间窗的事件聚合。 */
export interface RiskEventCluster {
  cluster_id: string;
  event_type: string;
  title: string;
  region_label: string;
  event_count: number;
  supplier_count: number;
  max_level: RiskLevel;
  level_counts: Array<{level: RiskLevel; count: number}>;
  expires_min: string | null;
  expires_max: string | null;
  status: RiskEventClusterStatus;
  members: RiskEventClusterMember[];
}

export interface RiskEventClusterListResponse {
  items: RiskEventCluster[];
  total: number;
  limit: number;
  offset: number;
}

/**
 * 事件簇汇总（GET /api/v1/risk-event-clusters/summary）。
 *
 * 固定为当前有效口径：统计条的事件/簇/供应商/风险组四个数字都取这里，
 * 与已失效视图的列表条数分离。
 */
export interface RiskEventClusterSummary {
  /** 当前风险事件数（事件级，非提醒级）。 */
  current_events: number;
  /** 当前事件簇数。 */
  current_clusters: number;
  /** 当前风险组数（同供应商+同区域的合并组）。 */
  current_groups: number;
  /** 当前提醒数。 */
  current_alerts: number;
  /** 当前受影响供应商数。 */
  current_suppliers: number;
  as_of: string;
}

/* ── 情报聚合契约（GET /api/v1/intelligence?tab=policy|industry） ──────────── */

/** 情报分类：policy=政策情报，industry=行业情报；与后端维度键一一对应。 */
export type IntelligenceCategory = 'policy' | 'industry';

export interface IntelligenceReportRead {
  id: number;
  event_id: number;
  category: IntelligenceCategory;
  /** skipped = 门控判定不值得进入情报页（列表默认不返回，仅供 status=skipped 抽查）。 */
  status: 'ready' | 'failed' | 'skipped';
  title: string;
  event_summary: string;
  event_type: string;
  event_subtype: string | null;
  event_start_at: string | null;
  source_code: string;
  source_name: string;
  source_url: string | null;
  published_at: string | null;
  report_zh: string | null;
  suggestions: string[];
  provider: string;
  model: string;
  prompt_version: string;
  error: string | null;
  /** 门控判定依据；仅 status='skipped' 的行有值。 */
  gate_reason?: string | null;
  generated_at: string | null;
}

export interface IntelligenceReportListResponse {
  items: IntelligenceReportRead[];
  total: number;
  limit: number;
  offset: number;
}

/* ── 总览汇总契约（任务 4 后端 GET /dashboard/summary?days=7|30|90） ───────── */

export type DashboardWindowDays = 7 | 30 | 90;

export interface DashboardLevelCount {
  readonly level: RiskLevel;
  readonly count: number;
}

export interface DashboardEventTypeCount {
  readonly event_type: string;
  readonly count: number;
}

/** 来源采集新鲜度：每来源最近一次采集运行的完成时间与状态。 */
export interface DashboardSourceHealth {
  readonly id: number;
  readonly code: string;
  readonly name: string;
  readonly enabled: boolean;
  readonly last_run_at: string | null;
  readonly last_run_status: string | null;
}

/** 来源分布：同一提醒关联到某来源去重计数，多来源可重复归属；各来源之和可大于当前提醒总数，非互斥占比。 */
export interface DashboardSourceDistributionItem {
  readonly source_id: number;
  readonly code: string;
  readonly name: string;
  readonly count: number;
}

export interface DashboardSummary {
  /** 当前有效快照下的 P1–P4 计数，恒含四档、顺序固定，不随 days 变化。 */
  readonly level_counts: readonly DashboardLevelCount[];
  /** 当前有效提醒总数（同一只读快照），不随 days 变化。 */
  readonly total_current: number;
  /** 过去 24 小时内创建且当前仍有效的提醒数（兼容字段，非自然日）。 */
  readonly today_new: number;
  readonly type_distribution: readonly DashboardEventTypeCount[];
  /** 最近提醒：updated_at DESC, id DESC，最多 10 条。 */
  readonly recent_alerts: readonly RiskAlertRead[];
  readonly sources: readonly DashboardSourceHealth[];
  /** 数据截至时间（聚合快照点，UTC ISO）。 */
  readonly as_of: string;
  readonly window_start: string;
  /** 服务端回显的窗口天数（7|30|90）。 */
  readonly window_days: number;
  /** 窗口 [window_start, as_of) 内创建的全部提醒行，含已失效。 */
  readonly period_new_count: number;
  readonly supplier_total: number;
  readonly active_supplier_total: number;
  readonly source_distribution: readonly DashboardSourceDistributionItem[];
  readonly retention_window_days: number;
  /** days 超出已配置提醒保留期时为 true：更早的期间新增可能已被清理，历史不完整。 */
  readonly history_may_be_partial: boolean;
}

/** 大屏按日趋势点；date 为 UTC 自然日 YYYY-MM-DD，count 为当日新增的当前有效提醒组数。 */
export interface DashboardTrendPoint {
  readonly date: string;
  readonly count: number;
}

/**
 * 大屏供应商省/地区点位。有供应商但无命中提醒时 alert_count=0、max_level=null，
 * 前端以空心圆展示；同一供应商多个站点会落在多个省/地区，各点计数非互斥。
 */
export interface DashboardGeoRiskPoint {
  readonly name: string;
  readonly country_code: string | null;
  readonly region: string | null;
  readonly city: string | null;
  readonly latitude: number;
  readonly longitude: number;
  readonly supplier_count: number;
  readonly site_count: number;
  readonly alert_count: number;
  readonly level_counts: readonly DashboardLevelCount[];
  readonly max_level: RiskLevel | null;
}

/** 供应商站点实际点位：一个站点一个点，只返回有完整经纬度的启用站点。 */
export interface DashboardGeoRiskSitePoint {
  readonly supplier_id: number;
  readonly site_id: number;
  readonly supplier_name: string;
  readonly site_name: string;
  readonly address: string;
  readonly country_code: string;
  readonly region: string | null;
  readonly city: string | null;
  readonly latitude: number;
  readonly longitude: number;
  readonly alert_count: number;
  readonly level_counts: readonly DashboardLevelCount[];
  readonly max_level: RiskLevel | null;
}

/** 供应商站点城市聚合点；仅统计启用供应商且有完整坐标的站点。 */
export interface DashboardGeoSupplierPoint {
  readonly city: string;
  readonly country_code: string;
  readonly latitude: number;
  readonly longitude: number;
  readonly supplier_count: number;
  readonly site_count: number;
}

/** GET /api/v1/dashboard/analytics?days=7|30|90：地图与趋势补充数据。 */
export interface DashboardAnalytics {
  readonly as_of: string;
  readonly window_days: number;
  readonly trend: readonly DashboardTrendPoint[];
  readonly risk_points: readonly DashboardGeoRiskPoint[];
  readonly risk_sites: readonly DashboardGeoRiskSitePoint[];
  readonly supplier_points: readonly DashboardGeoSupplierPoint[];
  readonly unlocated_alert_count: number;
}

export interface SupplierRead {
  id: number;
  supplier_code: string;
  legal_name: string;
  country_code: string;
  registry_no: string | null;
  registration_address: string | null;
  industry: string | null;
  /** 结算币种（ISO 4217，如 USD/CNY）；历史数据可能未回填，按可空读取。 */
  settlement_currency?: string | null;
  raw_materials: string[];
  enabled: boolean;
  updated_at: string;
  aliases: Array<{id: number; alias: string; language: string | null}>;
  sites: Array<{
    id: number;
    site_name: string;
    country_code: string;
    region: string | null;
    city: string | null;
    district: string | null;
    address: string;
    latitude: number | null;
    longitude: number | null;
  }>;
  products: Array<{id: number; name: string; keywords: string[]}>;
}

export interface SupplierListItem extends SupplierRead {
  current_risk_level: RiskLevel | null;
  current_risk_score: number | null;
}

export interface SupplierListResponse {
  items: SupplierListItem[];
  total: number;
  limit: number;
  offset: number;
}

/** 名录单页展示所需的聚合结果：total 沿用服务端同一筛选口径的总数。 */
export interface SupplierCollection {
  items: SupplierListItem[];
  total: number;
}

export type SupplierStatusFilter = 'all' | 'active' | 'normal' | 'high_risk' | 'paused';

// 后端 GET /api/v1/suppliers 的 limit 上限为 100（Query(le=100)），全量加载按该上限分页拉取。
export const SUPPLIER_MAX_LIMIT = 100;

// 监控状态在后端只有 enabled 与 has_current_alert 两个维度，这里固定四种前端语义的映射。
const supplierStatusFilterParams: Record<SupplierStatusFilter, ReadonlyArray<readonly [string, string]>> = {
  all: [],
  active: [['enabled', 'true']],
  normal: [['enabled', 'true'], ['has_current_alert', 'false']],
  high_risk: [['enabled', 'true'], ['has_current_alert', 'true']],
  paused: [['enabled', 'false']],
};

/** 供应商列表查询串：单页全量加载按后端上限分页，搜索与监控状态口径必须与后端一致。 */
const supplierListUrl = (query: string, status: SupplierStatusFilter, offset: number) => {
  const params = new URLSearchParams({limit: String(SUPPLIER_MAX_LIMIT), offset: String(offset)});
  if (query) params.set('q', query);
  for (const [key, value] of supplierStatusFilterParams[status]) params.set(key, value);
  return `/api/v1/suppliers?${params.toString()}`;
};

export interface DataSourceRead {
  id: number;
  code: string;
  name: string;
  source_type: string;
  credibility: number;
  schedule: string | null;
  endpoint_url?: string | null;
  auth_type?: 'none' | 'api_key' | 'bearer' | 'basic' | 'oauth2' | 'custom';
  login_config?: Record<string, unknown>;
  credential_ref?: string | null;
  api_key_configured?: boolean;
  api_key_hint?: string | null;
  description?: string | null;
  adapter_config?: Record<string, unknown>;
  adapter_status?: 'builtin' | 'unconfigured' | 'draft' | 'published' | 'invalid';
  adapter_version?: number;
  adapter_published_at?: string | null;
  access_status?: 'ready' | 'throttled' | 'busy' | 'cooldown';
  access_cooldown_until?: string | null;
  access_last_http_status?: number | null;
  access_last_error_kind?: string | null;
  enabled: boolean;
  created_at?: string;
  updated_at?: string;
  total_signal_count?: number;
  valid_signal_count?: number;
  signal_validity_days?: number | null;
  validity_policy?: SourceValidityPolicy | null;
  validity_policy_version?: string | null;
  applies_to?: 'new_signals_only';
}

export interface SourceSignalRead {
  readonly id: number;
  readonly external_id: string | null;
  readonly title: string;
  readonly content: string;
  readonly url: string | null;
  readonly published_at: string | null;
  readonly collected_at: string;
  readonly validity_profile: ValidityProfile | null;
  readonly validity_state: ValidityState | null;
  /** 处理状态：待分析/已分析/已过滤/未触发/分类失败。 */
  readonly processing_state: ProcessingState;
  readonly valid_from: string | null;
  readonly valid_until: string | null;
  readonly review_due_at: string | null;
  readonly validity_mode: ValidityMode | null;
  readonly validity_key: string | null;
  readonly lifecycle_action: LifecycleAction;
  readonly validity_policy_version: string | null;
  readonly validity_reason: ValidityReasonRead;
  /** 后端受控摘要：报告信号取重点摘要，其余回落 content 截断；空值由后端给稳定占位。 */
  readonly summary: string;
}

/* ── 天眼查多维度核查报告（后端 TycRiskReport，Todo 6/10 契约） ───────── */

export type TycDimensionStatus = 'success' | 'empty' | 'error' | 'quota_exhausted' | 'busy';

export type TycRiskLevel = '高风险' | '警示' | '中风险' | '低风险';

export interface TycDimensionFinding {
  readonly key: string;
  readonly name: string;
  readonly status: TycDimensionStatus;
  readonly risk_level: TycRiskLevel | null;
  readonly hit: boolean;
  readonly summary: string;
  readonly evidence_refs: readonly string[];
  readonly raw_ref: string | null;
}

export interface TycRiskReport {
  readonly report_kind: 'supplier_profile';
  readonly company_name: string;
  readonly supplier_code: string;
  readonly credit_code: string | null;
  readonly reg_status: string | null;
  readonly generated_at: string;
  readonly period_key: string;
  readonly dimensions: readonly TycDimensionFinding[];
  readonly overview?: {
    readonly risk_stats: readonly {
      readonly scope: string;
      readonly risk_type: string;
      readonly risk_level: TycRiskLevel;
      readonly count: number;
    }[];
    readonly related_subjects: readonly {
      readonly name: string;
      readonly risk_types: readonly string[];
    }[];
  } | null;
}

export interface SourceSignalDetailRead extends SourceSignalRead {
  readonly report: TycRiskReport | null;
  readonly report_truncated: boolean;
}

export interface SourceSignalListResponse {
  readonly source: {
    readonly id: number;
    readonly code: string;
    readonly name: string;
    readonly signal_validity_days: number | null;
    readonly validity_policy: SourceValidityPolicy | null;
  };
  readonly items: readonly SourceSignalRead[];
  readonly total: number;
  readonly limit: number;
  readonly offset: number;
}

export interface DataSourceAuditLogRead {
  id: number;
  source_id: number | null;
  action: string;
  actor_role: string;
  actor_id: string | null;
  changes: Record<string, unknown>;
  created_at: string;
}

export interface DataSourceWritePayload {
  code: string;
  name: string;
  source_type: string;
  credibility: number;
  schedule: string | null;
  endpoint_url: string | null;
  auth_type: DataSourceRead['auth_type'];
  login_config: Record<string, unknown>;
  credential_ref: string | null;
  api_key?: string | null;
  description: string | null;
  adapter_config?: Record<string, unknown> | null;
  enabled: boolean;
  signal_validity_days?: number | null;
  validity_policy?: SourceValidityPolicy | null;
}

export interface AdapterPreviewResponse {
  fetched_count: number;
  items: Array<{
    external_id: string | null;
    title: string;
    content: string;
    url: string | null;
    published_at: string | null;
  }>;
}

export interface CollectionRunRead {
  id: number;
  source_id: number;
  started_at: string;
  finished_at: string | null;
  status: string;
  fetched_count: number;
  created_count: number;
  duplicate_count: number;
  error: string | null;
}

export interface RunAllSourcesItem {
  source_id: number;
  code: string;
  status: 'succeeded' | 'failed' | 'skipped' | 'error' | 'deferred';
  created_count: number;
  reason?: string | null;
}

export interface RunAllSourcesResult {
  total: number;
  succeeded: number;
  failed: number;
  deferred: number;
  skipped: number;
  items: RunAllSourcesItem[];
}

/** 单源采集任务的终态结果（后端 collection_jobs.result）。 */
export interface SingleCollectionResult {
  run_id: number;
  fetched_count: number;
  created_count: number;
  duplicate_count: number;
}

export type CollectionJobStatus =
  | 'queued'
  | 'running'
  | 'succeeded'
  | 'failed'
  | 'deferred'
  | 'partial';

/** POST /sources/{id}/run 与 /sources/run-all 的受理凭据：采集在后台执行。 */
export interface CollectionJobAccepted {
  job_id: number;
  kind: 'single' | 'all';
  status: CollectionJobStatus;
  source_id: number | null;
}

/** GET /sources/collection-jobs/{id} 的轮询快照。 */
export interface CollectionJobRead {
  id: number;
  kind: 'single' | 'all';
  status: CollectionJobStatus;
  source_id: number | null;
  source_ids: number[];
  total: number;
  completed: number;
  succeeded: number;
  failed: number;
  skipped: number;
  deferred: number;
  result: SingleCollectionResult | RunAllSourcesResult | null;
  error: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}

/** 天眼查逐工具五态计数（后端 ToolOutcomeCounts）。 */
export interface ToolOutcomeCounts {
  readonly success_with_records: number;
  readonly empty: number;
  readonly error: number;
  readonly quota_exhausted: number;
  readonly busy: number;
}

/** 天眼查单供应商同步核查（POST /api/v1/sources/{id}/run-tyc-batch?supplier_id=）结果契约。 */
export interface TycBatchRunResult {
  readonly source_id: number;
  /** 该供应商的真实 SHA-256 分片桶位（0 起始），用于与周度分片核对。 */
  readonly shard_index: number;
  readonly shard_count: number;
  readonly supplier_id: number | null;
  /** 本轮纳入核查的供应商数；单供应商手动核查固定为 1。 */
  readonly targeted_count: number;
  /** 实际发起过天眼查调用的次数；额度耗尽时小于 targeted_count。 */
  readonly attempted_count: number;
  readonly created_count: number;
  readonly duplicate_count: number;
  /** 天眼查返回无命中（empty）的次数。 */
  readonly empty_count: number;
  readonly failed_count: number;
  /** 调用额度耗尽导致本轮提前停止。 */
  readonly quota_exhausted: boolean;
  /** 逐工具五态计数：至少按 tool_name 聚合 success_with_records/empty/error/quota_exhausted/busy。 */
  readonly per_tool_counts: Readonly<Record<string, ToolOutcomeCounts>>;
}

export interface DimensionSourceRead {
  code: string;
  name: string;
  declared_status: 'connected' | 'planned' | 'external_tool';
  linked: boolean;
  enabled: boolean | null;
  adapter_status: string | null;
  last_collected_at: string | null;
  valid_signal_count: number | null;
}

export interface DimensionInputSourceRead {
  code: string;
  name: string;
  signal_count: number;
  latest_at: string | null;
}

export interface DimensionInputsRead {
  declared_total: number;
  declared_linked: number;
  declared_enabled: number;
  observed: DimensionInputSourceRead[];
  has_input: boolean;
}

export interface ForcedRuleRead {
  name: string;
  description: string;
  event_types: string[];
  event_subtypes: string[];
  match_types: string[];
  forced_level: string;
  reason: string;
}

/**
 * 全局评分与强制规则草稿（对应后端 GlobalScoringPatch；PUT 为合并语义）。
 * 只包含全局层可写字段：不含 match_columns/event_types（那是维度层）。
 */
export interface GlobalScoringPatchPayload {
  severity_scores?: Record<string, number>;
  association_scores?: Record<string, number>;
  credibility_weight?: number;
  timeliness_with_date?: number;
  timeliness_without_date?: number;
  product_relevance_score?: number;
  p1_min?: number;
  p2_min?: number;
  p3_min?: number;
  strong_match_types?: string[];
  alert_expiry_days?: number;
  forced_rules?: ForcedRuleRead[];
}

/**
 * 维度配置草稿（对应后端 DimensionConfigPatch；维度 PUT 与 /test 草稿预览共用）。
 */
export interface DimensionConfigPatchPayload {
  match_columns?: string[];
  event_types?: string[];
  severity_scores?: Record<string, number>;
  association_scores?: Record<string, number>;
  credibility_weight?: number;
  timeliness_with_date?: number;
  timeliness_without_date?: number;
  product_relevance_score?: number;
  p1_min?: number;
  p2_min?: number;
  p3_min?: number;
  strong_match_types?: string[];
  alert_expiry_days?: number;
  forced_rules?: ForcedRuleRead[];
}

/**
 * 全局评分与强制规则配置读模型（GET/PUT/DELETE /rule-engine/global-config）。
 * 只描述全局层：effective = 代码默认 + 全局行；defaults = 代码默认（forced_rules
 * 含可全局化的维度追加）。维度增量造成的遮蔽通过 shadowed_by 披露。
 */
export interface GlobalScoringConfigRead {
  source: 'configured' | 'default';
  enabled: boolean;
  effective: Record<string, unknown>;
  defaults: Record<string, unknown>;
  shadowed_by: Record<string, string[]>;
  forced_rules_shadowed_by: string[];
  dropped_dimension_rules: Array<Record<string, unknown>>;
}

export interface DimensionTraceEventRead {
  event_type: string;
  event_subtype: string | null;
  severity: string;
  summary: string;
  confidence: number;
  published_at: string | null;
  source_name: string | null;
}

/** 轨迹路由：该提醒评分时的历史归属维度；match_columns 取该维度当前合并配置。 */
export interface DimensionTraceRoutingRead {
  key: string;
  label: string;
  match_columns: string[];
}

export interface DimensionTraceMatchRead {
  match_type: string;
  match_reasons: string[];
  match_evidence: Array<Record<string, unknown>>;
}

export interface DimensionTraceScoreRead {
  total: number;
  level: string;
  detail: Record<string, unknown>;
  level_cap: string | null;
  forced_rule: Record<string, unknown> | null;
}

/** 样例选择器条目：该维度最近一条 current 提醒的摘要。 */
export interface DimensionTraceSampleRead {
  id: number;
  supplier_id: number;
  supplier_name: string;
  level: string;
  event_summary: string;
  updated_at: string;
}

/**
 * 维度运行轨迹（GET /rule-engine/dimensions/{key}/trace）。
 * available=false 表示该维度当前没有 current 提醒（HTTP 仍为 200）。
 */
export interface DimensionTraceRead {
  available: boolean;
  event: DimensionTraceEventRead | null;
  routing: DimensionTraceRoutingRead | null;
  match: DimensionTraceMatchRead | null;
  score: DimensionTraceScoreRead | null;
  samples: DimensionTraceSampleRead[];
}

export interface DimensionRead {
  key: string;
  label: string;
  description: string;
  content_items: string[];
  data_sources: DimensionSourceRead[];
  event_types: string[];
  match_columns: string[];
  enabled: boolean;
  has_override: boolean;
  active_alerts: number;
  scoring: {
    rule_version?: string;
    severity_scores?: Record<string, number>;
    association_scores?: Record<string, number>;
    impact_scores?: Record<string, number>;
    certainty_ceilings?: Record<string, string>;
    impact_mechanisms?: Record<string, number>;
    impact_policies?: Array<{mechanism: string; band: string; factor: string}>;
    credibility_weight?: number;
    p1_min?: number;
    p2_min?: number;
    p3_min?: number;
    alert_expiry_days?: number;
    forced_rules?: ForcedRuleRead[];
    [key: string]: unknown;
  };
}

export interface RuleEngineOptions {
  match_columns: string[];
  event_types: Array<{value: string; label: string}>;
  event_subtypes: Array<{value: string; label: string}>;
}

export interface SandboxRequest {
  event_type: string;
  event_subtype?: string | null;
  severity: 'critical' | 'high' | 'medium' | 'low';
  organizations: Array<{name: string; aliases: string[]; registry_no: string | null}>;
  locations: Array<{
    name: string;
    country_code?: string | null;
    region?: string | null;
    city?: string | null;
    district?: string | null;
  }>;
  affected_products: string[];
  affected_industries: string[];
  summary: string;
  credibility: number;
  has_published_at: boolean;
  // —— 未保存草稿预览（与后端 SandboxRequest 对齐；不传时行为与旧请求一致） ——
  /** 草稿作用的维度 key；提供 draft_config 时必填 */
  dimension_key?: string | null;
  /** 该维度的草稿覆盖（与保存路径同构的合并与边界校验） */
  draft_config?: DimensionConfigPatchPayload | null;
  /** 全局评分/强制规则的草稿覆盖（与全局 PUT 同构的合并语义） */
  global_config?: GlobalScoringPatchPayload | null;
}

export interface SandboxCandidate {
  supplier_id: number;
  supplier_name: string;
  match_type: string;
  association_score: number;
  reasons: string[];
  score: number;
  level: 'P1' | 'P2' | 'P3' | 'P4';
  score_detail: Record<string, unknown>;
}

export interface SandboxResult {
  dimension: {key: string; label: string; match_columns: string[]} | null;
  message?: string;
  candidates: SandboxCandidate[];
}

export interface SignalFilterConfig {
  high_impact: string[];
  priority_countries: string[];
  list_sources: string[];
  source: 'default' | 'configured';
  updated_at?: string | null;
}

export interface SignalFilterConfigUpdate {
  high_impact?: string[];
  priority_countries?: string[];
  list_sources?: string[];
}

export interface ToolCallRead {
  name: string;
  arguments: Record<string, unknown>;
  result: Record<string, unknown>;
}

export interface SourceOnboardingDraftRead {
  id: number;
  agent_session_id: number | null;
  source_id: number | null;
  actor_id: string | null;
  current_step: string;
  answers: Record<string, string>;
  created_at: string;
  updated_at: string;
}

export interface SourceOnboardingDraftBoxItem {
  kind: 'in_progress' | 'adapter_draft' | 'pending_enable';
  title: string;
  detail: string;
  draft_id: number | null;
  session_id: number | null;
  source_id: number | null;
  source_code: string | null;
  current_step: string | null;
  updated_at: string;
}

export interface AgentPlanRead {
  task_type: string;
  entities: string[];
  time_window: string | null;
  steps: string[];
  clarification: string | null;
}

export interface AgentConclusionRead {
  text: string;
  kind: 'fact' | 'inference' | 'prediction';
  evidence_refs: string[];
}

export interface AgentEvidenceRead {
  id: string;
  type: string;
  title: string;
  source: string | null;
  url: string | null;
  summary: string | null;
}

export interface AgentProposedActionRead {
  type: 'navigate' | 'suggest_query' | 'open_verify';
  label: string;
  payload: Record<string, unknown>;
}

export interface AgentAnswerRead {
  summary: string;
  conclusions: AgentConclusionRead[];
  evidence: AgentEvidenceRead[];
  gaps: string[];
  next_questions: string[];
  proposed_actions: AgentProposedActionRead[];
}

export interface ChatStreamHandlers {
  onPlan?: (plan: AgentPlanRead | null) => void;
  onStep?: (step: {kind: AgentStepKind; tool: string | null}) => void;
  onToken?: (text: string) => void;
  onDone?: (response: ChatResponse) => void;
  onError?: (message: string) => void;
}

export interface ChatResponse {
  session_id: number;
  answer: string;
  tool_calls: ToolCallRead[];
  onboarding_draft?: SourceOnboardingDraftRead | null;
  plan?: AgentPlanRead | null;
  answer_detail?: AgentAnswerRead | null;
}

// 助手运行期增量步骤（GET /api/v1/chat/steps/{run_token}）。
// kind 固定四态：analyzing（理解问题）/ tool_start（工具开始）/ tool_done（工具完成）/ finalizing（生成回答）。
export type AgentStepKind = 'analyzing' | 'tool_start' | 'tool_done' | 'finalizing';

export interface AgentStepRead {
  index: number;
  kind: AgentStepKind;
  tool: string | null;
  detail: string | null;
}

export interface AgentRunStepsRead {
  run_token: string;
  status: 'running' | 'done' | 'cancelled' | 'failed' | 'unknown';
  steps: AgentStepRead[];
}

export interface AgentSessionListItem {
  id: number;
  title: string;
  agent_kind: string;
  message_count: number;
  updated_at: string;
}

export interface AgentSessionListResponse {
  items: AgentSessionListItem[];
}

export interface AgentMessageRead {
  id: number;
  role: 'user' | 'assistant';
  content: string;
  tool_calls: ToolCallRead[];
  answer_detail?: AgentAnswerRead | null;
  created_at: string;
}

export interface AgentSessionRead {
  id: number;
  title: string;
  agent_kind: string;
  messages: AgentMessageRead[];
}

export interface AgentStatusRead {
  llm_configured: boolean;
  model: string;
  tyc_enabled: boolean;
  max_steps: number;
}

export interface SystemHealth { status: string; database: string }

// —— 只读监控健康聚合（GET /api/v1/system/monitoring-health，沿用 source_status_view 权限）。
// 契约与 backend/app/scheduler/health_schemas.py 一一对应：只含稳定枚举、计数与时间戳。
export type MonitoringOverallStatus = 'ok' | 'degraded' | 'unknown' | 'inactive';
export type MonitoringSourceState = 'ok' | 'failed' | 'overdue' | 'never_run' | 'disabled' | 'on_demand' | 'invalid_schedule';

// 调度器当前进行中的工作快照：来源采集（collecting）或待处理信号解析（processing_signal）。
// 只暴露来源标识、阶段与信号 ID，不含标题或正文；空数组表示空闲。
export type MonitoringSchedulerWorkKind = 'source_collection' | 'pending_signal_processing';
export type MonitoringSchedulerWorkStage = 'collecting' | 'processing_signal';

export interface MonitoringSchedulerWork {
  readonly kind: MonitoringSchedulerWorkKind;
  readonly job_key: string;
  /** 来源采集的信源 ID；待处理信号批次不绑定单一信源，为 null。 */
  readonly source_id: number | null;
  /** 来源采集的信源名称；待处理信号批次为 null。 */
  readonly source_name: string | null;
  readonly stage: MonitoringSchedulerWorkStage;
  /** 任务登记的开始时间；缺失时为 null，不得编造运行时长。 */
  readonly started_at: string | null;
  /** 待处理信号解析对应的信号 ID；来源采集或批次级观测为 null。 */
  readonly item_id: number | null;
}

// 计划任务：调度器注册表中的下一次触发时间；next_run_at 为 null 表示暂无后续排期。
export interface MonitoringScheduledJob {
  readonly job_id: string;
  readonly name: string;
  /** 下一次触发时间（ISO 8601）；null 表示该任务暂无后续排期。 */
  readonly next_run_at: string | null;
}

// 最近执行记录的状态：与后端 job 运行状态一一对应，前端按穷举映射渲染。
export type MonitoringScheduledRunStatus = 'running' | 'completed' | 'error' | 'missed' | 'max_instances';

// 单次执行的结构化结果：后端只给已登记的摘要与计数，前端不推算、不补零。
export interface SchedulerRunResultMetric {
  readonly label: string;
  readonly value: number;
}

export interface SchedulerRunResult {
  readonly summary: string;
  /** 处理过程计数（抓取/新增/重复等）；旧记录可能缺失。 */
  readonly metrics?: readonly SchedulerRunResultMetric[];
  /** 产出计数（新增信号等）；旧记录可能缺失。 */
  readonly outputs?: readonly SchedulerRunResultMetric[];
}

// 最近执行记录：已落库的调度运行事实（时间戳与状态码），不含异常文本或日志。
export interface MonitoringScheduledRun {
  readonly id: number;
  readonly job_id: string;
  readonly name: string;
  readonly status: MonitoringScheduledRunStatus;
  readonly scheduled_run_at: string;
  readonly started_at: string | null;
  readonly finished_at: string | null;
  /** 结构化执行结果；历史记录或失败执行可能没有。 */
  readonly result?: SchedulerRunResult | null;
}

// 单个任务最近执行：GET /api/v1/system/scheduler-runs/{job_id}。
export interface SchedulerRunHistory {
  readonly job_id: string;
  readonly items: readonly MonitoringScheduledRun[];
}

export interface MonitoringSchedulerHealth {
  status: 'unknown' | 'ok' | 'stale';
  last_heartbeat_at: string | null;
  age_seconds: number | null;
  interval_seconds: number;
  stale_after_seconds: number;
  /** 当前进行中的调度工作；[] 表示空闲。 */
  readonly current_work: readonly MonitoringSchedulerWork[];
  /** 已注册的计划任务及下一次触发时间；[] 表示暂无排期。 */
  readonly scheduled_jobs: readonly MonitoringScheduledJob[];
  /** 最近执行记录（已落库事实）；[] 表示暂无历史。 */
  readonly recent_runs: readonly MonitoringScheduledRun[];
}

export interface MonitoringProcessingRun {
  status: 'idle' | 'running' | 'succeeded' | 'failed';
  started_at: string | null;
  finished_at: string | null;
  processed: number;
  filtered: number;
  failed: number;
}

export interface MonitoringProcessingHealth {
  total: number;
  classification_failed: number;
  backlog_over_1h: number;
  oldest_pending_age_seconds: number | null;
  /** 处理状态分布；旧响应可能缺省，读取时按空对象处理。 */
  processing_state_counts?: Record<string, number>;
  last_run: MonitoringProcessingRun;
}

export interface MonitoringSourceHealth {
  source_id: number;
  code: string;
  name: string;
  state: MonitoringSourceState;
  reason_code: string;
  last_success_at: string | null;
  last_attempt_at: string | null;
  next_expected_at: string | null;
}

export interface MonitoringHealthRead {
  as_of: string;
  overall: MonitoringOverallStatus;
  scheduler: MonitoringSchedulerHealth;
  processing: MonitoringProcessingHealth;
  sources: MonitoringSourceHealth[];
}

// 原始调度日志：由 scheduler 容器写入共享卷，Web 只读 tail；不含日志目录或路径。
export type SchedulerLogUnavailableReason = 'not_configured' | 'missing' | 'unreadable';

export interface SchedulerLogPage {
  readonly available: boolean;
  readonly reason: SchedulerLogUnavailableReason | null;
  readonly lines: readonly string[];
  readonly next_cursor: string | null;
  readonly reset: boolean;
  readonly truncated: boolean;
  readonly updated_at: string | null;
}

export interface AIReviewSummary {
  needs_review: number;
  filtered: number;
  analyzed_without_alert: number;
}

export interface AIReviewItem {
  id: number;
  signal_id: number;
  title: string;
  content: string;
  url: string | null;
  provider: string;
  model: string;
  status: string;
  started_at: string;
  review_reason: string | null;
}

export type UserRole = 'viewer' | 'risk_analyst' | 'risk_admin' | 'platform_admin';

export type UserStatus = 'pending' | 'active' | 'disabled';

export interface AuthUser {
  id: number;
  username: string;
  email: string | null;
  display_name: string | null;
  role: UserRole;
  status: UserStatus;
  last_login_at: string | null;
  created_at: string;
  /**
   * 已分配负责供应商数量（后端列表接口总会返回）。
   *
   * 可选是因为登录响应与历史构造对象未必带该字段，读取处一律按 0 兜底。
   */
  supplier_count?: number;
}

/** 用户负责的供应商条目：只暴露多选控件需要的三个字段。 */
export interface UserSupplierItem {
  id: number;
  supplier_code: string;
  legal_name: string;
}

/** 推送管理矩阵行：用户基本信息 + 四个推送开关 + 已分配供应商数量。 */
export interface PushMatrixRow {
  user_id: number;
  username: string;
  display_name: string | null;
  role: UserRole;
  email: string | null;
  push_p1: boolean;
  push_p2: boolean;
  push_p3: boolean;
  push_monthly_report: boolean;
  supplier_count: number;
}

/** 矩阵单行更新：只提交发生变化的行，未提交的行保持原样。 */
export type PushMatrixUpdate = Pick<PushMatrixRow, 'user_id' | 'push_p1' | 'push_p2' | 'push_p3' | 'push_monthly_report'>;

export interface AuthMeResponse {
  user: AuthUser;
  permissions: string[];
}

export interface UserCreatePayload {
  readonly username: string;
  readonly password: string;
  readonly display_name?: string;
  readonly email?: string;
  readonly role?: UserRole;
}

export interface UserUpdatePayload {
  readonly role?: UserRole;
  readonly status?: UserStatus;
  readonly display_name?: string;
  readonly email?: string;
}

export interface PasswordResetPayload {
  readonly new_password: string;
}

export class ApiError extends Error {
  constructor(
    public readonly status: number,
    message: string,
    public readonly detail?: unknown,
  ) {
    super(message);
    this.name = 'ApiError';
  }
}

// FastAPI/Pydantic 校验错误的精确中文化映射：只替换已知英文消息，其余消息与结构化 detail 原样保留。
const pydanticMessageLabels: Record<string, string> = {
  'Field required': '缺少必填参数',
};

function formatDetail(raw: unknown, status: number): string {
  if (typeof raw === 'string') return raw;
  if (
    typeof raw === 'object' && raw !== null && !Array.isArray(raw)
    && 'message' in raw && typeof raw.message === 'string'
  ) {
    return raw.message;
  }
  if (Array.isArray(raw)) {
    const msgs = raw
      .map((item) => {
        if (typeof item === 'object' && item !== null && 'msg' in item) {
          return typeof item.msg === 'string' ? (pydanticMessageLabels[item.msg] ?? item.msg) : null;
        }
        return null;
      })
      .filter((m): m is string => m !== null);
    if (msgs.length > 0) return msgs.join('；');
  }
  return `HTTP ${status}`;
}

export interface SupplierCreatePayload {
  supplier_code: string;
  legal_name: string;
  country_code: string;
  registry_no: string | null;
  registration_address: string | null;
  industry: string | null;
  /** 结算币种：显式传 null 表示清空，缺省表示不参与本次提交。 */
  settlement_currency?: string | null;
  raw_materials: string[];
  enabled: boolean;
  aliases: Array<{alias: string; language: string | null}>;
  sites: Array<{
    site_name: string;
    country_code: string;
    region: string | null;
    city: string | null;
    district: string | null;
    address: string;
    latitude: number | null;
    longitude: number | null;
  }>;
  products: Array<{name: string; keywords: string[]}>;
}

export type SupplierUpdatePayload = Omit<SupplierCreatePayload, 'supplier_code' | 'aliases' | 'sites' | 'products'> & {
  expected_updated_at?: string;
  aliases: Array<{id?: number; alias: string; language: string | null}>;
  sites: Array<{id?: number; site_name: string; country_code: string; region: string | null; city: string | null; district: string | null; address: string; latitude: number | null; longitude: number | null}>;
  products: Array<{id?: number; name: string; keywords: string[]}>;
};

export interface SupplierDeletionImpactRead {
  can_delete: boolean;
  match_count: number;
  alert_count: number;
  sites_count: number;
  products_count: number;
  aliases_count: number;
  blocked_reason: string | null;
}

/* ── 行情指标（对齐 backend/app/market/schemas.py） ─────────────────── */

export type MarketIndicatorStatus = 'tripped' | 'normal' | 'accumulating';
export type MarketIndicatorDirection = 'up' | 'down' | 'both';
export type MarketSeverity = 'critical' | 'high' | 'medium' | 'low';
export type MarketConfigSource = 'default' | 'configured';

export interface MarketSeverityBand {
  threshold_pct: number;
  severity: MarketSeverity;
}

/** 指标判定口径：持续/冲击双条件 + 最小观察点数 + 方向 + 严重性分档。 */
export interface MarketIndicatorThresholds {
  sustained_change_pct: number;
  sustained_window: number;
  shock_change_pct: number;
  shock_window: number;
  min_observations: number;
  direction: MarketIndicatorDirection;
  episode_gap: number;
  severity_bands: MarketSeverityBand[];
}

/** 最近一个观察点；无观察点时三项全空，不用 0 冒充现值。 */
export interface MarketIndicatorLatest {
  observed_at: string | null;
  value: number | null;
  change_pct: number | null;
}

/** 窗口统计：累计变动与方向符合设定范围内的单日最大变动绝对值。 */
export interface MarketIndicatorStats {
  observations: number;
  sustained_change_pct: number | null;
  shock_max_day_pct: number | null;
}

/** 序列上的一个观察点：只给时间与现值，不回传整条原始报文。 */
export interface MarketIndicatorPoint {
  observed_at: string;
  value: number;
}

export interface MarketIndicatorItem {
  code: string;
  label: string;
  source_code: string;
  source_name: string | null;
  unit: string;
  latest: MarketIndicatorLatest;
  stats: MarketIndicatorStats;
  thresholds: MarketIndicatorThresholds;
  status: MarketIndicatorStatus;
  series: MarketIndicatorPoint[];
  latest_alert_id: number | null;
}

export interface MarketIndicatorListResponse {
  generated_at: string;
  items: MarketIndicatorItem[];
}

/** 单指标放大走势：按天数回看观察点，只用于「记录」展示，不含任何判定结论。 */
export interface MarketIndicatorSeriesResponse {
  code: string;
  label: string;
  unit: string;
  days: number;
  points: MarketIndicatorPoint[];
}

/** LLM 解读状态：pending 表示尚无解读，failed 表示上次生成失败。 */
export type MarketInsightStatus = 'ready' | 'failed' | 'pending';

/** 单指标解读：非 ready 时 report_zh / generated_at 可为空，suggestions 为空数组。 */
export interface MarketInsightItem {
  code: string;
  label: string;
  status: MarketInsightStatus;
  report_zh: string | null;
  suggestions: string[];
  generated_at: string | null;
  error: string | null;
}

/** 行情解读整页响应：GET 只读与 POST 生成返回同一结构。 */
export interface MarketInsightResponse {
  enabled: boolean;
  provider: string;
  model: string;
  prompt_version: string;
  generated_at: string | null;
  /** 读数已变、解读需要重算的指标代码。 */
  stale_codes: string[];
  items: MarketInsightItem[];
}

export interface MarketConfigIndicator {
  code: string;
  label: string;
  source_code: string;
  unit: string;
  enabled: boolean;
  overridden: boolean;
  effective: MarketIndicatorThresholds;
  defaults: MarketIndicatorThresholds;
}

export interface MarketConfigRead {
  key: string;
  source: MarketConfigSource;
  updated_at: string | null;
  /** 判定总开关（默认 false）：关闭时行情只记录，不产事件与提醒。 */
  analysis_enabled: boolean;
  indicators: MarketConfigIndicator[];
}

/**
 * 单指标覆盖补丁：只发送真正改动的字段（后端按 `exclude_unset` 合并），
 * 未出现的字段沿用当前生效值。越界值与未知指标代码由后端 422 兜底。
 */
export interface MarketConfigIndicatorPatch {
  enabled?: boolean;
  label?: string;
  direction?: MarketIndicatorDirection;
  sustained_change_pct?: number;
  sustained_window?: number;
  shock_change_pct?: number;
  shock_window?: number;
  min_observations?: number;
  episode_gap?: number;
  severity_bands?: MarketSeverityBand[];
}

export interface MarketConfigUpdatePayload {
  /** 顶层总开关；省略则本次不改。 */
  analysis_enabled?: boolean;
  indicators: Record<string, MarketConfigIndicatorPatch>;
}

async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const headers = new Headers(options.headers);
  const method = (options.method ?? 'GET').toUpperCase();
  if (!['GET', 'HEAD', 'OPTIONS'].includes(method) && typeof document !== 'undefined') {
    const csrfCookie = document.cookie.split('; ').find((item) => item.split('=', 1)[0].endsWith('_csrf'));
    if (csrfCookie) headers.set('X-CSRF-Token', csrfCookie.split('=').slice(1).join('='));
  }
  const response = await fetch(path, {...options, headers, credentials: 'include'});
  if (!response.ok) {
    const payload = await response.json().catch(() => null) as {detail?: unknown} | null;
    throw new ApiError(response.status, formatDetail(payload?.detail, response.status), payload?.detail);
  }
  if (response.status === 204) return undefined as T;
  return response.json() as Promise<T>;
}

async function streamChat(
  payload: {question: string; session_id: number | null; run_token: string | null},
  handlers: ChatStreamHandlers,
): Promise<void> {
  const headers = new Headers({
    'Content-Type': 'application/json',
    Accept: 'text/event-stream',
  });
  if (typeof document !== 'undefined') {
    const csrfCookie = document.cookie.split('; ').find((item) => item.split('=', 1)[0].endsWith('_csrf'));
    if (csrfCookie) headers.set('X-CSRF-Token', csrfCookie.split('=').slice(1).join('='));
  }
  const response = await fetch('/api/v1/chat/stream', {
    method: 'POST',
    headers,
    credentials: 'include',
    body: JSON.stringify(payload),
  });
  if (!response.ok) {
    const body = await response.json().catch(() => null) as {detail?: unknown} | null;
    throw new ApiError(response.status, formatDetail(body?.detail, response.status), body?.detail);
  }
  if (response.body === null) {
    throw new Error('浏览器不支持流式响应');
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  let finished = false;

  const dispatch = (block: string): void => {
    const data = block
      .split('\n')
      .filter((line) => line.startsWith('data:'))
      .map((line) => line.slice(5).trim())
      .join('\n');
    if (!data) return;
    let event: Record<string, unknown>;
    try {
      event = JSON.parse(data) as Record<string, unknown>;
    } catch {
      return;
    }
    switch (event.type) {
      case 'plan':
        handlers.onPlan?.((event.plan as AgentPlanRead | null) ?? null);
        break;
      case 'step': {
        const kind = typeof event.kind === 'string' ? event.kind : '';
        if (kind === 'analyzing' || kind === 'tool_start' || kind === 'tool_done' || kind === 'finalizing') {
          handlers.onStep?.({
            kind,
            tool: typeof event.tool === 'string' ? event.tool : null,
          });
        }
        break;
      }
      case 'token':
        if (typeof event.text === 'string') handlers.onToken?.(event.text);
        break;
      case 'done':
        finished = true;
        handlers.onDone?.(event.response as ChatResponse);
        break;
      case 'error':
        finished = true;
        handlers.onError?.(typeof event.message === 'string' ? event.message : '风险查询助手暂时不可用');
        break;
      default:
        break;
    }
  };

  while (true) {
    const {done, value} = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, {stream: true});
    let boundary = buffer.indexOf('\n\n');
    while (boundary >= 0) {
      dispatch(buffer.slice(0, boundary));
      buffer = buffer.slice(boundary + 2);
      boundary = buffer.indexOf('\n\n');
    }
  }
  if (!finished) {
    handlers.onError?.('流式连接中断，请重试');
  }
}

export const api = {
  auth: {
    me: () => request<AuthMeResponse>('/api/v1/auth/me'),
    login: (username: string, password: string) => request<AuthUser>('/api/v1/auth/login', {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({username, password}),
    }),
    logout: () => request<{detail: string}>('/api/v1/auth/logout', {method: 'POST'}),
    listUsers: () => request<readonly AuthUser[]>('/api/v1/auth/users'),
    createUser: (payload: UserCreatePayload) => request<AuthUser>('/api/v1/auth/users', {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload),
    }),
    updateUser: (id: number, payload: UserUpdatePayload) => request<AuthUser>(`/api/v1/auth/users/${id}`, {
      method: 'PATCH', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload),
    }),
    resetPassword: (id: number, payload: PasswordResetPayload) => request<{detail: string}>(`/api/v1/auth/users/${id}/password-reset`, {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload),
    }),
    // 用户负责的供应商：risk_analyst 的实时推送范围数据源。
    getUserSuppliers: (id: number) => request<readonly UserSupplierItem[]>(`/api/v1/auth/users/${id}/suppliers`),
    // 全量替换负责供应商；空数组表示清空，非空仅 risk_analyst 可提交。
    updateUserSuppliers: (id: number, supplierIds: readonly number[]) => request<readonly UserSupplierItem[]>(`/api/v1/auth/users/${id}/suppliers`, {
      method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({supplier_ids: [...supplierIds]}),
    }),
  },
  // 推送管理矩阵：行=全部用户，列=P1/P2/P3/月报；viewer 行四列恒为 false。
  notifications: {
    getPushMatrix: () => request<readonly PushMatrixRow[]>('/api/v1/notifications/push-matrix'),
    updatePushMatrix: (items: readonly PushMatrixUpdate[]) => request<readonly PushMatrixRow[]>('/api/v1/notifications/push-matrix', {
      method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({items: [...items]}),
    }),
  },
  alerts: () => request<RiskAlertListResponse>('/api/v1/risk-alerts?status=current&limit=100'),
  // 已失效提醒历史：供应商视图切到「已失效」时懒加载，单页 100 条。
  alertHistory: (limit = 100, offset = 0) => request<RiskAlertListResponse>(
    `/api/v1/risk-alerts?status=expired&limit=${limit}&offset=${offset}`,
  ),
  // 当前提醒全量计数：概览口径专用，不受上面列表 limit=100 的单页截断影响。
  alertSummary: () => request<RiskAlertSummary>('/api/v1/risk-alerts/summary'),
  alert: (id: number) => request<RiskAlertRead>(`/api/v1/risk-alerts/${id}`),
  dashboardSummary: (days: DashboardWindowDays) => request<DashboardSummary>(`/api/v1/dashboard/summary?days=${days}`),
  // 大屏地图与趋势：与 summary 分开请求，失败时主面板仍可展示。
  dashboardAnalytics: (days: DashboardWindowDays) => request<DashboardAnalytics>(`/api/v1/dashboard/analytics?days=${days}`),
  event: (id: number) => request<EventDetailRead>(`/api/v1/events/${id}`),
  /**
   * 事件详情（风险事件视图）：与 api.event 同一后端端点，语义上按事件查看。
   * suppliers 为增量字段，后端未部署时缺失。
   */
  eventDetail: (id: number) => request<EventDetailRead>(`/api/v1/events/${id}`),
  // 风险事件簇列表：current=当前有效，expired=已失效（切换时懒加载）。
  riskEventClusters: (state: RiskEventState, limit = 20, offset = 0) => request<RiskEventClusterListResponse>(
    `/api/v1/risk-event-clusters?state=${state}&limit=${limit}&offset=${offset}`,
  ),
  // 事件簇汇总固定当前口径，用于统计条与总览主 KPI。
  riskEventClusterSummary: () => request<RiskEventClusterSummary>('/api/v1/risk-event-clusters/summary'),
  intelligence: (tab: IntelligenceCategory, limit = 20, offset = 0) => request<IntelligenceReportListResponse>(
    `/api/v1/intelligence?tab=${tab}&limit=${limit}&offset=${offset}`,
  ),
  intelligenceReport: (id: number) => request<IntelligenceReportRead>(`/api/v1/intelligence/${id}`),
  suppliers: () => request<SupplierListResponse>('/api/v1/suppliers?limit=100'),
  /**
   * 供应商候选搜索：单页取前 100 条，用于「负责供应商」多选控件。
   *
   * 与 supplierAll 不同——这里按关键字取第一页，不做全量分页聚合，避免一次搜索拉全量名录。
   */
  searchSuppliers: (keyword: string) => request<SupplierListResponse>(
    `/api/v1/suppliers?q=${encodeURIComponent(keyword)}&limit=${SUPPLIER_MAX_LIMIT}&offset=0`,
  ),
  /**
   * 名录单页展示：按后端单次上限逐页拉取并聚合，直到取满同一筛选口径的 total。
   * 依赖 total 而不是「拿到空页」来终止，避免后端截断或并发增删导致漏数据/死循环。
   */
  supplierAll: async (query: string, status: SupplierStatusFilter): Promise<SupplierCollection> => {
    const items: SupplierListItem[] = [];
    let total = 0;
    for (let offset = 0; ; offset += SUPPLIER_MAX_LIMIT) {
      const page = await request<SupplierListResponse>(supplierListUrl(query, status, offset));
      items.push(...page.items);
      total = page.total;
      if (items.length >= total) break;
      if (page.items.length === 0) break;
    }
    return {items, total};
  },
  sources: () => request<DataSourceRead[]>('/api/v1/sources'),
  sourcesAdmin: () => request<DataSourceRead[]>('/api/v1/sources/admin'),
  // limit 省略时不下发该参数，沿用服务端默认页大小；需要整页拉取时显式指定。
  sourceSignals: (sourceId: number, scope: 'valid' | 'all', offset: number, limit?: number) => request<SourceSignalListResponse>(
    `/api/v1/sources/${sourceId}/signals?scope=${scope}&offset=${offset}${limit === undefined ? '' : `&limit=${limit}`}`,
  ),
  // 单条采集记录详情：按需返回完整 content 与结构化报告（report 为 null 表示非报告记录）。
  sourceSignalDetail: (sourceId: number, signalId: number, signal?: AbortSignal) => request<SourceSignalDetailRead>(
    `/api/v1/sources/${sourceId}/signals/${signalId}`, signal ? {signal} : {},
  ),
  createSource: (payload: DataSourceWritePayload) => request<DataSourceRead>('/api/v1/sources', {
    method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload),
  }),
  updateSource: (id: number, payload: Partial<DataSourceWritePayload>) => request<DataSourceRead>(`/api/v1/sources/${id}`, {
    method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload),
  }),
  deleteSource: (id: number) => request<{deleted: boolean; id: number; code: string}>(`/api/v1/sources/${id}`, {method: 'DELETE'}),
  sourceAuditLogs: (sourceId?: number) => request<{items: DataSourceAuditLogRead[]; total: number}>(
    `/api/v1/sources/audit-logs?limit=100${sourceId ? `&source_id=${sourceId}` : ''}`,
  ),
  previewSource: (payload: {
    source_code: string;
    adapter_config: Record<string, unknown>;
    auth_type: 'none' | 'api_key' | 'bearer';
    credential_ref: string | null;
    login_config: Record<string, unknown>;
  }) => request<AdapterPreviewResponse>('/api/v1/sources/preview', {
    method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload),
  }),
  publishSource: (id: number) => request<DataSourceRead>(`/api/v1/sources/${id}/publish`, {method: 'POST'}),
  collectionRuns: () => request<{items: CollectionRunRead[]; total: number}>('/api/v1/collection-runs?limit=100'),
  dimensions: () => request<DimensionRead[]>('/api/v1/rule-engine/dimensions'),
  dimensionInputs: (key: string, days = 30) => request<DimensionInputsRead>(`/api/v1/rule-engine/dimensions/${key}/inputs?days=${days}`),
  ruleEngineOptions: () => request<RuleEngineOptions>('/api/v1/rule-engine/match-columns'),
  testRuleEngine: (payload: SandboxRequest) => request<SandboxResult>('/api/v1/rule-engine/test', {
    method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload),
  }),
  // 维度运行轨迹（观察态真实数据）；alert_id 为空时取该维度最近一条 current 提醒
  dimensionTrace: (key: string, alertId?: number) => request<DimensionTraceRead>(
    `/api/v1/rule-engine/dimensions/${key}/trace${alertId ? `?alert_id=${alertId}` : ''}`,
  ),
  globalConfig: {
    get: () => request<GlobalScoringConfigRead>('/api/v1/rule-engine/global-config'),
    // PUT 为合并语义：只更新传入字段；移除当前生效强制规则时须显式确认
    update: (payload: GlobalScoringPatchPayload, confirmDisableForcedRules = false) => request<GlobalScoringConfigRead>(
      `/api/v1/rule-engine/global-config${confirmDisableForcedRules ? '?confirm_disable_forced_rules=true' : ''}`,
      {method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload)},
    ),
    // DELETE 删除全局行、回退代码默认；会移除当前生效强制规则时须显式确认
    reset: (confirmDisableForcedRules = false) => request<GlobalScoringConfigRead>(
      `/api/v1/rule-engine/global-config${confirmDisableForcedRules ? '?confirm_disable_forced_rules=true' : ''}`,
      {method: 'DELETE'},
    ),
  },
  filterConfig: {
    get: () => request<SignalFilterConfig>('/api/v1/signals/filter-config'),
    update: (payload: SignalFilterConfigUpdate) => request<SignalFilterConfig>('/api/v1/signals/filter-config', {
      method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload),
    }),
    reset: () => request<void>('/api/v1/signals/filter-config', {method: 'DELETE'}),
  },
  // 行情指标：只读视图走风险查看权限，配置读写走规则管理权限并要求 Origin + CSRF。
  market: {
    // 启用中的指标列表（停用视同未登记）；只读请求不携带 CSRF。
    indicators: () => request<MarketIndicatorListResponse>('/api/v1/market/indicators'),
    series: (code: string, days = 90) =>
      request<MarketIndicatorSeriesResponse>(`/api/v1/market/indicators/${encodeURIComponent(code)}/series?days=${days}`),
    configGet: () => request<MarketConfigRead>('/api/v1/market/config'),
    // 合并语义：只覆盖补丁里出现的字段，空补丁是 no-op，不清空既有覆盖。
    configUpdate: (payload: MarketConfigUpdatePayload) => request<MarketConfigRead>('/api/v1/market/config', {
      method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload),
    }),
    // 删除配置行回退代码默认；204 无响应体。
    configReset: () => request<void>('/api/v1/market/config', {method: 'DELETE'}),
    // LLM 解读：GET 只读；POST 幂等且带冷却，前端可重复调用（request 自动注入 CSRF）。
    insights: () => request<MarketInsightResponse>('/api/v1/market/insights'),
    generateInsights: () => request<MarketInsightResponse>('/api/v1/market/insights/generate', {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({}),
    }),
  },
  health: () => request<SystemHealth>('/api/v1/system/health'),
  monitoringHealth: (signal?: AbortSignal) => request<MonitoringHealthRead>(
    '/api/v1/system/monitoring-health', signal ? {signal} : {},
  ),
  schedulerLogs: (cursor: string | null, limit = 200, signal?: AbortSignal) => {
    const params = new URLSearchParams({limit: String(limit)});
    if (cursor !== null) params.set('cursor', cursor);
    return request<SchedulerLogPage>(
      `/api/v1/system/scheduler-logs?${params.toString()}`,
      signal ? {signal} : {},
    );
  },
  // 单任务最近执行（含结构化结果）；只在选中单任务节点时按需请求，不做轮询。
  schedulerJobRuns: (jobId: string, limit = 5, signal?: AbortSignal) => request<SchedulerRunHistory>(
    `/api/v1/system/scheduler-runs/${encodeURIComponent(jobId)}?limit=${limit}`,
    signal ? {signal} : {},
  ),
  agentStatus: () => request<AgentStatusRead>('/api/v1/agent/status'),
  aiReviewSummary: () => request<AIReviewSummary>('/api/v1/ai-review-summary'),
  aiReviewItems: () => request<AIReviewItem[]>('/api/v1/ai-review-items?limit=5'),
  research: {
    tasks: () => request<{items: ResearchTaskRead[]}>('/api/v1/research/tasks'),
    workerStatus: () => request<ResearchWorkerStatusRead>('/api/v1/research/worker/status'),
    task: (taskId: number) => request<ResearchTaskRead>(`/api/v1/research/tasks/${taskId}`),
    events: (taskId: number, afterId = 0, limit = 200) => request<{items: ResearchTaskEventRead[]; next_after_id: number}>(`/api/v1/research/tasks/${taskId}/events?after_id=${afterId}&limit=${limit}`),
    sources: (taskId: number) => request<{items: ResearchSourceRead[]}>(`/api/v1/research/tasks/${taskId}/sources`),
    startTask: (taskId: number) => request<ResearchTaskRead>(`/api/v1/research/tasks/${taskId}/start`, {method: 'POST'}),
    cancelTask: (taskId: number) => request<ResearchTaskRead>(`/api/v1/research/tasks/${taskId}/cancel`, {method: 'POST'}),
    deleteTask: (taskId: number) => request<void>(`/api/v1/research/tasks/${taskId}`, {method: 'DELETE'}),
    createTask: (topic: string, supplierScope: number[] = []) => request<ResearchTaskRead>('/api/v1/research/tasks', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({task_type: 'manual', topic, supplier_scope: supplierScope}),
    }),
    reports: (taskId: number) => request<{items: ResearchReportRead[]}>(`/api/v1/research/tasks/${taskId}/reports`),
  },
  // runToken 由前端生成并随请求下发，用于运行期按令牌增量查询执行步骤。
  chat: (question: string, sessionId: number | null, runToken?: string | null) => request<ChatResponse>('/api/v1/chat', {
    method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({question, session_id: sessionId, run_token: runToken ?? null}),
  }),
  streamChat: (
    question: string,
    sessionId: number | null,
    runToken: string | null,
    handlers: ChatStreamHandlers,
  ) => streamChat(
    {question, session_id: sessionId, run_token: runToken},
    handlers,
  ),
  chatSteps: (runToken: string) => request<AgentRunStepsRead>(`/api/v1/chat/steps/${encodeURIComponent(runToken)}`),
  cancelChatRun: (runToken: string) => request<{status: string}>(`/api/v1/chat/runs/${encodeURIComponent(runToken)}/cancel`, {method: 'POST'}),
  agentSessions: () => request<AgentSessionListResponse>('/api/v1/agent/sessions'),
  agentSession: (sessionId: number) => request<AgentSessionRead>(`/api/v1/agent/sessions/${sessionId}`),
  sourceAgentChat: (question: string, sessionId: number | null, draftId: number | null) => request<ChatResponse>('/api/v1/source-agent/chat', {
    method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({question, session_id: sessionId, draft_id: draftId}),
  }),
  sourceOnboardingDrafts: () => request<{items: SourceOnboardingDraftBoxItem[]}>('/api/v1/source-agent/drafts'),
  deleteSourceOnboardingDraft: (draftId: number) => request<void>(`/api/v1/source-agent/drafts/${draftId}`, {method: 'DELETE'}),
  createSupplier: (payload: SupplierCreatePayload) => request<SupplierRead>('/api/v1/suppliers', {
    method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload),
  }),
  toggleSupplier: (id: number, enabled: boolean) => request<SupplierRead>(`/api/v1/suppliers/${id}/enabled`, {
    method: 'PATCH', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({enabled}),
  }),
  getSupplier: (id: number, signal?: AbortSignal) => request<SupplierRead>(`/api/v1/suppliers/${id}`, signal ? {signal} : {}),
  supplierDeletionImpact: (id: number) => request<SupplierDeletionImpactRead>(`/api/v1/suppliers/${id}/deletion-impact`),
  updateSupplier: (id: number, payload: SupplierUpdatePayload) => request<SupplierRead>(`/api/v1/suppliers/${id}`, {
    method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload),
  }),
  deleteSupplier: (id: number) => request<void>(`/api/v1/suppliers/${id}`, {method: 'DELETE'}),
  runSource: (id: number) => request<CollectionJobAccepted>(`/api/v1/sources/${id}/run`, {method: 'POST'}),
  // 天眼查专用：同步核查单个启用供应商并返回逐工具计数（supplier_id 为后端必填查询参数）。
  runTycBatch: (id: number, supplierId: number) => request<TycBatchRunResult>(
    `/api/v1/sources/${id}/run-tyc-batch?supplier_id=${supplierId}`, {method: 'POST'},
  ),
  runAllSources: () => request<CollectionJobAccepted>('/api/v1/sources/run-all', {method: 'POST'}),
  collectionJob: (id: number) => request<CollectionJobRead>(`/api/v1/sources/collection-jobs/${id}`, {cache: 'no-store'}),
  toggleDimension: (key: string, enabled: boolean) => request<DimensionRead>(`/api/v1/rule-engine/dimensions/${key}/toggle`, {
    method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({enabled}),
  }),
  updateDimension: (key: string, config: Record<string, unknown>) => request<DimensionRead>(`/api/v1/rule-engine/dimensions/${key}`, {
    method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({config}),
  }),
};

// 事件类型与事件细类共用同一张中文表（对齐后端 workbench_router 的标签口径）；
// 未登记的值一律回落到原始码，不裸露空白。风险类型筛选复用同一张表，不再另建词表。
export const EVENT_TYPE_LABELS: Record<string, string> = {
  weather: '天气', geological: '地质灾害', logistics: '物流', trade_policy: '贸易政策',
  geopolitical: '地缘政治', corporate: '企业经营', judicial: '司法', compliance: '合规', other: '其他',
  market: '市场行情', exchange_rate: '汇率波动',
  commodity_price_move: '大宗商品价格异动', industry_market_move: '行业行情异动', fx_volatility: '汇率波动',
};
const scoreLabels: Record<string, [string, number]> = {
  severity: ['事件严重程度', 35], association: ['关联强度', 30],
  source_credibility: ['来源可信度', 20], timeliness: ['时效性', 10], product_relevance: ['产品相关性', 5],
};
const dimensionIcons: Record<string, string> = {
  natural: 'flood', geopolitical: 'public', economic: 'monitoring', policy: 'policy', industry: 'factory', corporate: 'domain',
};

function formatDateTime(value: string | null): string {
  if (!value) return '时间未披露';
  return new Intl.DateTimeFormat('zh-CN', {
    year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit',
  }).format(new Date(value));
}

function evidenceText(evidence: Array<Record<string, unknown>>): string {
  const first = evidence[0];
  if (!first) return '结构化匹配证据已留存';
  return Object.entries(first).slice(0, 3).map(([key, value]) => `${key}: ${String(value)}`).join('；');
}

export function mapRiskAlert(alert: RiskAlertRead): RiskItem {
  const scoreBreakdown = Object.entries(scoreLabels).map(([key, [category, maxScore]]) => {
    const score = Number(alert.score_detail[key] ?? 0);
    return {category, score, maxScore, weightPercent: maxScore, contribution: score};
  });
  // 细类优先用细类中文名，未登记的细类回落到事件类型中文名，最后才回落原始码。
  const eventCategoryRaw = alert.event_subtype ?? alert.event_type;
  return {
    id: String(alert.id), companyName: alert.supplier_name, vendorId: String(alert.supplier_id),
    level: alert.level, levelName: riskLevelName(alert.level), riskType: EVENT_TYPE_LABELS[alert.event_type] ?? alert.event_type,
    eventType: alert.event_type,
    summary: alert.event_summary, aiConfidence: Math.round(alert.confidence * 1000) / 10,
    updatedTime: formatDateTime(alert.updated_at), matchType: alert.match_type,
    source: alert.source_title || '来源未披露',
    tags: [EVENT_TYPE_LABELS[alert.event_type] ?? alert.event_type, ...alert.match_reasons.slice(0, 2)],
    status: alert.status === 'current' ? 'valid' : 'invalid', overallScore: alert.score,
    validityState: alert.validity_state ?? undefined,
    processingState: alert.processing_state ?? undefined,
    eventStartAt: alert.valid_from ?? alert.published_at ?? alert.event_start_at,
    validUntil: alert.valid_until,
    reviewDueAt: alert.review_due_at,
    validityReason: alert.validity_reason,
    validityPolicyVersion: alert.validity_policy_version,
    eventCategory: EVENT_TYPE_LABELS[eventCategoryRaw] ?? eventCategoryRaw, impactScope: evidenceText(alert.match_evidence),
    evidenceChain: {
      sourceName: alert.source_title || '来源未披露', sourceType: '风险信号', eventSummary: alert.event_summary,
      matchStatus: alert.match_reasons.join('；') || alert.match_type,
      ruleTriggered: String(alert.score_detail.rule_version ?? '当前评分规则'), calculatedScore: alert.score,
    },
    timeline: [
      {time: formatDateTime(alert.published_at), stage: 'source', title: '取得风险信号', description: alert.source_title || '来源未披露'},
      {time: formatDateTime(alert.event_start_at), stage: 'event', title: '形成风险事件', description: alert.event_summary},
      {time: formatDateTime(alert.updated_at), stage: 'match', title: '完成供应商关联与评分', description: alert.match_reasons.join('；') || alert.match_type},
    ],
    scoreBreakdown,
    originalSignals: [{title: alert.source_title || alert.event_summary, source: alert.source_title || '来源未披露', time: formatDateTime(alert.published_at)}],
    matchReasons: {entityMatch: alert.match_reasons[0] ?? alert.match_type, locationMatch: evidenceText(alert.match_evidence), keywords: alert.match_reasons.slice(1)},
    // 组级字段全部可选：后端未部署时保持 undefined，供应商视图按缺省渲染。
    groupStatus: alert.group_status ?? undefined,
    groupEventCount: alert.group_event_count ?? undefined,
    groupSourceCount: alert.group_source_count ?? undefined,
    groupExpiresMin: alert.group_expires_min ?? null,
    groupExpiresMax: alert.group_expires_max ?? null,
    mergedEvents: (alert.merged_events ?? []).map((event) => {
      const validityState = event.validity_state ?? null;
      // 状态判定与甘特口径一致：显式 expired/invalid 或已失效的生命周期状态都按已失效画。
      const expiredStates = ['expired', 'invalid', 'revoked', 'superseded', 'legacy', 'irrelevant', 'conflicted'];
      return {
        alertId: event.alert_id,
        eventId: event.event_id,
        summary: event.event_summary,
        sourceTitle: event.source_title,
        level: event.level,
        // 增量的有效期区间优先；缺失时逐级回落到事件起止时间与发布时间。
        startAt: event.valid_from ?? event.event_start_at ?? event.published_at,
        expiresAt: event.expires_at ?? event.event_end_at ?? null,
        status: (event.status === 'expired' || event.status === 'invalid' || (validityState !== null && expiredStates.includes(validityState)))
          ? 'expired' as const
          : 'current' as const,
        superseded: event.version_superseded ?? validityState === 'superseded',
        affectedSupplierCount: event.supplier_count ?? null,
      };
    }),
  };
}

export function mapSupplier(supplier: SupplierRead, riskLevel?: RiskLevel, riskScore?: number): Supplier {
  const site = supplier.sites[0];
  return {
    id: String(supplier.id), code: supplier.supplier_code, legalName: supplier.legal_name,
    registrationNo: supplier.registry_no ?? '未登记',
    registrationAddress: supplier.registration_address ?? '未登记',
    productionLocation: supplier.sites.map((item) => [item.city, item.district, item.site_name].filter(Boolean).join(' ')).join('、') || '未登记',
    // 编辑表单需要首地点的真实字段值才能无损往返（保存时按表单值回传，未编辑即原值）
    productionRegion: site?.region ?? undefined,
    productionCity: site?.city ?? undefined,
    productionDistrict: site?.district ?? undefined,
    productionAddress: site?.address ?? undefined,
    countryRegion: supplier.country_code, tier: '重点供应商',
    category: supplier.industry ?? supplier.products[0]?.name ?? '未分类',
    suppliedProduct: supplier.products.map((item) => item.name).join('、') || '未登记',
    monitoringStatus: supplier.enabled ? (riskLevel === 'P1' || riskLevel === 'P2' ? 'high_risk' : 'normal') : 'paused',
    riskLevel, riskScore, lastUpdated: site ? `${site.country_code} · ${site.city ?? site.site_name}` : '当前数据',
  };
}

/** 列表项已带服务端判定的当前有效风险，监控状态直接采用该口径，不再由前端按 P1/P2 推断。 */
export function mapSupplierListItem(item: SupplierListItem): Supplier {
  return {
    ...mapSupplier(item, item.current_risk_level ?? undefined, item.current_risk_score ?? undefined),
    monitoringStatus: !item.enabled ? 'paused' : item.current_risk_level !== null ? 'high_risk' : 'normal',
  };
}

export function mapDataSource(source: DataSourceRead, runs: CollectionRunRead[]): DataSource {
  const lastRun = runs.filter((run) => run.source_id === source.id).sort((a, b) => b.id - a.id)[0];
  const isExternalTool = source.source_type === 'external_tool';
  const accessStatus = source.access_status ?? 'ready';
  // 状态判定：disabled (停用) > running (正在跑) > error (失败) >
  //           warning (冷却/限流/尚未运行) > normal (正常)；外部工具/冷却单独处理
  const status: DataSource['status'] = !source.enabled
    ? 'disabled'
    : accessStatus !== 'ready'
    ? 'warning'
    : isExternalTool
    ? source.api_key_configured ? 'normal' : 'warning'
    : !lastRun
    ? 'warning'
    : lastRun.status === 'running'
    ? 'running'
    : lastRun.status === 'failed'
    ? 'error'
    : lastRun.status === 'succeeded'
    ? 'normal'
    : 'warning';
  return {
    id: String(source.id), name: source.name, type: source.source_type, status,
    latency: accessStatus === 'cooldown'
      ? `访问冷却至 ${source.access_cooldown_until ? formatDateTime(source.access_cooldown_until) : '稍后'}`
      : accessStatus === 'busy' ? '同域名请求执行中'
      : accessStatus === 'throttled' ? '域名请求间隔保护中'
      : !source.enabled ? '已停用' : isExternalTool
      ? source.api_key_configured ? '核查可用' : '运行密钥未配置'
      : !lastRun ? '尚未运行' : lastRun.status === 'succeeded' ? '运行正常' : lastRun.status === 'failed' ? '运行失败' : lastRun.status === 'running' ? '运行中' : '运行中',
    lastSyncTime: isExternalTool ? '调用' : lastRun ? formatDateTime(lastRun.finished_at ?? lastRun.started_at) : '尚未运行',
    itemCount: lastRun?.created_count ?? 0,
    totalSignalCount: source.total_signal_count ?? 0,
    validSignalCount: source.valid_signal_count ?? source.total_signal_count ?? 0,
    signalValidityDays: source.signal_validity_days ?? null,
    validityMode: source.validity_policy?.mode ?? null,
    validityPolicy: source.validity_policy ?? null,
    validityPolicyVersion: source.validity_policy_version ?? null,
    code: source.code, credibility: source.credibility, schedule: source.schedule,
    endpointUrl: source.endpoint_url ?? null, authType: source.auth_type ?? 'none',
    loginConfig: source.login_config ?? {}, credentialRef: source.credential_ref ?? null,
    apiKeyConfigured: source.api_key_configured ?? false, apiKeyHint: source.api_key_hint ?? null,
    description: source.description ?? null,
    adapterConfig: source.adapter_config ?? {}, adapterStatus: source.adapter_status ?? 'unconfigured',
    adapterVersion: source.adapter_version ?? 0, adapterPublishedAt: source.adapter_published_at ?? null,
    accessStatus, accessCooldownUntil: source.access_cooldown_until ?? null,
    accessLastHttpStatus: source.access_last_http_status ?? null,
    accessLastErrorKind: source.access_last_error_kind ?? null,
    enabled: source.enabled,
  };
}

export function mapDimension(dimension: DimensionRead): MonitoringDimension {
  return {
    id: dimension.key, name: dimension.label, icon: dimensionIcons[dimension.key] ?? 'shield', enabled: dimension.enabled,
    ruleId: String(dimension.scoring.rule_version ?? dimension.key),
    severityScores: {...(dimension.scoring.severity_scores ?? {})},
    associationScores: {...(dimension.scoring.association_scores ?? {})},
    impactScores: {...(dimension.scoring.impact_scores ?? {})},
    certaintyCeilings: {...(dimension.scoring.certainty_ceilings ?? {})},
    impactMechanisms: {...(dimension.scoring.impact_mechanisms ?? {})},
    impactPolicies: [...(dimension.scoring.impact_policies ?? [])],
    thresholds: {p1: Number(dimension.scoring.p1_min ?? 85), p2: Number(dimension.scoring.p2_min ?? 65), p3: Number(dimension.scoring.p3_min ?? 40)},
    matchColumns: [...(dimension.match_columns ?? [])],
    eventTypes: [...(dimension.event_types ?? [])],
    forcedRules: [...(dimension.scoring.forced_rules ?? [])],
    contentItems: dimension.content_items,
    dataSources: dimension.data_sources.map((source) => ({
      code: source.code,
      name: source.name,
      status: source.declared_status,
      linked: source.linked,
      enabled: source.enabled,
      adapterStatus: source.adapter_status,
      lastCollectedAt: source.last_collected_at,
      validSignalCount: source.valid_signal_count,
    })),
    source: dimension,
  };
}

function diffScores(original: Record<string, number>, updated: Record<string, number>): Record<string, number> {
  const diff: Record<string, number> = {};
  for (const key of Object.keys(updated)) {
    if (updated[key] !== original[key]) diff[key] = updated[key];
  }
  return diff;
}

function arraysEqual(a: readonly string[], b: readonly string[]): boolean {
  return a.length === b.length && a.every((value, index) => value === b[index]);
}

export function updateDimensionConfig(original: MonitoringDimension, updated: MonitoringDimension): Record<string, unknown> {
  const patch: Record<string, unknown> = {};

  const severityDiff = diffScores(original.severityScores, updated.severityScores);
  if (Object.keys(severityDiff).length > 0) patch.severity_scores = severityDiff;

  const associationDiff = diffScores(original.associationScores, updated.associationScores);
  if (Object.keys(associationDiff).length > 0) patch.association_scores = associationDiff;

  const impactDiff = diffScores(original.impactScores ?? {}, updated.impactScores ?? {});
  if (Object.keys(impactDiff).length > 0) patch.impact_scores = impactDiff;

  const originalCeilings = original.certaintyCeilings ?? {};
  const updatedCeilings = updated.certaintyCeilings ?? {};
  const ceilingDiff: Record<string, string> = {};
  for (const key of Object.keys(updatedCeilings)) {
    if (updatedCeilings[key] !== originalCeilings[key]) ceilingDiff[key] = updatedCeilings[key];
  }
  if (Object.keys(ceilingDiff).length > 0) patch.certainty_ceilings = ceilingDiff;

  if (updated.thresholds.p1 !== original.thresholds.p1) patch.p1_min = updated.thresholds.p1;
  if (updated.thresholds.p2 !== original.thresholds.p2) patch.p2_min = updated.thresholds.p2;
  if (updated.thresholds.p3 !== original.thresholds.p3) patch.p3_min = updated.thresholds.p3;

  if (!arraysEqual(updated.matchColumns, original.matchColumns)) patch.match_columns = [...updated.matchColumns];
  if (!arraysEqual(updated.eventTypes, original.eventTypes)) patch.event_types = [...updated.eventTypes];

  return patch;
}
