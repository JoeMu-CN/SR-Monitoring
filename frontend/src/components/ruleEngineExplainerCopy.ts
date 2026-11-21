/**
 * 规则引擎配置项语义说明文案（todo 10 单一事实来源，v2 双轴口径）。
 *
 * 说明层组件 `RuleEngineExplainers.tsx` 与信号过滤区块 `SignalFilterSection.tsx`
 * 都从这里取文案，便于维护与测试；文案必须与后端语义保持一致，对应关系：
 * - 匹配柱语义：`backend/app/risks/engine/config.py`（entity/location/product/country/industry/currency）
 * - 事件类型互斥：`backend/app/risks/workbench_router.py`（占用冲突校验）
 * - 影响强度与关联确定性上限：`backend/app/risks/scoring.py`
 *   （impact_level / certainty_ceiling 取更宽松者定级，强制规则为上限唯一例外）
 * - 维度影响机制表：各维度 `impact_policy`（`backend/app/risks/engine/dimensions/*.py`）
 * - 信号过滤优先级：`backend/app/signals/relevance.py`（assess_signal_relevance）
 */

/** 单个配置项说明：一句定义 + 一个例子 + 当前值含义。 */
export interface RuleEngineExplainerEntry {
  /** 稳定标识（测试锚点与 React key，不随文案变化） */
  id: string;
  /** 说明模块标题 */
  title: string;
  /** 一句定义 */
  definition: string;
  /** 一个例子 */
  example: string;
  /** 当前值含义（当前默认值的语义与可调边界） */
  current: string;
}

/**
 * 六个配置项说明模块（匹配柱 / 事件类型 / 影响强度 / 关联确定性 / 维度例外 / 信号过滤）。
 * v2 不再有严重程度分值、关联类型分值与分级阈值三项。
 */
export const RULE_ENGINE_EXPLAINERS: readonly RuleEngineExplainerEntry[] = [
  {
    id: 'match-columns',
    title: '匹配柱',
    definition: '事件与供应商建立关联时可用的证据通道；未启用的柱不参与匹配，至少保留一柱。',
    example: '只启用「主体」时，仅注册号 / 法人全称 / 别名命中的供应商会进入评分。',
    current: '当前默认三柱：主体、地点、产品；「国家」「行业」用于宏观维度，「结算币种」用于经济与金融维度。',
  },
  {
    id: 'event-types',
    title: '事件类型',
    definition: '事件的大类，决定由哪个启用维度接管；同一事件类型同时只能由一个启用维度接管。',
    example: '天气由自然环境接管，贸易政策由经济贸易接管。',
    current: '当前接管关系以各维度声明的事件类型为准；与其它维度冲突时保存会被拒绝。',
  },
  {
    id: 'impact-band',
    title: '影响强度',
    definition: '事件本身能造成多大的供应影响，由信源结构化事实推导，分四档。',
    example: '失信 / 被执行 → critical；开庭 / 法院公告 → high；法人变更 → medium；其他变更 → low。',
    current: '当前档位序列 critical → high → medium → low；具体机制与因子见该维度影响机制表。',
  },
  {
    id: 'certainty',
    title: '关联确定性',
    definition: '事件与供应商的关联有多确定，决定等级上限。',
    example: '注册号 / 法人全称命中 = 主体精确（上限 P1）；只命中产品关键词 = 产品 / 行业（上限 P3）。',
    current: '当前默认：主体 P1、区县 P2、省市 P3、产品行业 P3、国家币种 P4，可在配置态调整。',
  },
  {
    id: 'dimension-exceptions',
    title: '维度例外',
    definition: '关联确定性是硬上限；只有维度声明的例外规则能对特定组合突破上限。',
    example: '制裁命中供应商主体 → P1；贸易管制命中供应商产品 / 行业 → P1。',
    current: '例外只在维度层声明，全局层不接受强制规则。',
  },
  {
    id: 'signal-filter',
    title: '信号过滤规则',
    definition: '调用大模型之前的省钱粗筛：先过滤明确不相关的信号，拿不准一律放行；不改变评分结果。',
    example: '命中「制裁」等高影响关键词或重点关注国家会自动放行；国外事件且当地无任何供应商会被直接过滤；清单类信源只在实体名命中供应商时才进入分析。',
    current: '当前关键词、重点国家与清单类信源见下方「信号过滤规则」区块；修改后 ≤ 60 秒生效。',
  },
];

/**
 * 定档公式说明（v2 双轴：影响档位 × 关联确定性上限，取更宽松者）。
 * 保留 `TOTAL_SCORE_FORMULA` 导出名，避免调用方与测试大范围改动；内容已是 v2 口径，
 * 不再有严重程度/关联强度/来源可信度/时效性/产品相关性的加法总分。
 */
export const TOTAL_SCORE_FORMULA = {
  id: 'level-formula',
  title: '定档公式',
  formula: '等级 = 取更宽松者（影响档位，关联确定性上限）。',
  parts: [
    '影响档位：critical → P1、high → P2、medium → P3、low → P4',
    '关联确定性上限：主体 P1、区县 P2、省市 P3、产品行业 P3、国家币种 P4',
    '强制规则命中时直接按规则等级定级，不再套用上式',
  ],
  note: '上限只会把等级压低，不会抬高；例如 high × 省市 = P3。',
} as const;

/** 单条确定性上限说明（对应 scoring 的 certainty_ceiling）。 */
export interface LevelCapRuleCopy {
  id: string;
  title: string;
  cap: string;
  explanation: string;
}

/** 五档关联确定性上限：主体精确 P1、区县 P2、省市 P3、产品/行业 P3、国家/币种 P4。 */
export const LEVEL_CAP_RULES: readonly LevelCapRuleCopy[] = [
  {
    id: 'entity-exact',
    title: '主体精确',
    cap: '上限 P1',
    explanation: '注册号或法人全称直接命中供应商主体，关联证据最硬，不压低等级。',
  },
  {
    id: 'site-district',
    title: '区县精确',
    cap: '上限 P2',
    explanation: '只定位到供应商所在区县，同一区县内仍可能有多个候选主体，最高到 P2。',
  },
  {
    id: 'site-region',
    title: '省市',
    cap: '上限 P3',
    explanation: '地点证据只到省市一级，覆盖范围明显大于单个供应商，最高到 P3。',
  },
  {
    id: 'product-industry',
    title: '产品 / 行业',
    cap: '上限 P3',
    explanation: '只命中供应产品关键词或所属行业，事件与具体供应商的对应关系需人工确认。',
  },
  {
    id: 'macro',
    title: '国家 / 币种',
    cap: '上限 P4',
    explanation: '只有国家 / 区域或结算币种这一层证据，影响面覆盖整个市场而非单个供应商。',
  },
];

/** 强制规则与上限的先后关系说明（v2：强制规则是上限的唯一例外）。 */
export const LEVEL_CAP_NOTE = '强制规则是上限的唯一例外：命中时直接按规则等级定级。';

/**
 * 信号过滤区块说明文案（必须覆盖四个要点：
 * 调用大模型之前 / 放行 / 过滤 / 清单类信源）。
 */
export const SIGNAL_FILTER_EXPLAINER_COPY =
  '这是调用大模型之前的省钱粗筛：命中高影响关键词或重点关注国家会自动放行；' +
  '国外事件且当地无任何供应商会被直接过滤；' +
  '清单类信源只在实体名命中供应商时才进入分析。' +
  '修改后立即生效（≤60 秒）。';
