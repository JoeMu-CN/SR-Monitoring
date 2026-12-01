---
name: stitch-design
description: 用 Google Stitch MCP 为供应商风险监控前端探索页面设计。读根 DESIGN.md 与现有同类页面，生成浅色和深色两套稿，截图存入 docs/design，用户接受 DEMO 后才进入实现。
---

# Stitch 设计探索

## 适用场景

新增页面、大面积改版，或需要对同一屏做多方案比选时使用。
不用于改文案、调间距、修 bug、补状态。

## 前置

- Stitch MCP 已配置在全局 `~/.config/opencode/opencode.json` 的 `mcp.servers.stitch`。
- 设计契约是仓库根 `DESIGN.md`：只读，禁止修改，禁止另建 `.stitch/DESIGN.md`。
- 先挑一个现有同类页面作为参照，读它而不是凭空设想。

## 步骤

1. **读契约**：读根 `DESIGN.md`，再读一个 `frontend/src/components/` 下的同类页面。
   记录实际的 App Shell（240px 侧栏、粘性顶栏、最大 1440px 内容区）、卡片与表格写法、状态表达。
2. **写 prompt**：落到 `docs/design/<feature>/prompt.md`，必须覆盖：
   - 页面目标与目标用户（采购经理的高密度日常工作）
   - 必须出现的数据、风险等级 P1–P4、以及加载/空/失败/禁用/只读状态
   - 结构约束：桌面 240px 侧栏、1024px 以下单列与底部导航、内容最大 1440px
   - 禁止项：装饰性渐变、玻璃拟态、渐变文字、营销式 Hero、紫色霓虹、虚构指标或状态
3. **建主题**：用 MCP 建或复用 Stitch 项目，上传根 `DESIGN.md` 作为 design system，并应用到本次 screen。
4. **生成两稿**：同 prompt 生成两次，一次浅色、一次深色，分别保存。
   Stitch 单次只出一种主题，不要指望一张图同时兼顾两套。
5. **落盘**：截图存 `docs/design/<feature>/screen-light.png` 与 `screen-dark.png`；
   导出的 HTML 存 `screen.html`（已在 `.gitignore`，不进版本库）。
6. **停**：把两张截图与关键取舍（纯色/渐变、边框、状态表达）发给用户，等明确接受。

## 红线

- 不修改 `DESIGN.md`、`frontend/src/components/ResearchView.tsx`、`frontend/src/components/SourceOnboardingAgentView.tsx`。
- 不把生成稿的 HTML/CSS 复制进 `frontend/src/`；实现必须复用现有组件与 Tailwind 工具类。
- DEMO 未被明确接受前，不改样式文件、不构建、不部署，也不用「先改一版看看」替代 DEMO。
- 不伪造数据、指标、在线状态或后端不具备的能力。

## 汇报

给出：`docs/design/<feature>/` 下的文件路径、本次 Stitch 调用次数、两套主题的取舍说明。
