import {cleanup, render, screen, waitFor, within} from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import {afterEach, beforeAll, beforeEach, describe, expect, it, vi} from 'vitest';
import {api, type ChatResponse} from '../api';
import type {Supplier} from '../types';
import {RiskAssistantView} from './RiskAssistantView';

// 仅把 chat 网络方法替换为可控 mock，保留真实 ApiError 与其他 api 成员。
vi.mock('../api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../api')>();
  return {
    ...actual,
    api: {
      ...actual.api,
      chat: vi.fn(),
      streamChat: vi.fn(),
      chatSteps: vi.fn(),
      cancelChatRun: vi.fn(),
      agentSessions: vi.fn(),
      agentSession: vi.fn(),
    },
  };
});

interface RenderOptions {
  readonly pendingQuery?: string | null;
  readonly suppliers?: Supplier[];
  readonly onAlertsChanged?: () => Promise<void>;
}

const renderAssistant = (options: RenderOptions = {}) => {
  const onClearPendingQuery = vi.fn();
  const onSelectRisk = vi.fn();
  const onSelectSupplier = vi.fn();
  const onAlertsChanged = options.onAlertsChanged ?? vi.fn().mockResolvedValue(undefined);
  const result = render(
    <RiskAssistantView
      riskItems={[]}
      suppliers={options.suppliers ?? []}
      agentStatus={null}
      onSelectRisk={onSelectRisk}
      onSelectSupplier={onSelectSupplier}
      pendingQuery={options.pendingQuery}
      onClearPendingQuery={onClearPendingQuery}
      onAlertsChanged={onAlertsChanged}
    />,
  );
  return {onClearPendingQuery, onSelectRisk, onSelectSupplier, onAlertsChanged, ...result};
};

const queryInput = () => screen.getByPlaceholderText('请输入自然语言对话查询') as HTMLInputElement;

const PRESET_QUERY = '查询当前启用的所有 P1 重大风险提醒';

// jsdom 未实现 Element#scrollIntoView；该组件挂载与消息更新时滚动到底部会调用它。
beforeAll(() => {
  Element.prototype.scrollIntoView ??= vi.fn();
});

beforeEach(() => {
  // 本组测试只观察「是否发送」与「发送了什么」，用挂起 Promise 避免响应渲染干扰计数。
  vi.mocked(api.chat).mockReturnValue(new Promise<ChatResponse>(() => {}));
  // 默认流式实现委托给被 mock 的 chat：既有断言仍观察 chat 调用，组件走流式路径。
  vi.mocked(api.streamChat).mockImplementation(async (question, sessionId, runToken, handlers) => {
    const response = await vi.mocked(api.chat)(question, sessionId, runToken);
    handlers.onToken?.(response.answer);
    handlers.onDone?.(response);
  });
  // 默认步骤轮询返回空步列表；个别用例再覆盖为真实步骤，避免未打桩导致定时器回调抛错。
  vi.mocked(api.chatSteps).mockResolvedValue({run_token: 'test-run', status: 'running', steps: []});
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.resetAllMocks();
});

describe('RiskAssistantView pendingQuery 预填与消费', () => {
  it('传入非空 pendingQuery 时输入框显示完整查询，而非保持空值', () => {
    renderAssistant({pendingQuery: PRESET_QUERY});

    expect(queryInput().value).toBe(PRESET_QUERY);
  });

  it('挂载时只预填，不自动调用 api.chat，发送必须由用户触发', () => {
    renderAssistant({pendingQuery: PRESET_QUERY});

    expect(api.chat).not.toHaveBeenCalled();
  });

  it('用户手动点击发送后，api.chat 恰好以该完整查询调用一次', async () => {
    const user = userEvent.setup();
    renderAssistant({pendingQuery: PRESET_QUERY});

    // 挂载阶段不得自动发送，否则本条会在点击前失败，而不是被挂载调用蒙混过关。
    expect(api.chat).not.toHaveBeenCalled();

    await user.click(screen.getByRole('button', {name: /发送/}));

    expect(api.chat).toHaveBeenCalledTimes(1);
    expect(api.chat).toHaveBeenCalledWith(PRESET_QUERY, null, expect.any(String));
  });

  it('onClearPendingQuery 恰好消费一次，避免重复清理或重复发送', () => {
    const {onClearPendingQuery} = renderAssistant({pendingQuery: PRESET_QUERY});

    expect(onClearPendingQuery).toHaveBeenCalledTimes(1);
  });

  it('pendingQuery 为 null 或纯空白时不预填、不发送、不消费', () => {
    const nullCase = renderAssistant({pendingQuery: null});
    expect(queryInput().value).toBe('');
    expect(api.chat).not.toHaveBeenCalled();
    expect(nullCase.onClearPendingQuery).not.toHaveBeenCalled();
    nullCase.unmount();

    const blankCase = renderAssistant({pendingQuery: '   '});
    expect(queryInput().value).toBe('');
    expect(api.chat).not.toHaveBeenCalled();
    expect(blankCase.onClearPendingQuery).not.toHaveBeenCalled();
  });
});

// 缺陷回归：清单内供应商的 verify_company 只读库内已采集核查记录（source=database），
// 工商字段仅存在于 content 文本（企业：X；统一社会信用代码：Y；登记状态：Z）。
// 旧实现不解析 content、且候选占位「未披露」会掩盖文本回退，导致卡片显示「未披露」，
// 并把库内数据错误标注为「天眼查 MCP 实时核查」。
describe('RiskAssistantView 库内已采集核查结果映射', () => {
  const databaseCheckResponse: ChatResponse = {
    session_id: 11,
    answer: '已读取该供应商库内最新的天眼查核查记录。',
    tool_calls: [
      {
        name: 'verify_company',
        arguments: {company_name: '宁波鸿腾精密制造股份有限公司'},
        result: {
          status: 'success',
          source: 'database',
          company_name: '宁波鸿腾精密制造股份有限公司',
          content: '企业：宁波鸿腾精密制造股份有限公司；统一社会信用代码：91330200MA2XXXXXXX；登记状态：存续',
        },
      },
    ],
  };

  it('结构化字段缺失时用 content 文本填充信用代码与登记状态，来源标注为库内已采集核查', async () => {
    vi.mocked(api.chat).mockResolvedValue(databaseCheckResponse);
    renderAssistant();

    const user = userEvent.setup();
    await user.type(queryInput(), '核查宁波鸿腾精密制造股份有限公司');
    await user.click(screen.getByRole('button', {name: /发送/}));

    // content 解析出的信用代码与登记状态必须真正渲染，而不是占位「未披露」。
    expect(await screen.findByText('91330200MA2XXXXXXX')).toBeInTheDocument();
    expect(screen.getByText('存续')).toBeInTheDocument();
    expect(screen.queryAllByText('未披露')).toHaveLength(0);
    // 来源必须按真实出处标注：库内已采集核查，而不是实时 MCP。
    expect(screen.getByText('库内已采集核查')).toBeInTheDocument();
    expect(screen.queryAllByText('天眼查 MCP 实时核查')).toHaveLength(0);
  });
});

// 缺陷回归：额度卡片此前固定取「第一个」get_budget 快照。同一轮里 Agent 常先查额度
// 再核查，而核查会消耗额度；取核查前的旧快照会让卡片余量与报告叙述的核查后额度对不上。
// 修复后应按时间顺序取最后一次额度快照（get_budget 顶层或 verify_company.usage）。
describe('RiskAssistantView 额度卡片取最新快照', () => {
  it('先 get_budget 后 verify_company 时显示核查后额度而非过期快照', async () => {
    vi.mocked(api.chat).mockResolvedValue({
      session_id: 41,
      answer: '已完成核查，额度见卡片。',
      tool_calls: [
        {
          name: 'get_budget',
          arguments: {},
          result: {daily_used: 0, daily_limit: 1000, monthly_used: 81, monthly_limit: 10000},
        },
        {
          name: 'verify_company',
          arguments: {company_name: '示例精密电子有限公司'},
          result: {
            status: 'completed',
            company_name: '示例精密电子有限公司',
            usage: {daily_used: 12, daily_limit: 1000, monthly_used: 93, monthly_limit: 10000},
          },
        },
      ],
    });
    renderAssistant();

    const user = userEvent.setup();
    await user.type(queryInput(), '核查示例精密电子有限公司');
    await user.click(screen.getByRole('button', {name: /发送/}));

    await screen.findByText('已完成核查，额度见卡片。');
    const cardText = document.body.textContent ?? '';
    // 核查后额度必须生效，核查前的过期快照不得出现。
    expect(cardText).toContain('12 / 1000');
    expect(cardText).toContain('93 / 10000');
    expect(cardText).not.toContain('0 / 1000');
    expect(cardText).not.toContain('81 / 10000');
  });
});

// 缺陷回归：额度卡片右上角此前写死绿色「额度充裕」，不读 quotaCard.status，
// 导致 daily/monthly 额度已耗尽时仍显示绿色充裕。修复后文案与颜色统一由
// mapQuota 判定的 status 驱动：正常绿色「额度充裕」，任一维度耗尽红色「额度已耗尽」。
describe('RiskAssistantView 额度卡片右上角状态标签随 quotaCard.status 变化', () => {
  const quotaResponse = (usage: Record<string, number>): ChatResponse => ({
    session_id: 51,
    answer: '额度查询完成。',
    tool_calls: [
      {
        name: 'get_budget',
        arguments: {},
        result: {status: 'success', ...usage},
      },
    ],
  });

  const askQuota = async (usage: Record<string, number>) => {
    vi.mocked(api.chat).mockResolvedValue(quotaResponse(usage));
    const user = userEvent.setup();
    renderAssistant();
    await user.type(queryInput(), '查询天眼查 API 今日和本月调用额度');
    await user.click(screen.getByRole('button', {name: /发送/}));
    return screen.findByText('额度查询完成。');
  };

  it('未耗尽时显示绿色「额度充裕」', async () => {
    await askQuota({daily_used: 12, daily_limit: 1000, monthly_used: 93, monthly_limit: 10000});

    const badge = screen.getByText('额度充裕');
    expect(badge.className).toContain('bg-emerald-100');
    expect(screen.queryByText('额度已耗尽')).toBeNull();
  });

  it('日额度正好耗尽时显示红色「额度已耗尽」，不再出现绿色充裕', async () => {
    await askQuota({daily_used: 1000, daily_limit: 1000, monthly_used: 93, monthly_limit: 10000});

    const badge = screen.getByText('额度已耗尽');
    expect(badge.className).toContain('bg-red-100');
    expect(screen.queryByText('额度充裕')).toBeNull();
  });

  it('月额度耗尽时显示红色「额度已耗尽」', async () => {
    await askQuota({daily_used: 12, daily_limit: 1000, monthly_used: 10000, monthly_limit: 10000});

    const badge = screen.getByText('额度已耗尽');
    expect(badge.className).toContain('bg-red-100');
    expect(screen.queryByText('额度充裕')).toBeNull();
  });

  it('额度超过上限（已用大于上限）时同样显示红色「额度已耗尽」', async () => {
    await askQuota({daily_used: 1005, daily_limit: 1000, monthly_used: 10001, monthly_limit: 10000});

    const badge = screen.getByText('额度已耗尽');
    expect(badge.className).toContain('bg-red-100');
    expect(screen.queryByText('额度充裕')).toBeNull();
  });
});

// 回归：monitoringStatus='high_risk' 只表示「存在任意当前风险(P1–P4)」，
// 卡片却一律显示「高危预警」，使已降级为 P2 的供应商仍被标成最高级。
describe('RiskAssistantView 供应商卡片风险标识按真实等级显示', () => {
  const makeSupplier = (id: string, riskLevel?: Supplier['riskLevel']): Supplier => ({
    id,
    code: `SUP-${id}`,
    legalName: `测试供应商${id}`,
    registrationNo: `91310000MA${id}`,
    productionLocation: '苏州 工业园区',
    tier: '核心',
    category: '微电子元件',
    suppliedProduct: '功率器件',
    monitoringStatus: riskLevel ? 'high_risk' : 'normal',
    riskLevel,
    lastUpdated: '2026-10-01 08:00:00',
  });

  const suppliersResponse = (ids: string[]): ChatResponse => ({
    session_id: 21,
    answer: '已检索启用中的重点供应商。',
    tool_calls: [{
      name: 'query_suppliers',
      arguments: {query: '重点供应商'},
      result: {status: 'success', total: ids.length, items: ids.map((id) => ({id, enabled: true}))},
    }],
  });

  const askAndSettle = async (suppliers: Supplier[]) => {
    vi.mocked(api.chat).mockResolvedValue(suppliersResponse(suppliers.map((sup) => sup.id)));
    const user = userEvent.setup();
    renderAssistant({suppliers});
    await user.type(queryInput(), '查询重点供应商');
    await user.click(screen.getByRole('button', {name: /发送/}));
    return screen.findByText(/重点供应商台账/);
  };

  it('riskLevel=P2 显示「高风险」而不是「高危预警」', async () => {
    await askAndSettle([makeSupplier('01', 'P2')]);

    expect(await screen.findByText('高风险')).toBeInTheDocument();
    expect(screen.queryAllByText('高危预警')).toHaveLength(0);
  });

  it('riskLevel=P1 显示「重大风险」', async () => {
    await askAndSettle([makeSupplier('02', 'P1')]);

    expect(await screen.findByText('重大风险')).toBeInTheDocument();
  });

  it('无当前等级时显示「正常监控」', async () => {
    await askAndSettle([makeSupplier('03')]);

    expect(await screen.findByText('正常监控')).toBeInTheDocument();
  });

  it('P3/P4 同样按真实等级显示中风险与低风险', async () => {
    await askAndSettle([makeSupplier('04', 'P3'), makeSupplier('05', 'P4')]);

    expect(await screen.findByText('中风险')).toBeInTheDocument();
    expect(screen.getByText('低风险')).toBeInTheDocument();
    expect(screen.queryAllByText('高危预警')).toHaveLength(0);
  });
});

// 缺陷回归：清单内供应商的 verify_company 会真实写入核查证据并创建/更新正式风险提醒，
// 但助手页此前没有完成回调，App 的 riskItems 快照要等浏览器刷新才更新。
describe('RiskAssistantView 核查写入告警后触发风险列表刷新', () => {
  const checkResponse = (alertIds: readonly number[]): ChatResponse => ({
    session_id: 31,
    answer: '已完成实时多维度核查。',
    tool_calls: [{
      name: 'verify_company',
      arguments: {company_name: '示例精密电子有限公司'},
      result: {status: 'completed', company_name: '示例精密电子有限公司', alert_ids: alertIds},
    }],
  });

  it('核查写入非空 alert_ids 时通知父级刷新风险列表', async () => {
    vi.mocked(api.chat).mockResolvedValue(checkResponse([42]));
    const onAlertsChanged = vi.fn().mockResolvedValue(undefined);
    renderAssistant({onAlertsChanged});

    const user = userEvent.setup();
    await user.type(queryInput(), '核查示例精密电子有限公司');
    await user.click(screen.getByRole('button', {name: /发送/}));

    expect(await screen.findByText('已完成实时多维度核查。')).toBeInTheDocument();
    await waitFor(() => expect(onAlertsChanged).toHaveBeenCalledTimes(1));
  });

  it('只读查询不触发刷新：没有核查写入就没有新增风险，无谓重取', async () => {
    vi.mocked(api.chat).mockResolvedValue({
      session_id: 32,
      answer: '当前 P1 提醒 1 条。',
      tool_calls: [{
        name: 'query_current_alerts',
        arguments: {level: 'P1'},
        result: {status: 'success', total: 1, items: [{alert_id: 1, level: 'P1'}]},
      }],
    });
    const onAlertsChanged = vi.fn().mockResolvedValue(undefined);
    renderAssistant({onAlertsChanged});

    const user = userEvent.setup();
    await user.type(queryInput(), '查询当前所有 P1 风险');
    await user.click(screen.getByRole('button', {name: /发送/}));

    expect(await screen.findByText('当前 P1 提醒 1 条。')).toBeInTheDocument();
    expect(onAlertsChanged).not.toHaveBeenCalled();
  });

  it('核查未产生告警（alert_ids 为空）时不触发刷新', async () => {
    vi.mocked(api.chat).mockResolvedValue(checkResponse([]));
    const onAlertsChanged = vi.fn().mockResolvedValue(undefined);
    renderAssistant({onAlertsChanged});

    const user = userEvent.setup();
    await user.type(queryInput(), '核查示例精密电子有限公司');
    await user.click(screen.getByRole('button', {name: /发送/}));

    expect(await screen.findByText('已完成实时多维度核查。')).toBeInTheDocument();
    expect(onAlertsChanged).not.toHaveBeenCalled();
  });

  it('刷新失败只追加次级提示，已成功的核查回答保持成功', async () => {
    vi.mocked(api.chat).mockResolvedValue(checkResponse([42]));
    const onAlertsChanged = vi.fn().mockRejectedValue(new Error('风险列表刷新失败'));
    renderAssistant({onAlertsChanged});

    const user = userEvent.setup();
    await user.type(queryInput(), '核查示例精密电子有限公司');
    await user.click(screen.getByRole('button', {name: /发送/}));

    // 成功回答仍在：刷新失败不得把已完成的核查改写成查询失败。
    expect(await screen.findByText('已完成实时多维度核查。')).toBeInTheDocument();
    expect(screen.queryByText(/查询失败：/)).toBeNull();
    await waitFor(() => expect(onAlertsChanged).toHaveBeenCalledTimes(1));
  });
});

// 运行期增量步骤：流式路径直接消费 SSE step 事件，在助手回复前逐条展示。
describe('RiskAssistantView 运行期执行步骤时间线', () => {
  it('消费 SSE step 事件逐行合并展示，不再轮询 chatSteps', async () => {
    vi.mocked(api.streamChat).mockImplementation(async (_question, _sessionId, _runToken, handlers) => {
      handlers.onStep?.({kind: 'analyzing', tool: null});
      handlers.onStep?.({kind: 'tool_start', tool: 'query_suppliers'});
      handlers.onStep?.({kind: 'tool_done', tool: 'query_current_alerts'});
      // 保持运行中，让时间线在断言期间可见。
      await new Promise(() => {});
    });
    const user = userEvent.setup();
    renderAssistant();

    await user.type(queryInput(), '查询重点供应商');
    await user.click(screen.getByRole('button', {name: /发送/}));

    // 3 条真实事件对应 3 行；行按事件时序逐行展开，因此逐个等待而不是一次性断言。
    expect(await screen.findByText('正在理解问题', {}, {timeout: 3000})).toBeInTheDocument();
    expect(await screen.findByText('检索重点供应商、地点与产品', {}, {timeout: 3000})).toBeInTheDocument();
    // 缺少匹配 tool_start 的 tool_done 仍单独成行，绝不丢事件。
    expect(await screen.findByText('检索当前有效 P1–P4 风险提醒', {}, {timeout: 3000})).toBeInTheDocument();

    // 流式路径不再发起步骤轮询。
    expect(api.chatSteps).not.toHaveBeenCalled();

    // 没有行首图标，只有末尾的完成对钩。
    const timeline = screen.getByTestId('execution-steps');
    expect(timeline.querySelector('.material-symbols-outlined')).toBeNull();
    expect(timeline.querySelector('.animate-spin')).toBeNull();

    // 旧的静态只读查询单行提示必须已被步骤时间线替换。
    expect(screen.queryByText(/助手正在执行只读查询/)).toBeNull();
  });

  it('欢迎语与头部不再包含只读提示与被删副标题文本', () => {
    renderAssistant();

    expect(screen.queryByText(/只读提示/)).toBeNull();
    expect(screen.queryByText(/支持检索重点供应商/)).toBeNull();
    // 欢迎正文与「只读查询」徽标仍然保留。
    expect(screen.getByText(/我可以帮助您查询当前启用的重点供应商/)).toBeInTheDocument();
    expect(screen.getByText('只读查询')).toBeInTheDocument();
  });
});

describe('RiskAssistantView 计划、停止与历史会话', () => {
  it('回答携带 plan 时渲染执行计划', async () => {
    vi.mocked(api.chat).mockResolvedValue({
      session_id: 1,
      answer: '已查询。',
      tool_calls: [],
      plan: {
        task_type: 'risk_explain',
        entities: ['甲公司'],
        time_window: '当前',
        steps: ['查当前提醒', '查证据'],
        clarification: null,
      },
    });
    const user = userEvent.setup();
    renderAssistant();

    await user.type(queryInput(), '为什么甲公司是 P1？');
    await user.click(screen.getByRole('button', {name: /发送/}));

    expect(await screen.findByText(/执行计划 · 风险解释/)).toBeInTheDocument();
    expect(screen.getByText('查当前提醒')).toBeInTheDocument();
  });

  it('回答携带 answer_detail 时渲染结论、证据缺口与追问', async () => {
    vi.mocked(api.chat).mockResolvedValue({
      session_id: 1,
      answer: '原始回答',
      tool_calls: [],
      answer_detail: {
        summary: '结构化摘要',
        conclusions: [
          {text: '当前没有有效提醒', kind: 'fact', evidence_refs: ['E1']},
        ],
        evidence: [
          {
            id: 'E1',
            type: 'query_current_alerts',
            title: '当前风险提醒',
            source: null,
            url: null,
            summary: 'total=0',
          },
        ],
        gaps: ['样本为空'],
        next_questions: ['要查历史提醒吗？'],
        proposed_actions: [],
      },
    });
    const user = userEvent.setup();
    renderAssistant();

    await user.type(queryInput(), '今天有什么风险？');
    await user.click(screen.getByRole('button', {name: /发送/}));

    expect(await screen.findByText('结构化研判')).toBeInTheDocument();
    expect(screen.getByText('当前没有有效提醒')).toBeInTheDocument();
    expect(screen.getByText(/证据缺口/)).toBeInTheDocument();
    expect(
      screen.getByRole('button', {name: '要查历史提醒吗？'}),
    ).toBeInTheDocument();
  });

  it('发送中显示停止按钮，点击后调用 cancelChatRun', async () => {
    vi.mocked(api.chat).mockReturnValue(new Promise<ChatResponse>(() => {}));
    vi.mocked(api.cancelChatRun).mockResolvedValue({status: 'cancelling'});
    const user = userEvent.setup();
    renderAssistant();

    await user.type(queryInput(), '查询风险');
    await user.click(screen.getByRole('button', {name: /发送/}));
    const stopButton = await screen.findByRole('button', {name: /停止/});
    await user.click(stopButton);

    await waitFor(() => expect(api.cancelChatRun).toHaveBeenCalledTimes(1));
    expect(vi.mocked(api.cancelChatRun).mock.calls[0][0]).toEqual(expect.any(String));
  });

  it('流式 token 逐步渲染为同一条助手消息', async () => {
    vi.mocked(api.streamChat).mockImplementation(async (_question, _sessionId, _runToken, handlers) => {
      handlers.onToken?.('流式');
      handlers.onToken?.('回答');
      handlers.onDone?.({
        session_id: 1,
        answer: '流式回答',
        tool_calls: [],
        plan: null,
        answer_detail: null,
      });
    });
    const user = userEvent.setup();
    renderAssistant();

    await user.type(queryInput(), '查询风险');
    await user.click(screen.getByRole('button', {name: /发送/}));

    expect(await screen.findByText('流式回答')).toBeInTheDocument();
  });

  it('历史会话列表可打开并恢复消息', async () => {
    vi.mocked(api.agentSessions).mockResolvedValue({
      items: [
        {
          id: 9,
          title: '历史第一问',
          agent_kind: 'risk_query',
          message_count: 2,
          updated_at: new Date().toISOString(),
        },
      ],
    });
    vi.mocked(api.agentSession).mockResolvedValue({
      id: 9,
      title: '历史第一问',
      agent_kind: 'risk_query',
      messages: [
        {
          id: 1,
          role: 'user',
          content: '历史第一问',
          tool_calls: [],
          answer_detail: {
            summary: '',
            conclusions: [],
            evidence: [],
            gaps: [],
            next_questions: [],
            proposed_actions: [],
          },
          created_at: new Date().toISOString(),
        },
        {
          id: 2,
          role: 'assistant',
          content: '历史回答',
          tool_calls: [],
          answer_detail: {
            summary: '',
            conclusions: [],
            evidence: [],
            gaps: [],
            next_questions: [],
            proposed_actions: [],
          },
          created_at: new Date().toISOString(),
        },
      ],
    });
    const user = userEvent.setup();
    renderAssistant();

    await user.click(screen.getByRole('button', {name: '历史会话'}));
    expect(await screen.findByText('历史第一问')).toBeInTheDocument();
    await user.click(screen.getByText('历史第一问'));
    expect(await screen.findByText('历史回答')).toBeInTheDocument();
  });
});

describe('RiskAssistantView 提问模板卡', () => {
  it('展示全部模板分类且不显示统计数', () => {
    renderAssistant();

    expect(screen.getByText('当前风险速览')).toBeInTheDocument();
    expect(screen.getByText('组合分析')).toBeInTheDocument();
    expect(screen.getByText('多轮追问')).toBeInTheDocument();
    expect(screen.queryByText(/^\d+ 类 · \d+ 条$/)).toBeNull();
  });

  it('组合分析模板也可填入输入框', async () => {
    const user = userEvent.setup();
    renderAssistant();

    await user.click(
      screen.getByRole('button', {
        name: /先列出当前 P1\/P2，再对前两家做供应商全景/,
      }),
    );

    expect(queryInput().value).toContain('先列出当前 P1/P2');
    expect(api.streamChat).not.toHaveBeenCalled();
  });

  it('点击右侧模板只填入输入框，不自动发送', async () => {
    const user = userEvent.setup();
    renderAssistant();

    await user.click(
      screen.getByRole('button', {
        name: /列出当前所有 P1、P2 风险提醒/,
      }),
    );

    expect(queryInput().value).toBe(
      '列出当前所有 P1、P2 风险提醒，按等级和更新时间排序。',
    );
    expect(api.streamChat).not.toHaveBeenCalled();
  });

  it('移动端模板按钮打开抽屉，选择后填入并关闭', async () => {
    const user = userEvent.setup();
    renderAssistant();

    await user.click(screen.getByRole('button', {name: '打开提问模板'}));
    const dialog = screen.getByRole('dialog', {name: '提问模板'});
    await user.click(
      within(dialog).getByRole('button', {
        name: /列出当前所有 P1、P2 风险提醒/,
      }),
    );

    expect(queryInput().value).toBe(
      '列出当前所有 P1、P2 风险提醒，按等级和更新时间排序。',
    );
    expect(screen.queryByRole('dialog', {name: '提问模板'})).not.toBeInTheDocument();
    expect(api.streamChat).not.toHaveBeenCalled();
  });
});

describe('RiskAssistantView Markdown 回答', () => {
  it('渲染标题、粗体、列表、表格和链接', async () => {
    vi.mocked(api.chat).mockResolvedValue({
      session_id: 1,
      answer: [
        '## 当前风险摘要',
        '',
        '**结论：** 当前有 1 条 P1 提醒。',
        '',
        '- **甲公司** · P1 · 评分 86',
        '- **乙公司** · P2 · 评分 72',
        '',
        '| 供应商 | 等级 |',
        '| --- | --- |',
        '| 甲公司 | P1 |',
        '',
        '[风险详情](https://example.com/risk/1)',
      ].join('\n'),
      tool_calls: [],
      plan: null,
      answer_detail: null,
    });
    const user = userEvent.setup();
    renderAssistant();

    await user.type(queryInput(), '今天有什么风险？');
    await user.click(screen.getByRole('button', {name: /发送/}));

    expect(
      await screen.findByRole('heading', {name: '当前风险摘要'}),
    ).toBeInTheDocument();
    expect(screen.getByText('结论：').tagName).toBe('STRONG');
    expect(screen.getByRole('list')).toBeInTheDocument();
    expect(screen.getByRole('table')).toBeInTheDocument();
    const link = screen.getByRole('link', {name: '风险详情'});
    expect(link).toHaveAttribute('target', '_blank');
    expect(link).toHaveAttribute('rel', 'noopener noreferrer');
  });

  it('拒绝 javascript: 链接，保留链接文字', async () => {
    vi.mocked(api.chat).mockResolvedValue({
      session_id: 1,
      answer: '[危险链接](javascript:alert(1))',
      tool_calls: [],
      plan: null,
      answer_detail: null,
    });
    const user = userEvent.setup();
    renderAssistant();

    await user.type(queryInput(), '测试');
    await user.click(screen.getByRole('button', {name: /发送/}));

    expect(await screen.findByText('危险链接')).toBeInTheDocument();
    expect(screen.queryByRole('link', {name: '危险链接'})).toBeNull();
  });
});
