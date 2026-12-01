# 评分链路：声明式规则 schema 与六维规则清单

> 状态：已实现。规则表在 `backend/app/risks/engine/impact/catalog.py`，引擎与工作台读同一份 `when`；截图见 `docs/design/rule-engine/step2/`。
> 目的：把“为什么是这个档位”从代码分支变成可展示的数据，让引擎与前端读同一份规则。

## 1. Schema

### 1.1 维度画像（Profile）

```json
{
  "key": "natural",
  "label": "自然环境",
  "sources": ["nmc-weather", "nmc-weather-bulletin", "usgs-earthquake-day", "mem-incident-bulletin"],
  "facts": [
    {
      "field": "alert_color",
      "label": "预警颜色",
      "kind": "enum",
      "values": ["红色", "橙色", "黄色", "蓝色"],
      "extract": "标题/正文中的「X色预警」",
      "missing": "未出现颜色时进入灾害现象与兜底分支"
    }
  ],
  "rules": [
    {
      "id": "weather.red",
      "priority": 10,
      "when": {"field": "alert_color", "op": "eq", "value": "红色"},
      "then": {"band": "critical", "mechanism": "灾害性天气"},
      "source": "weather:红色"
    }
  ],
  "fallback": {"band": "medium", "mechanism": "一般天气"},
  "exceptions": []
}
```

> `factor` 不再由规则声明。运行时命中的证据（红色预警、失信、某个关键词）由引擎在匹配时自动记录为 `impact_facts`，只用于提醒详情，不进入模型表。

### 1.2 条件表达式

| 写法 | 含义 | 例 |
| --- | --- | --- |
| `{field, op: "eq", value}` | 等于 | 预警颜色 = 红色 |
| `{field, op: "in", value: [...]}` | 属于集合 | event_type ∈ {market, exchange_rate} |
| `{field, op: "contains_any", value: [...]}` | 文本包含任一 | 正文含 台风 / 地震 |
| `{field, op: "hit", value: key}` | 结构化维度命中 | 天眼查命中 get_default_event_info |
| `{all: [...]}` / `{any: [...]}` | 且 / 或 | 变更记录 且 含治理关键词 |

### 1.3 规则集语义

- 同一画像内按 `priority` 升序匹配，**第一条命中即返回**。
- 全部不命中 → `fallback`。
- 例外（强制规则）在等级算出之后应用，命中则用规则等级覆盖，并单独记录。
- 规则只能引用本画像的 `facts`；不在 facts 里的信息不得出现在条件里。

### 1.4 确定性映射（全局唯一）

| 匹配证据 | 确定性 | 默认上限 |
| --- | --- | --- |
| registry_no / legal_name / alias | 主体精确 | P1 |
| site_text / site_distance | 区县精确 | P2 |
| site_region | 省市 | P3 |
| product / industry | 产品 / 行业 | P3 |
| country / currency | 国家 / 币种 | P4 |

等级 = 取更宽松者（影响档位，确定性上限）。上限全局一份，矩阵即其可视化。

## 2. 六维规则清单

### 2.1 自然环境（natural）

信源：中央气象台、中央气象台天气公告、USGS 全天地震速报、应急管理部事故通报。

| 优先级 | 条件 | 档位 | 机制 | 依据 |
| --- | --- | --- | --- | --- |
| 10 | 预警颜色 = 红色 | critical | 灾害性天气 | 红色预警 |
| 20 | 预警颜色 = 橙色 | high | 灾害性天气 | 橙色预警 |
| 30 | 预警颜色 = 黄色 | medium | 灾害性天气 | 黄色预警 |
| 40 | 预警颜色 = 蓝色 | low | 灾害性天气 | 蓝色预警 |
| 50 | 正文含 特大暴雨 / 大暴雨 / 暴雪 / 台风 / 地震 / 山洪 / 泥石流 / 滑坡 | high | 灾害性天气 | 灾害现象 |
| — | 兜底 | medium | 一般天气 | 无预警 |

注：颜色优先于灾害现象；同时出现“蓝色预警”和“台风”时取蓝色（low）。

### 2.2 地缘政治与安全（geopolitical）

信源：OFAC SDN、BIS Entity List、商务部实体名单详情、外交部记者会。

| 优先级 | 条件 | 档位 | 机制 | 依据 |
| --- | --- | --- | --- | --- |
| 10 | 正文含 全面制裁 / 禁运 / 封锁 | critical | 准入限制 | 制裁措施 |
| 20 | 正文含 出口管制 / 实体清单 | high | 准入限制 | 出口管制 |
| 30 | 正文含 关税 / 反倾销 / 断供 | high | 政策与合规 | 贸易措施 |
| 40 | 正文含 双边关系 / 政局 / 冲突 / 战争 / 公共安全 | medium | 政策与合规 | 地缘事件 |
| — | 兜底 | medium | 政策与合规 | 未识别措施 |

### 2.3 经济与金融（economic）

信源：国际汇率、央行 LPR、统计局 PMI、WTO 新闻。

| 优先级 | 条件 | 档位 | 机制 | 依据 |
| --- | --- | --- | --- | --- |
| 10 | 正文含 全面制裁 / 禁运 / 封锁 | critical | 贸易摩擦 | 制裁措施 |
| 20 | 正文含 出口管制 / 关税 / 反倾销 / 断供 / 禁用 | high | 贸易摩擦 | 贸易措施 |
| 30 | 正文含 汇率 / 外汇 | medium | 汇率波动 | 汇率事件 |
| 40 | 正文含 监管新规 / 合规 / 货币政策 | medium | 政策与合规 | 监管事件 |
| — | 兜底 | medium | 政策与合规 | 未识别措施 |

### 2.4 政策与法规（policy）

信源：海关总署、欧盟官方公报、欧盟供应链合规、UFLPA 实体清单、生态环境部。

| 优先级 | 条件 | 档位 | 机制 | 依据 |
| --- | --- | --- | --- | --- |
| 10 | 正文含 全面禁售 / 禁用 / 禁令 | critical | 监管合规 | 禁售 / 禁令 |
| 20 | 正文含 出口管制 / 断供 / 反倾销 | high | 监管合规 | 贸易管制 |
| 30 | 正文含 监管新规 / 合规 / CSDDD / CBAM / UFLPA | medium | 监管合规 | 合规要求 |
| 40 | 正文含 劳动 / 税收 | medium | 政策与合规 | 劳动税收 |
| — | 兜底 | medium | 政策与合规 | 未识别政策 |

### 2.5 产业与供应市场（industry）

信源：上海航交所 CCFI、大宗商品期货、半导体行业指数。

| 优先级 | 条件 | 档位 | 机制 | 依据 |
| --- | --- | --- | --- | --- |
| 10 | event_type ∈ {market, exchange_rate} 且 band = critical | critical | 市场行情 | 行情 band |
| 11 | 同上且 band = high | high | 市场行情 | 行情 band |
| 12 | 同上且 band = medium | medium | 市场行情 | 行情 band |
| 13 | 同上且 band = low | low | 市场行情 | 行情 band |
| 20 | 正文含 断供 / 禁售 / 短缺 / 停产 | high | 供应链中断 | 供应中断 |
| 30 | 正文含 物流 / 运价 / 港口 / 拥堵 / 运力 / 劳动力 | medium | 供应链中断 | 物流与人力 |
| — | 兜底 | medium | 供应链中断 | 未识别供应事件 |

注：行情类事件直接沿用行情评估的 band，不读文本关键词。

### 2.6 供应商主体（corporate）

信源：天眼查企业核查。

| 优先级 | 条件 | 档位 | 机制 | 依据 |
| --- | --- | --- | --- | --- |
| 1 | 事件细类 = sanctions | critical | 准入限制 | 主体被制裁 |
| 10 | 天眼查命中 失信 / 被执行 | critical | 履约能力 | get_default_event_info |
| 20 | 天眼查命中 开庭 / 法院公告 | high | 法律争议 | get_hearing_notice / get_court_notice |
| 30 | 天眼查命中 司法案件 | high | 法律争议 | get_judicial_case |
| 40 | 变更记录 且 含 法定代表人 / 负责人 / 董事长 / 实际控制人 / 股东 / 注册地址 / 注册资本 | medium | 治理变动 | get_change_records |
| 41 | 变更记录（其他） | low | 一般变更 | get_change_records |
| 50 | 风险总览 = 高风险 | critical | 综合风险 | get_risk_overview |
| 51 | 风险总览 ∈ {警示, 中风险} | medium | 综合风险 | get_risk_overview |
| 52 | 风险总览（其他） | low | 综合风险 | get_risk_overview |
| 60 | 天眼查有命中但无风险维度 | medium | 未知机制 | needs_review |
| 70 | 细类 = export_control | high | 准入限制 | 出口管制 |
| 71 | 细类 = judicial_case | high | 法律争议 | 司法案件 |
| 72 | 细类 = compliance_violation | medium | 监管处罚 | 合规违规 |
| 73 | 细类 = corporate_distress 且 正文含 停业 / 吊销 / 破产 / 清算 / 注销 | critical | 履约能力 | 经营中断 |
| 74 | 细类 = corporate_distress（其他） | high | 经营异常 | 经营异常 |
| — | 兜底 | medium | 未知机制 | 未识别 |

注：制裁细类优先于天眼查画像；天眼查画像优先于其余细类。表达为“先判 1，再判 10–60，再判 70–74”。

## 3. 例外规则（维度级，只读）

| 维度 | 规则 | 作用条件 | 等级 |
| --- | --- | --- | --- |
| 地缘政治与安全 | sanctions_geopolitical_entity_hit | event_type=geopolitical、subtype=sanctions、匹配主体 | P1 |
| 经济与金融 | sanctions_product_hit | event_type=trade_policy、subtype∈{sanctions, export_control}、匹配产品/行业 | P1 |
| 政策与法规 | policy_industry_hit | 任意事件类型、匹配行业 | P2 |

例外是上限的唯一开口；命中时等级由规则决定，影响强度记 100，明细单独记录 forced_rule。

## 4. 前端渲染契约

影响规则表只展示两列，机制作为分组标题：

| 列 | 内容 |
| --- | --- |
| 条件 | 来自 `when`，用人类可读的条件句 |
| 档位 | `then.band` 的中文（严重 / 高 / 中 / 低） |

- 同一机制的多条规则放在一个分组标题下；机制不再占独立列。
- 不展示因子 / 依据列；命中的具体证据只在提醒详情中出现。
- 第一条命中的规则在链路里高亮；未命中时高亮兜底。
- 例外规则只在存在时出现一行，不单独成卡。
- 页面只展示模型，不展示真实事件、命中数或样例。

## 5. 已确认

1. 规则表列为「条件 / 档位」；机制作分组标题。
2. 因子列删除；确定性上限由矩阵表达，不再单独成表。
3. 例外为空时不渲染；有例外时在表下一行。
4. 沙箱删除，不再提供合成事件预演。
