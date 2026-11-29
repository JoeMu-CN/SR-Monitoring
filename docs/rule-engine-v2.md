# 规则引擎 v2：影响强度 × 关联确定性

> 状态：已实现（后端 + 规则引擎页面 + 详情页）
> 相关提交：`5c70e6e`、`0dc1599`、`c488ed8`、`94d675b`、`6502e03`、`e18594a`、`691af2b`、`f9de671`、`8930e84`

## 1. 为什么改

旧评分是五项加法：`严重程度 + 关联强度 + 来源可信度 + 时效性 + 产品相关性`。真实数据暴露了三个问题：

1. **常量吃掉大半分数**。天眼查信源的 `association` 恒为 30、可信度 18、时效 5，73 分里 53 分不随事件变化；天气信源的底分是 33。评分实际只剩一个变量。
2. **严重程度由 LLM 无判据给出**。prompt 对 `suggested_severity` 没有判定标准，却占 35 分；同一份失信记录可能因模型输出不同而 P2 或 P1。
3. **跨信源不可比**。主体型信源的“关联强度”表达的是“事件就是这个供应商”，区域型信源表达的是“地点命中精度”，两者共用 0–30 的刻度并加总，含义不同。

根因是把两个正交的量塞进一个加法模型：**事件有多严重** 与 **事件与供应商的关联有多确定**。前者在不同信源的可观测性不同，后者在主体型信源里已由采集方式回答。

## 2. 双轴模型

### 2.1 impact（影响强度）

| 档位 | 语义 | 天眼查示例 | 天气示例 | 行情 |
|---|---|---|---|---|
| critical | 影响持续履约能力 | 失信/被执行（在执）、严重违法 | 红色预警 | 超阈值 2 倍 |
| high | 影响单笔交易或短期交付 | 涉诉开庭（被告）、大额行政处罚 | 橙色预警 | 超阈值 1.5 倍 |
| medium | 影响治理或合规状态 | 法人/实控人变更、一般处罚 | 黄色预警 | 刚越阈值 |
| low | 仅信息变化 | 一般变更记录、行政许可 | 蓝色预警 | — |

档位本身即语义：等级由档位决定，不按分数线换算，页面不展示分值。

### 2.2 certainty（关联确定性）

| certainty | 判定条件 | 等级上限 |
|---|---|---|
| `entity_exact` | `registry_no` / `legal_name` / `alias` | P1 |
| `site_district` | `site_text`（区县精确） | P2 |
| `site_region` | `site_region`（省市） | P3 |
| `product_industry` | `product` / `industry` | P3 |
| `macro` | `country` / `currency` | P4 |

多柱命中取最高确定性。

### 2.3 定级

```
impact_level = {critical: P1, high: P2, medium: P3, low: P4}[impact]
level = 取更宽松者(impact_level, certainty_ceiling)
```

实现：`backend/app/risks/scoring.py` 的 `certainty_for_match_types` 与 `resolve_level_v2`。

## 3. 信源影响策略

入口：`backend/app/risks/engine/impact/impact_for`，按维度 key 分派。

| 模块 | 输入 | 规则 |
|---|---|---|
| `tyc.py` | `raw_signals.raw_data.dimensions` | 失信/被执行 → critical；开庭/法院公告/司法解析 → high；法人/实控人变更 → medium；其他变更 → low；风险总览高风险 → critical、警示/中风险 → medium |
| `weather.py` | 标题与正文 | 红/橙/黄/蓝预警 → critical/high/medium/low；无颜色时按暴雪、台风、地震等关键词 → high；否则 medium |
| `market.py` | 行情 band | 沿用行情评估的四档 band，映射到 impact 档位 |
| `policy.py` | 标题与正文 | 全面制裁/禁运/封锁 → critical；出口管制/关税/断供 → high；监管新规/合规 → medium；否则 medium。机制名按维度区分：地缘 → 准入限制；经济 → 贸易摩擦 / 汇率波动；政策法规 → 监管合规；产业 → 供应链中断 |
| `subtype.py` | 事件细类与正文 | 无天眼查维度时：制裁 → critical；出口管制/司法案件 → high；经营异常含停业/吊销/破产/清算 → critical，否则 high；合规违规 → medium |
| `fallback.py` | — | 统一 medium，等级仍受 certainty 上限约束 |

**LLM 的角色**：只抽取事实、写摘要、给复核提示；`suggested_severity` 写进明细供审计，不参与定档。

## 4. 强制规则：上限的唯一例外

双轴模型里 certainty 是硬上限。如果业务认为“出口管制命中供应商产品”必须 P1，改上限会影响所有产品匹配事件，只有强制规则能只对这一种组合开口子。

- 例外只由维度 `forced_rules_add` 声明，例如 `sanctions_product_hit`（贸易管制 + 产品/行业 → P1）、`policy_industry_hit`（行业监管 + 行业 → P2）。
- 全局层不接受强制规则：`GlobalScoringPatch` 没有该字段，携带 `forced_rules` 的 PUT 返回 422；旧行遗留键读时忽略，不删数据。
- 命中时 `impact=100`、`level=forced_level`，`score_detail.forced_rule` 单独记录，审计能区分“算出来的 P1”和“例外给的 P1”。

## 5. 数据契约

`risk_alerts.score_detail`：

```json
{
  "rule_version": "risk-score-v2-corporate-xxxx",
  "engine": "v2",
  "impact": 70,
  "impact_level": "high",
  "impact_source": "tyc:litigation",
  "impact_mechanism": "法律争议",
  "impact_facts": ["开庭/法院公告"],
  "certainty": "entity_exact",
  "certainty_basis": "registry_no",
  "certainty_ceiling": "P1",
  "base_level": "P2",
  "final_level": "P2",
  "forced_rule": null,
  "llm_severity": "medium",
  "needs_review": false,
  "review_reason": null,
  "dimension": "corporate"
}
```

`impact` 是内部兼容分（写入 `risk_alerts.score`），页面与 API 展示都不使用；对外只展示 `impact_level`。

`rule_version` 仍由维度配置摘要生成；配置变化会改变版本，`upsert_alert` 据此把旧提醒转 `expired` 并重建 current。

## 6. 工作台

- **规则核心（与维度无关）**：顶部是 5×4 矩阵（影响强度 × 关联确定性），只展示「影响档位 × 确定性上限 → 最终等级」的映射；不显示真实事件落点、不显示各列上限标签。
- **维度观察态**：维度只负责两件事——信源分类（维度引用了哪些信源及启停状态）与影响机制表（`DimensionConfig.impact_policy`，机制 / 档位 / 因子，六个维度合计 35 条）。不引用采集到的真实提醒，也不展示命中数，规则页面与运行数据完全解耦。
- **维度配置态**：影响强度只读展示 critical/high/medium/low 档位序列（代表因子取自该维度机制表）；关联确定性上限（P1–P4）可编辑，保存生成 `certainty_ceilings` 的键级 diff。
- **全局页**：语义说明、信号过滤、当前维度例外规则（只读）、按维度分组的规则总表（35 条影响机制规则，标注维度启用状态）与事件类型归属。
- **详情页**：评分明细新增“双轴定档”分组；旧记录仍按 v1 五项展示。

## 7. 迁移与重算

旧提醒不自动回填。需要重算时：

```bash
docker compose cp scripts/recompute_impact_v2.py app:/tmp/recompute.py
docker compose exec -T app python /tmp/recompute.py            # dry-run
docker compose exec -T app python /tmp/recompute.py --apply     # 写回
docker compose exec -T app python /tmp/recompute.py --limit 20  # 抽样
```

脚本只改 `risk_alerts.level / score / score_detail`，不动事件、信号与匹配。找不到维度或代表信号时跳过并计入汇总，退出码 1。

## 8. 验证

```bash
# 后端评分与策略
pytest backend/tests/test_scoring_v2.py backend/tests/test_scoring.py
pytest backend/tests/test_rule_engine.py backend/tests/test_rule_engine_preview.py
pytest backend/tests/test_rule_engine_global_config.py backend/tests/test_rule_engine_trace.py
pytest backend/tests/test_market_pipeline.py backend/tests/test_acceptance.py
pytest backend/tests/test_recompute_impact_v2.py

# 前端
cd frontend
npm run typecheck
npm run test:unit -- src/components/ImpactCertaintyMatrix.test.tsx \
  src/components/ImpactPolicyEditor.test.tsx \
  src/components/RuleEnginePipelineV2.test.tsx \
  src/components/RuleEngineView.test.tsx \
  src/components/RiskDetailEvidenceSections.test.tsx
```

## 9. 已知边界

- 天眼查第一版只做维度级 impact；金额、被告/原告角色等更细因子仍在 `summary` 文本里，尚未解析。
- `macro` 上限暂保持 P4；全境制裁等“影响极大但只有国家柱”的事件是否提到 P3，待业务确认。
- 旧组件 `RuleEngineScoringEditor`、`RuleEngineForcedRules`、旧 `RuleEnginePipeline` 已不在页面挂载，保留一个发布周期后清理。
- 政策/地缘的 impact 仍是关键词表，覆盖面有限；未命中时统一 medium，由 certainty 上限约束等级。


