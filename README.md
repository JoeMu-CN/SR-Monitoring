# 供应商风险监控平台

本项目用于在本机收集外部供应风险信息，匹配重点供应商、生产地点和供应产品，并通过 localhost 网页显示分级风险提醒。

后 MVP 已批准开展“研究轨开发阶段0”技术 Spike，用于验证通用公开信息搜索、单页读取和逐条引用；ECS 上的旁路部署、真实任务、容量与 48 小时观察统一归入后续独立的“ECS部署验证阶段0”。研究轨尚不是当前已交付能力，不得用于正式采集或重大决策。

当前已完成两周 MVP 的 D1 基础骨架、D2 供应商主数据、D3 手工风险信号采集、
D4 AI 结构化解析、D5 风险纵向链路、D6 确定性供应商匹配、D7 可配置评分、
D8 前端页面、D9 真实信息源与独立调度器，以及 D10 验收收口，当前正在完成第二个真实来源的现场采集验证。

## 当前能力

- React/Vite 当前风险提醒查询页和 P1 至 P4 本页分布。
- FastAPI 健康检查接口。
- PostgreSQL 16 + PostGIS。
- Alembic 初始迁移。
- Docker Compose 本地编排。
- Pytest、Vitest、Ruff、mypy、ESLint 和类型检查基线。
- 三工作表供应商 Excel 模板、原子导入和逐行错误报告。
- 供应商查询、新增、修改和启停接口。
- 标准 JSON 风险信号导入、SHA-256 指纹去重和采集运行追踪。
- 信息源和采集运行记录查询接口。
- 可替换的 Fake/OpenAI 兼容 AI Provider、结构化输出校验和失败重试。
- 原始信号 AI 分析接口及成功、失败、耗时记录。
- 确定性风险事件归并和信号关联。
- 注册编号、法人全称精确匹配及可读匹配理由。
- 供应商别名标准化精确匹配。
- 事件地点与生产地点的区县行政区名称精确匹配；事件无法解析区县时不生成地点匹配，显式 district 支持县级市，经纬度与影响半径不参与匹配。
- 受影响产品与供应产品名称、人工关键词匹配。
- 结构化匹配证据，包括供应商、别名、生产地点、区县、匹配方法和产品。
- 可配置评分引擎（v2 双轴：影响强度 × 关联确定性），影响档位、确定性上限与维度例外可通过 `RISK_SCORING_CONFIG` 环境变量和工作台调整。
- 强制规则，供应商主体直接命中制裁/合规事件时自动提升为 P1。
- 模块化监控维度，支持工作台运行时启停和参数热更新；新增代码维度仍随应用镜像发布。
- 风险大类与风险细类分离；只有明确的制裁、出口管制等细类可以触发对应强制规则。
- 受影响产品与受影响行业独立提取、匹配，避免行业规则借用产品字段。
- 工作台配置经过后端范围和阈值顺序校验，生效配置生成可追溯规则版本。
- 提醒自动失效，事件结束超过保留期后提醒自动标记为已失效。
- 同一供应商和事件只保留一条当前提醒，重复处理自动更新。
- `POST /api/v1/signals/{signal_id}/process` 完整处理接口。
- `GET /api/v1/risk-alerts` 当前提醒查询接口。
- `POST /api/v1/risk-alerts/expire` 手动触发提醒失效检查。
- 中央气象台天气预警信息源（`nmc-weather`），HTTP 拉取、官方公开数据、指纹去重。
- OFAC SDN 制裁名单信息源（`ofac-sdn`），官方公开 CSV 拉取、实体编号去重和原始来源留存。
- `POST /api/v1/sources/{id}/run` 手动触发拉取式信息源采集。
- 独立 Scheduler 进程（APScheduler）：定时采集、AI 解析、事件归并、评分、提醒失效和数据保留清理。
- 数据保留清理：原始信号/AI 分析 90 天、事件与提醒失效后 90 天、采集运行 30 天（均可配置）。
- 供应商资料无损编辑：编辑读取完整详情并提交 `expected_updated_at` 版本令牌，未编辑的地点/产品/别名/关键词不丢失，版本冲突返回 409 `supplier_changed`。
- 供应商删除保护：`GET /api/v1/suppliers/{id}/deletion-impact` 展示影响；存在任何保留的风险关联时删除被原子拒绝并写审计，日常退出使用暂停。
- 总览服务端全量汇总：`GET /api/v1/dashboard/summary?days=7|30|90`，当前统计与期间新增（含已失效）口径分离，不依赖分页。
- 监控健康聚合：`GET /api/v1/system/monitoring-health` 报告 Scheduler 心跳与每来源新鲜度/积压；`/api/v1/system/health` 保持数据库存活语义。
- 通知可靠性：扫描结果显式提交、按 alert×channel 去重、摘要保留全部成员关联、详情链接指向 `/risks/{id}`；外部渠道重复窗口已如实披露。
- 数据保留清理保护有效及保留期内提醒所引用的完整证据闭包，共享 match/event 不被级联误删。
- 行情监控：19 个内置指标（14 个期货品种、4 个汇率、国证半导体芯片指数 980017）每日采集并**只做记录**（读数 + 走势）。阈值判定与风险提醒由总开关 `analysis_enabled` 控制，**默认关闭**；打开后才按可配置阈值做确定性窗口判定（免 LLM），越阈生成/复用事件并经行业柱、币种柱关联供应商。行情信源默认停用，需运营在信息源控制台启用。
- 供应商结算币种：`settlement_currency`（ISO 4217 三字母、可空），用于汇率敞口匹配；创建、编辑、无损编辑与 Excel 导入全链路支持。
- 行情监控 API 与页面：`GET /api/v1/market/indicators`、`GET /api/v1/market/indicators/{code}/series?days=90`、`GET|PUT|DELETE /api/v1/market/config`；「情报聚合 → 行情监控」展示读数、读数时间与近 30 观察点走势，点击折线可放大查看 90 天并横向拖动；面板内按汇率 / 大宗商品 / 半导体（以及兜底的「其他指标」）分类页签切换。
- 情报门控（三段式：确定性规则 → LLM 判定 → 报告）：先跑 `app/risks/intelligence_filter.py` 的制造业硬门槛，命中高置信度非制造业类别（食品农产品、动物检疫、粮食、环保督察动态、环评程序、纯勘误与解读、反恐制裁名单、AI 系统标准等）直接落 `skipped` 且不调用模型；未命中再交给 LLM 做相关性判定，关注域取维度主题 + 启用供应商的行业/原材料/产品关键词/国家（通用品类词如「添加剂」「化工原料」「工业耗材」不进入关注域，避免字面误命中）。LLM 判定不相关的事件同样落 `skipped` 并在列表隐藏（`GET /api/v1/intelligence?tab=policy&status=skipped` 可抽查依据），门控失败落 `failed` 走既有冷却重试。默认只对政策情报开启，配置见 `INTELLIGENCE_GATE_*`；口径升级后用 `scripts/rejudge_intelligence_gate.py` 重判历史行。

## 本地启动

前置条件：Docker 守护进程已经启动。

首次启动：

    docker compose up --build

打开：

    http://127.0.0.1:8080

健康检查：

    Invoke-RestMethod http://127.0.0.1:8080/api/v1/system/health

接口文档：

    http://127.0.0.1:8080/api/docs

供应商导入模板：

    http://127.0.0.1:8080/api/v1/suppliers/import-template

手工风险信号通过接口文档中的 `POST /api/v1/signals/import` 上传。JSON 格式：

```json
{
  "version": "1.0",
  "signals": [
    {
      "external_id": "NOTICE-001",
      "title": "港口临时管制",
      "content": "受大风影响，部分港区临时停止装卸作业。",
      "url": "https://example.com/notices/001",
      "published_at": "2026-08-05T09:00:00+08:00"
    }
  ]
}
```

文件必须是 UTF-8 编码的 `.json`，最大 5MB、最多 5000 条信号；`title` 和
`content` 必填，`published_at` 填写时必须包含时区。重复上传不会重复创建信号。

默认使用不访问网络的 `FakeAIProvider`。导入信号后，可在接口文档调用
`POST /api/v1/signals/{signal_id}/analyze`。查看当前 AI 配置状态：

    http://127.0.0.1:8080/api/v1/ai/status

切换到支持 OpenAI Chat Completions 协议的模型厂商时，在本地 `.env` 中设置：

```dotenv
AI_PROVIDER=openai-compatible
AI_BASE_URL=https://模型厂商的兼容接口地址/v1
AI_MODEL=模型名称
AI_API_KEY=本地密钥
AI_TIMEOUT_SECONDS=90
AI_MAX_RETRIES=2
```

`AI_API_KEY` 只通过环境变量传入容器，禁止写入代码、文档或提交到 Git。

D5 完整处理接口会优先复用该信号最近一次成功的 AI 分析；没有成功记录时才调用
当前配置的 AI Provider。处理结果会生成或复用风险事件，并仅在注册编号或法人全称
精确匹配启用中的供应商时生成风险提醒。当前提醒页面：

    http://127.0.0.1:8080

停止：

    docker compose down

默认配置足以在 localhost 开发。需要修改配置时，将 .env.example 复制为 .env；.env 已被 Git 忽略，禁止提交真实密钥。

## 备份与恢复

备份前保持 PostgreSQL 容器运行。以下命令在容器内生成 PostgreSQL 自定义格式备份，
再复制到项目的 `backups` 目录，不会把 `.env` 或密钥写入备份文件：

```powershell
$backupDir = Join-Path $PWD 'backups'
New-Item -ItemType Directory -Force -Path $backupDir | Out-Null
$backupPath = Join-Path $backupDir ("supplier-risk-{0}.backup" -f (Get-Date -Format 'yyyyMMdd-HHmmss'))
docker compose exec -T postgres sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc -f /tmp/supplier_risk.backup'
docker compose cp postgres:/tmp/supplier_risk.backup $backupPath
Write-Output $backupPath
```

恢复演练默认写入新数据库 `supplier_risk_restore`，不会覆盖当前业务库：

```powershell
$backupPath = 'D:\path\to\supplier-risk-yyyyMMdd-HHmmss.backup'
docker compose cp $backupPath postgres:/tmp/supplier_risk_restore.backup
docker compose exec -T postgres sh -c 'createdb -U "$POSTGRES_USER" supplier_risk_restore'
docker compose exec -T postgres sh -c 'pg_restore -U "$POSTGRES_USER" -d supplier_risk_restore --no-owner /tmp/supplier_risk_restore.backup'
docker compose exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d supplier_risk_restore -c "SELECT count(*) AS suppliers FROM suppliers"'
```

如果 `supplier_risk_restore` 已存在，`createdb` 会失败并停止；先确认数据库用途，禁止直接覆盖
当前 `supplier_risk` 数据库。

## 演示流程

1. 执行 `docker compose up -d --build`，等待 `docker compose ps` 中 app、postgres、scheduler 正常运行。
2. 打开 http://127.0.0.1:8080 ，确认总览页显示本机服务正常。
3. 从 http://127.0.0.1:8080/api/v1/suppliers/import-template 下载模板，填写供应商、生产地点和供应产品三张工作表。
4. 在 http://127.0.0.1:8080/api/docs 调用 `POST /api/v1/suppliers/import` 导入模板。
5. 调用 `POST /api/v1/signals/import` 导入标准 JSON 风险信号，再调用 `POST /api/v1/signals/{signal_id}/process` 完成分析、归并、匹配、评分和提醒。
6. 回到网页检查总览、当前风险、风险详情、供应商、信息源和规则引擎页面；风险详情应能看到原始来源、匹配理由和评分明细。
7. 可调用 `POST /api/v1/sources/{id}/run` 手动触发中央气象台或 OFAC SDN 采集，并在信息源页面确认运行结果。

生产发布使用独立的 Nginx/TLS 覆盖配置，不直接暴露 app：先复制并填写
`deploy/.env.production.example` 为 `deploy/.env.production`，准备 `deploy/certs/fullchain.pem`
和 `deploy/certs/privkey.pem`，再执行：

```powershell
docker compose --env-file deploy/.env.production -f compose.yaml -f compose.prod.yaml up -d --build
```

正式切换前必须完成数据库备份、恢复演练和 HTTPS 登录冒烟；回滚时切回上一镜像并保留已完成的数据库迁移记录，不对正式库执行破坏性回退。

当前版本的回滚兼容 smoke 为 blocked（没有可用的上一已验证候选镜像），发布候选就绪仍为 false、生产发布授权仍为 pending；在补齐可回滚证据前不得宣称可回滚。当前状态与证据见 [docs/current-version-release-readiness.md](docs/current-version-release-readiness.md)。

D10 的逐项证据和未通过项见 [D10验收记录.md](D10验收记录.md)。

## Scheduler 定时任务

Scheduler 是独立容器，与 Web 服务共用同一镜像，启动时自动执行数据库迁移：

    docker compose up -d scheduler

默认任务（可通过 .env 的 `SCHEDULER_*_CRON` 调整）：

- 每 30 分钟：兜底采集未单独配置周期的信息源，并处理待解析信号（AI 解析 → 事件归并 → 匹配 → 评分 → 提醒）。
- 即时信源使用信息源自己的高频 cron；中央气象台旧默认周期会由迁移 `0025` 从每 30 分钟调整为每 5 分钟。管理员修改信息源周期或启停后，Scheduler 最迟一分钟自动刷新注册表。
- 每周日 06:00 与每周一 06:00：天眼查外部核查按供应商 SHA-256 固定分片（2 片）自动核查，均为北京时间。仅当信息源已启用且额度/密钥可用时执行，否则记跳过日志；分片 cadence 由 `TYC_SHARD_CRONS` 固定定义，不参与通用 cron 拉取式采集。详见《天眼查外部核查运营手册（多维度）》。
- 每天 08:00：配置 `RESEARCH_DAILY_TOPIC` 和 `RESEARCH_SCHEDULE_OWNER_USERNAME` 后，幂等创建一条日报研究任务。
- 每周一 08:30：配置 `RESEARCH_WEEKLY_TOPIC` 和同一归属管理员后，按自然周幂等创建一条周报研究任务。
- 每小时：将超过 `expires_at` 的提醒标记为已失效。
- 每天 03:00：数据保留清理（信号/AI 分析 90 天、事件与提醒失效后 90 天、采集运行 30 天）。

研究调度只写入 `queued` 任务，不在 Scheduler 内执行搜索、网页读取或模型调用。主题或归属管理员留空时对应调度保持停用；归属账号必须是启用的 `risk_admin` 或 `platform_admin`。管理员可通过 `POST /api/v1/research/tasks` 手动即时创建 `manual` 任务，浏览器不能伪造 `daily`/`weekly` 类型。是否产生外部访问或费用，仍取决于后续是否单独启动并配置 research Worker/Provider。

### 本地手动研究 Worker

`app` 和 `scheduler` 不会在 Web 请求或调度进程内执行研究；创建任务并点击“开始研究”后，必须另行启动 `research-worker` 才会被认领。推荐在仓库根目录执行：

```powershell
.\scripts\start-research-worker.ps1 -Build
```

如果已按研究轨旁路要求启动同一 Compose 项目的 Crawl4AI，并希望动态页面读取失败时受控回退，可显式增加 `-EnableCrawl4AI`：

```powershell
.\scripts\start-research-worker.ps1 -Build -EnableCrawl4AI
```

该开关要求本地已准备被 Git 忽略的 `deploy/.env.stage0`；默认不启用浏览器回退。

脚本默认使用 `topic_source_discovery` 和 `langgraph`，以 `research-local-test` profile 前台启动并显示 Worker 日志；`Ctrl+C` 可停止。只做不联网的生命周期验证时执行：

```powershell
.\scripts\start-research-worker.ps1 -Mode local_lifecycle_test
```

需要后台运行时增加 `-Detached`，需要回退旧执行器时增加 `-Orchestrator legacy`。脚本不会打印或改写 `.env` 中的密钥。若 `SEARCH_PROVIDER=none`，主题发现不会发起外部搜索；真实 Provider、网页读取和模型调用仍需单独授权。

任务仍显示等待 Worker 时，可在已登录会话中查看 `GET /api/v1/research/worker/status`：`online` 表示最近有心跳，`stale` 表示曾启动但超过阈值未续期，`offline` 表示当前没有可观测 Worker。该接口只提供诊断，不会自动启动 Worker 或执行任务。

也可以不依赖调度器，随时通过 API 手动触发单次采集：

    POST /api/v1/sources/{id}/run

## 验证

后端数据库测试必须在 Compose 网络内执行。`postgres` 只是容器服务名，未映射到宿主机 `5432`，因此不要在宿主机直接执行 `pytest` 或进入 `backend` 目录后执行测试；这类失败属于连接环境问题，不是代码断言失败。

从仓库根目录运行以下命令。测试脚本会启动隔离测试栈、等待 PostgreSQL 健康后，在同一 Compose 网络内执行测试；脚本不会自动重建 `app` 镜像，修改后端应用代码后应先显式构建：

    docker compose build app
    .\scripts\test-backend.ps1

也可以直接使用 Compose 命令：

    docker compose run --rm --build app pytest
    docker compose run --rm app ruff check app tests
    docker compose run --rm app mypy app

需要运行定向测试时，把测试参数放在 `test-backend.ps1` 后面，例如：

    .\scripts\test-backend.ps1 -PytestArgs @("tests/test_health.py", "-q")

前端测试和检查在镜像构建时执行类型检查；也可以在 frontend 目录安装依赖后执行：

    npm test
    npm run lint
    npm run typecheck

当前版本的隔离候选全量门禁（专用 Compose 项目、临时镜像、独立测试库、浏览器回归并自动清理，不会触碰业务库）：

    pwsh -File scripts/test-current-version-hardening.ps1 -Suite all

该命令的本轮结果、各能力证据与回滚状态见 [docs/current-version-release-readiness.md](docs/current-version-release-readiness.md)。

## 当前限制

- 只绑定 127.0.0.1，不允许局域网或公网访问。
- 已接入中央气象台与 OFAC 拉取式信息源；天眼查 MCP 是统一信息源目录中的外部核查工具，端点、运行密钥、每日/每月额度（权威默认 `1000`/`10000`）和启停均在**信息源控制台**统一配置（密钥加密存库，仅显示末四位）；生产环境不读取天眼查 `.env` 配置。启用后可按供应商手动核查，并按 SHA-256 固定分片在每周日与周一北京时间 06:00 自动核查；默认停用，正式启用的合规门禁见下文《天眼查外部核查运营手册（多维度）》。手工 JSON 导入作为合规补充。
- 当前只做确定性匹配；AI 模糊匹配不会直接生成提醒。
- 单独同国家不视为地点匹配；地点匹配不使用经纬度与影响半径，仅在事件与生产地点的区县行政区名称一致时关联（显式 district 支持县级市；事件无法解析区县时不回退到省/市/地址文本）。
- 当前页面只查询风险提醒，不提供历史分析和风险处置动作。
- 电脑关机、休眠或 Docker 停止后不会执行监控（Scheduler 与 app 同机）。

## 已验证的候选信息源

2026-08-04 完成连通性和响应格式验证；OFAC SDN 已在 D10 中实现适配器，USGS 仍未接入：

- USGS Significant Earthquakes GeoJSON：HTTP 200，响应类型为 JSON。
  https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/significant_month.geojson

正式接入前仍需确认字段、更新频率、使用条款和异常策略。

完整范围、架构和开发计划见 技术方案.md。

## 信息源控制台（0013）

信息源页面现已支持管理员配置信息源编码、官方入口、可信度、5 段 cron 调度周期、认证方式、登录配置、密钥引用和启停状态，并提供新增、编辑、删除及修改日志查询。所有业务接口均要求服务端会话；写接口必须通过 Origin + CSRF 校验，权限由当前会话用户的四角色矩阵决定。`X-User-Role` / `X-User-Id` 不参与授权，不能把浏览器端角色或管理员模式当作身份认证。

API Key 不以明文写入数据库，仅保存 SHA-256 指纹和末四位；实际连接器应通过 `credential_ref` 对接部署环境的密钥管理服务。新增的商务部清单、BIS Entity List、联合国综合制裁清单、EUR-Lex、应急管理部通报均默认停用，需完成适配器、授权与格式验收后再启用；它们的官方入口和覆盖维度见《风险监控维度扩展规划.md》及迁移 `0013`。

## 智能信息源接入与实时查询（0014）

管理员可以在信息源页面或平台内置 Agent 中创建声明式 JSON/CSV 适配器，并在保存前执行实时联网预览。适配器只支持受控 HTTPS GET、简单点号字段路径、标准信号字段映射和确定性指纹；预览最多返回 10 条标准化结果且不写入业务表。

信息源接入状态依次为 `draft`、`published`；中央气象台、OFAC 和手工 JSON 标记为 `builtin`。新来源创建和发布后均保持停用，管理员确认启用后才可执行正式采集。Scheduler 每分钟刷新一次已启用且已发布/内置来源的 cron 注册表，无需登录服务器重启调度进程。

平台 Agent 只在管理员会话中加载 `preview_source_adapter`、`create_source_adapter_draft`、`publish_source_adapter` 和 `run_source_now` 工具。发布和正式采集分别要求当前消息明确包含“确认发布”和“立即采集”。认证来源仅接受 `env:VARIABLE_NAME` 凭据引用，明文密钥不得进入适配器配置、Agent 上下文或审计日志。

受控联网会拒绝 HTTP、内嵌凭据、重定向、本机/私网/链路本地地址、超大响应和静态认证请求头。验证码、浏览器自动化、OAuth 交互、自定义签名、PDF/OCR 等复杂来源仍需要开发扩展。完整设计和验收边界见《信息源智能接入与实时查询实施计划.md》。

## 天眼查外部核查运营手册（多维度）

本手册描述已验证的天眼查 MCP 多维度核查运行能力。业务方已于 2026-09-30 明确基于现有天眼查 SVIP 与已配置的服务订阅接受风险，并授权按当前规划执行；决策记录见 [docs/tianyancha-authorization-decision.md](docs/tianyancha-authorization-decision.md)。该记录是业务方的风险接受与执行授权，**不是天眼查出具的额外授权函**，也不代表已取得天眼查关于缓存、派生展示、署名或保留期的书面确认。执行仍受约束：仅限中国境内使用与存储、额度门禁、字段最小化、来源署名，以及默认停用、可随时停用的控制。

### 前置条件

- Docker 守护进程已启动，`app`、`postgres`、`scheduler` 正常运行。
- 已用启用中的 `risk_admin` 或 `platform_admin` 会话登录信息源控制台。
- 天眼查信息源由迁移 `0015` 建立，`enabled=false`，默认停用；首次启用前不会产生任何调用与记账。

### 信息源控制台配置

天眼查的端点、运行密钥、额度、维度与启停均在信息源页面统一配置：

- 运行密钥经控制台加密存库，仅显示末四位；生产环境不读取天眼查 `.env` 配置，明文密钥不得进入数据库、Agent 上下文或审计日志。
- 额度在 `login_config.daily_limit` 与 `login_config.monthly_limit` 配置，账户权威默认值为每日 `1000`、每月 `10000`（迁移 `0052` 将历史 80/900 升级为 1000/10000，不覆盖运营自定义值）。
- 维度在 `login_config.tyc_dimensions` 覆盖，默认 12 维、最多 13 项；出现重复、未知或数量非法时整体回落代码默认 12 维，绝不部分接受。第 13 维用于追加 `get_company_registration_info`（参保人数/人员规模）。
- 启用状态由信息源 `enabled` 字段控制；停用时周度分片任务与手动路径都会被拒绝。

### 额度与计费口径

- 日/月窗口按北京时间（UTC+8）计算。
- 计费口径为「每工具 1 次」：只有「有记录的成功结果」（`success`）记 1 次；`empty`、`error`、`param_missing`、`not_configured` 均记 0 次。
- 单供应商完整核查最多 C=14 次：1 次主体锚定加最多 13 个维度调用（默认 12 维时为 C=13）。
- 人员变更指标：`get_change_records` 解析法定代表人/负责人/高管/股东等变更；可选第 13 维 `get_company_registration_info` 采集参保人数与人员规模，写入 `supplier_personnel_snapshots` 做跨期比对，变化事实与人员变更一起交给 AI 分析研判，不写死评分规则。
- 真实桶门禁：全部启用供应商按 SHA-256 分为固定 2 片，要求「最大桶供应商数 × (1 + 维度数) ≤ 日额度」，否则整体拒绝、不部分执行。

### 周度两天分片计划

- 固定 2 片，`TYC_SHARD_CRONS = ("0 6 * * sun", "0 6 * * mon")`：每周日 06:00 跑分片 0，每周一 06:00 跑分片 1，均为北京时间。
- 分片公式为 `int(sha256(supplier_code).hexdigest(), 16) % 2`，同一供应商每周稳定落在同一分片。
- 批次互斥：另一分片或手动核查运行中时，本次运行跳过，不并发执行。

### 手动按单供应商核查

管理员可在信息源页面选择供应商后点击核查，等价于调用：

    POST /api/v1/sources/{source_id}/run-tyc-batch?supplier_id={supplier_id}

该接口要求服务端会话与 Origin + CSRF 校验，并需要采集触发权限。错误契约：

- 缺或非法 `supplier_id`、非天眼查来源：422。
- 来源不存在、供应商不存在或未启用：404。
- 信息源停用、运行密钥或起始额度不可用、批次运行中：409（结构化 detail 含 code、message 与剩余额度上下文）。
- 执行中途额度耗尽：返回 200 汇总并标记 `quota_exhausted`，逐工具在锁内拦截。

### 查看摘要与完整报告

- 信息源页面的采集记录列表调用 `GET /api/v1/sources/{source_id}/signals?scope=valid|all`，渲染受控 `summary`（重点命中项与报告生成时间），不暴露 `raw_data`。
- 点击「查看完整报告」按需调用 `GET /api/v1/sources/{source_id}/signals/{signal_id}`，弹窗按维度分组展示报告，并带「数据来源：天眼查」署名。
- 报告超出 256KB 或无法解析时，详情接口返回截断标记与空报告，前端显示占位而不崩溃。

### 保留与替代语义

- 报告以周度信号落库，信源策略为 `until_superseded`（`fixed_days=30` 兜底）：同一周内幂等，跨周按权威时间原子替代；长期未跑时旧报告 30 天后自然过期。
- 落库仅存归一化报告与必要片段，字段级白名单（allowlist）排除自然人电话、证件号、住址与无关姓名；本版本不实现按信源独立保留期，沿用全局保留加数据最小化。

### 规则引擎 v2：双轴评分

- 等级由两轴决定：`impact`（影响强度：critical / high / medium / low）与 `certainty`（关联确定性：主体精确 / 区县精确 / 省市 / 产品行业 / 国家币种）。
- `impact` 由信源结构化事实推导：天眼查按命中的风险维度与风险总览等级、天气按预警颜色与灾害现象、行情按既有 severity band、政策按措施关键词；LLM 的 `suggested_severity` 只作审计字段，不参与定档。
- `certainty` 给出等级上限：主体精确 P1、区县 P2、省市与产品行业 P3、国家/币种 P4；最终等级取 `impact_level` 与上限中更宽松者。
- 强制规则是上限的唯一例外通道，只由维度 `forced_rules_add` 声明；命中时等级由规则决定、`impact` 记 100，明细中 `forced_rule` 与 `impact` 可区分。全局层不再接受强制规则，携带 `forced_rules` 的 PUT 返回 422。
- `score_detail` 写入 `engine / impact / impact_level / impact_source / impact_mechanism / impact_facts / certainty / certainty_basis / certainty_ceiling / base_level / final_level / forced_rule` 等审计键；旧记录的 `severity / association / ...` 仅作历史兼容。
- 旧提醒可用 `scripts/recompute_impact_v2.py` 重算：默认 dry-run，确认后加 `--apply`；只改提醒等级、分数与明细，不动事件、信号与匹配。
- AI 分析提示版本为 `signal-analysis-v11`（关联主体排除发布机构）；`suggested_level` 不再被采纳，只保留在分析记录中供复核。

### 监控健康语义

`GET /api/v1/system/monitoring-health` 对天眼查按周日 06:00 起算的权威周度窗口判定，成功锚点取 `tyc_usage_records` 中最新一次 `success` 调用时间；从未成功时以信息源创建或更新时间推导首次预期触发点。单供应商在分片周期内尚未刷新属正常，只有越过整个周度窗口才算超期，避免分片两天之间误报。

### 安全停用与回滚

- 停用：在信息源控制台把天眼查置为停用。此后周度分片任务记跳过日志，手动路径返回 409，不再产生新调用与新落库；既有报告与信号不被删除。
- 回滚：切回上一镜像并保留已完成的数据库迁移记录，迁移 `0052`、`0053` 可逆，且不覆盖运营自定义额度与策略；本版本不提供按信源独立保留期的回退，历史数据沿用全局保留。

### 验证命令

Todo 19 的逐关键词机器验收（在仓库根目录执行，任一断言非零退出即失败）：

```powershell
rg -F "每工具 1 次" README.md
rg -F "1000" README.md
rg -F "10000" README.md
rg -F "周度" README.md
rg -F "signal-analysis-v11" README.md
rg -F "suggested_level" README.md
rg -F "白名单" README.md
$legacySchedule = "每天" + "北京时间 06:00"
if (rg -F $legacySchedule README.md) { throw "仍存在陈旧的天眼查日调度文案" } else { "陈旧日调度文案：无命中" }
```

最后一条由 PowerShell 拼接字符串后匹配，须无命中，确认陈旧描述已清除。定向后端回归：

```powershell
docker compose build app
.\scripts\test-backend.ps1 -PytestArgs @("tests/test_tyc_batch_multidim.py", "-q")
.\scripts\test-backend.ps1 -PytestArgs @("tests/test_monitoring_health.py", "-q")
```

前端发布门禁（typecheck + 全量单元测试；镜像构建只跑 `tsc --noEmit && vite build`，不再跑测试）：

```powershell
.\scripts\test-frontend.ps1
```

定向回归：

```powershell
.\scripts\test-frontend.ps1 -VitestArgs @("src/components/RuleEngineView.test.tsx")
```

## 行情监控运行手册（2026-10-19）

行情监控覆盖 19 个内置指标：14 个期货品种（沪铜/铝/锌/镍/锡/铅/金/银/原油/燃料油/螺纹钢/不锈钢/PTA/天然橡胶）、4 个汇率（USD/CNY、USD/JPY、CNY/JPY、CNY/KRW）与国证半导体芯片指数（980017）。其中汇率只请求一次 `https://open.er-api.com/v6/latest/USD` 取 USD 基准汇率（CNY/JPY/KRW），人民币口径的 CNY/JPY、CNY/KRW 由 USD 基准交叉换算得到（`rate(JPY)/rate(CNY)`、`rate(KRW)/rate(CNY)`）。判定全部为确定性窗口计算，**不调用大模型**；阈值、窗口与启停可通过 API 运行时覆盖。

### 启用顺序（运营步骤）

1. 应用迁移 `0061`（供应商结算币种）与 `0062`（行情信源播种）。迁移只播种信源，**默认停用**，不会自动开启采集。
2. 在信息源控制台启用三个信源：`commodity-futures`、`fx-rates`、`semiconductor-index`。
3. 在隔离测试栈内执行 `scripts/seed_source_validity_policies.py` 的 dry-run → `--apply` → `--verify`；预期 `校验通过: 20/20 条`，其中 `semiconductor-index` 为 `until_superseded` + 3 天（见 `.omo/evidence/task-14-market-indicator-monitoring.md`）。
4. 采集到首批读数后，在「情报聚合 → 行情监控」查看读数与走势；当前口径是**只记录、不判定**（`analysis_enabled=false`），界面不再显示阈值状态、涨跌统计或提醒入口。点击折线可放大查看近 90 天序列并横向拖动。

### 阈值与判定口径（默认关闭，可运行时开启）

> 以下阈值默认**不生效**：行情信号只落记录，不计算涨跌、不生成事件与提醒。需要恢复判定链路时，先把 `analysis_enabled` 设为 `true`（见下方配置 API）。

| 类别 | 持续偏离 | 单日冲击 | 严重性分档 |
| --- | --- | --- | --- |
| 期货 | 20 个观察点累计 8% | 5 个观察点内单日 3% | ≥15 critical / ≥10 high / ≥5 medium / else low |
| 汇率 | 20 个观察点累计 3% | 5 个观察点内单日 1.5% | ≥8 critical / ≥5 high / ≥3 medium / else low |
| 半导体 | 20 个观察点累计 12% | 5 个观察点内单日 4% | ≥25 critical / ≥15 high / ≥8 medium / else low |

- 触发为 OR：持续或冲击任一越阈即触发，阈值比较**含等于**。
- 冲击条件不受 `min_observations` 约束；持续条件至少需要 10 个观察点。
- 同一 episode（间隔 ≤5 个观察点）复用同一事件并刷新摘要/严重性；超出间隔开新 episode。
- 汇率信号按供应商 `settlement_currency` 命中（未填币种不命中）；大宗与半导体按行业/原材料命中；弱关联仍受 P2 上限约束。
- 行情事件不进入 AI 情报报告；未登记品种继续走既有相关性/分级路径。

### 配置 API

```powershell
# 只读：当前生效配置（含默认值、覆盖状态与启停）
Invoke-RestMethod http://127.0.0.1:8080/api/v1/market/config

# 只读：全部指标读数与近 30 观察点序列（判定字段仍返回，界面不再展示）
Invoke-RestMethod http://127.0.0.1:8080/api/v1/market/indicators

# 只读：单指标近 90 天观察点（放大走势图按需拉取）
Invoke-RestMethod "http://127.0.0.1:8080/api/v1/market/indicators/fut-CU/series?days=90"
```

写接口 `PUT /api/v1/market/config`（合并覆盖）与 `DELETE /api/v1/market/config`（回退默认）需要登录会话、`rule_manage` 权限与 Origin + CSRF。覆盖载荷示例：

```json
{"analysis_enabled": true, "indicators": {"fut-CU": {"sustained_change_pct": 6, "sustained_window": 15}}}
```

### 验证

```powershell
rg -F "signal-analysis-v11" README.md
rg -F "行情监控" README.md
```

## 已批准的下一阶段

2026-08-11 条件审批仅允许启动[《智能信源采集与分析落地执行计划》](智能信源采集与分析落地执行计划.md) v1.2 的研究轨开发阶段0技术 Spike；固定版本 RSSHub/Crawl4AI 的 ECS 旁路试跑、真实搜索 Provider、旁路域名治理、成本和 2 核 4G 容量边界统一纳入需独立验收的 ECS部署验证阶段0。

研究轨开发阶段0与 ECS部署验证阶段0均不授权正式发布、批量采集、生产凭据录入或对外开放抓取服务。2026-08-12 已单独批准最小调度切片：即时信源沿用独立 cron 高频采集，Scheduler 可按日/周创建研究任务，管理员可手动即时创建任务；这不等于批准自动执行研究或调用外部付费 API。阶段 1（监控轨连接器扩展）和阶段 2（研究轨）其余能力仍需取得前序验收证据后单独审批。
