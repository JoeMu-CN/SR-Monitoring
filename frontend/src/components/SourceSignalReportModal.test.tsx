import {cleanup, render, screen, waitFor, within} from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import {useState} from 'react';
import {afterEach, describe, expect, it, vi} from 'vitest';
import {
  api,
  ApiError,
  type SourceSignalDetailRead,
  type TycRiskReport,
} from '../api';
import {SourceSignalReportModal} from './SourceSignalReportModal';

const caseNo = '（2025）苏0583民初35299号';

const reportFixture: TycRiskReport = {
  report_kind: 'supplier_profile',
  company_name: '宁波鸿腾精密制造有限公司',
  supplier_code: 'SUP-0001',
  credit_code: '913302127995394959',
  reg_status: '存续',
  generated_at: '2026-09-29T04:30:00Z',
  period_key: 'tyc:SUP-0001:2026-W40',
  overview: {
    risk_stats: [
      {scope: '自身风险', risk_type: '开庭公告', risk_level: '警示', count: 1},
      {scope: '自身风险', risk_type: '法院公告', risk_level: '警示', count: 1},
      {scope: '周边风险', risk_type: '开庭公告', risk_level: '警示', count: 3},
      {scope: '周边风险', risk_type: '行政处罚', risk_level: '警示', count: 1},
      {scope: '历史风险', risk_type: '历史开庭公告', risk_level: '警示', count: 3},
    ],
    related_subjects: [
      {name: '宁波市翼腾精密制造有限公司', risk_types: ['开庭公告', '行政处罚']},
      {name: '宁波甬腾机电有限公司', risk_types: ['开庭公告']},
    ],
  },
  dimensions: [
    {
      key: 'get_risk_overview', name: '风险总览', status: 'success', risk_level: '警示',
      hit: true,
      summary: `可用专项工具获取详情：开庭公告 警示 1、法院公告 警示 1、历史开庭公告 警示 3；周边风险：关联企业宁波翼腾精密制造有限公司 行政处罚 1`,
      evidence_refs: [], raw_ref: 'dimensions.get_risk_overview.raw',
    },
    {
      key: 'get_judicial_case', name: '司法解析', status: 'success', risk_level: '警示',
      hit: true, summary: `${caseNo} · 买卖合同纠纷 · 被告 · 2025-12-10`,
      evidence_refs: [], raw_ref: 'dimensions.get_judicial_case.raw',
    },
    {
      key: 'get_court_hearing', name: '开庭公告', status: 'success', risk_level: '警示',
      hit: true,
      summary: `${caseNo} · 买卖合同纠纷 · 昆山市人民法院千灯法庭 · 2025-12-10 · 原告 苏州艾米尼奥驱动技术有限公司 vs 被告 宁波鸿腾精密制造股份有限公司`,
      evidence_refs: [], raw_ref: 'dimensions.get_court_hearing.raw',
    },
    {
      key: 'get_court_notice', name: '法院公告', status: 'success', risk_level: '警示',
      hit: true,
      summary: `${caseNo} · 2025-10-23 · 本院受理原告苏州艾米尼奥驱动技术有限公司诉被告宁波鸿腾精密制造股份有限公司买卖合同纠纷一案`,
      evidence_refs: [], raw_ref: 'dimensions.get_court_notice.raw',
    },
    {
      key: 'get_change_records', name: '历史变更记录', status: 'success', risk_level: '低风险',
      hit: true,
      summary: '2026-01-09 高级管理人员备案：张某某 → 李某某\n2025-12-01 经营范围变更：新增 精密零件加工；退出 旧设备销售\n2025-11-20 主要人员备案：张三、李四、王五；赵六',
      evidence_refs: [], raw_ref: 'dimensions.get_change_records.raw',
    },
    {
      key: 'get_tax_arrears', name: '欠税记录', status: 'success', risk_level: null,
      hit: false, summary: '未发现欠税记录', evidence_refs: [], raw_ref: null,
    },
    {
      key: 'get_random_check', name: '双随机抽查', status: 'empty', risk_level: null,
      hit: false, summary: '未发现双随机抽查记录', evidence_refs: [], raw_ref: null,
    },
    {
      key: 'get_administrative_penalty', name: '行政处罚', status: 'error', risk_level: null,
      hit: false, summary: '查询失败：上游超时', evidence_refs: [], raw_ref: null,
    },
    {
      key: 'get_administrative_license', name: '行政许可', status: 'quota_exhausted',
      risk_level: null, hit: false, summary: '额度耗尽，未执行查询', evidence_refs: [], raw_ref: null,
    },
    {
      key: 'get_annual_report', name: '年报公示', status: 'busy', risk_level: null,
      hit: false, summary: '查询繁忙，未执行查询', evidence_refs: [], raw_ref: null,
    },
  ],
};

const longContent = `该记录完整正文。${'细节内容。'.repeat(40)}`;

const detailWithReport: SourceSignalDetailRead = {
  id: 91,
  external_id: 'tyc-SUP-0001-2026-W40',
  title: '天眼查多维度核查：宁波鸿腾精密制造有限公司',
  content: longContent,
  url: null,
  published_at: '2026-09-29T04:30:00Z',
  collected_at: '2026-09-29T04:31:00Z',
  validity_profile: null,
  validity_state: 'active',
  processing_state: 'analyzed',
  valid_from: '2026-09-29T04:30:00Z',
  valid_until: null,
  review_due_at: null,
  validity_mode: 'until_superseded',
  validity_key: 'tyc:SUP-0001',
  lifecycle_action: 'assert',
  validity_policy_version: 'v1',
  validity_reason: {code: 'active', anchor_source: 'published_at', details: {}},
  summary: '重点命中：开庭公告 1、法院公告 1',
  report: reportFixture,
  report_truncated: false,
};

const detailWithoutReport: SourceSignalDetailRead = {
  ...detailWithReport,
  id: 92,
  title: 'E2E Source Signal 01',
  external_id: 'E2E-SOURCE-SIGNAL-01',
  summary: 'E2E 普通记录摘要',
  report: null,
};

// 非变更记录维度：单句仍为段落，多分句仍按「；」拆成列表。
const detailWithSingleClauseHit: SourceSignalDetailRead = {
  ...detailWithReport,
  report: {
    ...reportFixture,
    dimensions: reportFixture.dimensions.map((finding) => (
      finding.key === 'get_change_records'
        ? {...finding, key: 'get_actual_controller', name: '实际控制人', summary: '实际控制人为张某某'}
        : finding
    )),
  },
};

const detailWithNonChangeMultiClause: SourceSignalDetailRead = {
  ...detailWithReport,
  report: {
    ...reportFixture,
    dimensions: reportFixture.dimensions.map((finding) => (
      finding.key === 'get_change_records'
        ? {...finding, key: 'get_actual_controller', name: '实际控制人', summary: '实际控制人为张某某；持股比例 45%'}
        : finding
    )),
  },
};

// 证据条目只有在摘要没有覆盖时才需要保留：用于验证跨来源去重与折叠呈现。
const detailWithDistinctEvidence: SourceSignalDetailRead = {
  ...detailWithReport,
  report: {
    ...reportFixture,
    dimensions: reportFixture.dimensions.map((finding) => (
      finding.key === 'get_judicial_case'
        ? {...finding, evidence_refs: ['中国裁判文书网', '中国裁判文书网']}
        : finding
    )),
  },
};

// 旧报告没有 overview：应回退到 summary 文本解析。
const detailWithoutStructuredOverview: SourceSignalDetailRead = {
  ...detailWithReport,
  report: {
    ...reportFixture,
    overview: null,
  },
};

// 无法结构化的风险总览且没有 overview：应退回原句，而不是丢失内容。
const detailWithOverviewFallback: SourceSignalDetailRead = {
  ...detailWithReport,
  report: {
    ...reportFixture,
    overview: null,
    dimensions: reportFixture.dimensions.map((finding) => (
      finding.key === 'get_risk_overview'
        ? {...finding, summary: '上游仅返回一段无法结构化的风险说明'}
        : finding
    )),
  },
};

const Harness = ({onRequestError = vi.fn()}: {onRequestError?: (error: ApiError) => void}) => {
  const [activeSignal, setActiveSignal] = useState<{id: number; title: string} | null>(null);
  return (
    <div>
      <button type="button" onClick={() => setActiveSignal({id: 91, title: '天眼查多维度核查：宁波鸿腾精密制造有限公司'})}>
        打开报告
      </button>
      <button type="button" onClick={() => setActiveSignal({id: 92, title: 'E2E Source Signal 01'})}>
        打开非报告记录
      </button>
      <SourceSignalReportModal
        sourceId={17}
        activeSignal={activeSignal}
        onClose={() => setActiveSignal(null)}
        onRequestError={onRequestError}
      />
    </div>
  );
};

const openReport = async (user: ReturnType<typeof userEvent.setup>) => {
  await user.click(screen.getByRole('button', {name: '打开报告'}));
};

const findChangeCard = (hitGroup: HTMLElement): HTMLElement => {
  const card = within(hitGroup).getByText('历史变更记录').closest('li');
  if (card === null) throw new Error('未找到历史变更记录卡片');
  return card;
};

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe('采集记录完整报告弹窗', () => {
  it('打开时先显示加载态，成功后呈现结论、风险概览、合并案件与其余分组', async () => {
    let resolveDetail: (value: SourceSignalDetailRead) => void = () => undefined;
    vi.spyOn(api, 'sourceSignalDetail').mockImplementation(() => new Promise((resolve) => {
      resolveDetail = resolve;
    }));
    const user = userEvent.setup();
    render(<Harness />);

    await openReport(user);

    const dialog = screen.getByRole('dialog');
    expect(dialog).toHaveAttribute('aria-modal', 'true');
    expect(within(dialog).getByText('正在加载完整报告…')).toBeInTheDocument();
    expect(vi.mocked(api.sourceSignalDetail)).toHaveBeenCalledWith(17, 91, expect.anything());

    resolveDetail(detailWithReport);

    // 风险概览：风险总览不再作为命中卡片出现。
    const overview = await within(dialog).findByTestId('source-signal-report-overview');

    // 结论卡：主体、命中数、报告时间；最高等级概念已删除。
    expect(dialog).toHaveTextContent('宁波鸿腾精密制造有限公司');
    expect(dialog).toHaveTextContent('913302127995394959');
    expect(dialog).not.toHaveTextContent('最高等级');

    expect(overview).toHaveTextContent('开庭公告');
    expect(overview).toHaveTextContent('法院公告');
    expect(overview).toHaveTextContent('历史开庭公告');
    expect(overview).toHaveTextContent('关联主体');
    expect(overview).toHaveTextContent('宁波市翼腾精密制造有限公司');

    // 命中清单：同案号已合并为一条案件，变更记录独立展示。
    const hitGroup = within(dialog).getByTestId('source-signal-report-group-hit');
    expect(hitGroup).toHaveTextContent(caseNo);
    expect(hitGroup).toHaveTextContent('买卖合同纠纷');
    expect(hitGroup).toHaveTextContent('司法解析');
    expect(hitGroup).toHaveTextContent('开庭公告');
    expect(hitGroup).toHaveTextContent('法院公告');
    expect(hitGroup).toHaveTextContent('历史变更记录');
    expect(within(hitGroup).queryByText('风险总览')).not.toBeInTheDocument();

    // 正常（success 未命中）维度
    expect(within(dialog).getByTestId('source-signal-report-group-normal')).toHaveTextContent('欠税记录');
    // 空 / 失败 / 额度耗尽 / 繁忙均以文字状态呈现，不只靠颜色
    expect(within(dialog).getByTestId('source-signal-report-group-empty')).toHaveTextContent('双随机抽查');
    const errorGroup = within(dialog).getByTestId('source-signal-report-group-error');
    expect(errorGroup).toHaveTextContent('查询失败：上游超时');
    expect(errorGroup).toHaveTextContent('失败');
    expect(within(dialog).getByTestId('source-signal-report-group-skipped')).toHaveTextContent('额度耗尽');
    expect(within(dialog).getByTestId('source-signal-report-group-skipped')).toHaveTextContent('查询繁忙');
    expect(within(dialog).getByTestId('source-signal-report-attribution')).toHaveTextContent('数据来源：天眼查');
  });

  it('结论卡使用核查维度口径，不再出现最高等级', async () => {
    vi.spyOn(api, 'sourceSignalDetail').mockResolvedValue(detailWithReport);
    const user = userEvent.setup();
    render(<Harness />);

    await openReport(user);

    const dialog = screen.getByRole('dialog');
    const conclusion = within(dialog).getByRole('region', {name: '报告结论'});
    expect(conclusion).not.toHaveTextContent('最高等级');
    expect(conclusion).not.toHaveTextContent('高风险');
    expect(conclusion).not.toHaveTextContent('警示');
    expect(conclusion).toHaveTextContent('命中 5 个核查维度');
    expect(conclusion).not.toHaveTextContent('命中 5 项风险');
    const hitMetric = within(conclusion).getByText('命中风险').closest('div');
    expect(hitMetric?.querySelector('dd')?.textContent).toBe('5');
    expect(conclusion).toHaveTextContent('报告时间');
  });

  it('有 overview 时按 scope 分组：组内同类风险合并求和，关联主体按行展示', async () => {
    vi.spyOn(api, 'sourceSignalDetail').mockResolvedValue(detailWithReport);
    const user = userEvent.setup();
    render(<Harness />);

    await openReport(user);

    const dialog = screen.getByRole('dialog');
    const overview = await within(dialog).findByTestId('source-signal-report-overview');
    const items = within(overview).getByTestId('source-signal-report-overview-items');
    expect(within(items).getAllByRole('listitem').map((item) => item.textContent)).toEqual([
      '开庭公告1',
      '法院公告1',
      '开庭公告3',
      '行政处罚1',
      '历史开庭公告3',
    ]);
    expect(items).not.toHaveTextContent('警示');

    const ownScope = within(overview).getByTestId('source-signal-report-overview-scope-own');
    expect(ownScope).toHaveTextContent('自身风险');
    expect(within(ownScope).getAllByRole('listitem').map((item) => item.textContent)).toEqual([
      '开庭公告1',
      '法院公告1',
    ]);

    const surroundingScope = within(overview).getByTestId('source-signal-report-overview-scope-surrounding');
    expect(surroundingScope).toHaveTextContent('周边风险（关联主体）');
    expect(within(surroundingScope).getAllByRole('listitem').map((item) => item.textContent)).toEqual([
      '开庭公告3',
      '行政处罚1',
    ]);

    const historyScope = within(overview).getByTestId('source-signal-report-overview-scope-history');
    expect(historyScope).toHaveTextContent('历史风险');
    expect(within(historyScope).getAllByRole('listitem').map((item) => item.textContent)).toEqual([
      '历史开庭公告3',
    ]);

    const subjects = within(overview).getByTestId('source-signal-report-overview-surroundings');
    expect(subjects).toHaveTextContent('关联主体');
    const subjectRows = within(subjects).getAllByRole('listitem');
    expect(subjectRows).toHaveLength(2);
    expect(subjectRows[0]).toHaveTextContent('宁波市翼腾精密制造有限公司');
    expect(subjectRows[0]).toHaveTextContent('开庭公告 · 行政处罚');
    expect(subjectRows[1]).toHaveTextContent('宁波甬腾机电有限公司');
    expect(subjectRows[1]).toHaveTextContent('开庭公告');
  });

  it('无 overview 时回退到 summary 文本解析', async () => {
    vi.spyOn(api, 'sourceSignalDetail').mockResolvedValue(detailWithoutStructuredOverview);
    const user = userEvent.setup();
    render(<Harness />);

    await openReport(user);

    const dialog = screen.getByRole('dialog');
    const overview = await within(dialog).findByTestId('source-signal-report-overview');
    const items = within(overview).getByTestId('source-signal-report-overview-items');
    expect(within(items).getAllByRole('listitem').map((item) => item.textContent)).toEqual([
      '开庭公告1 项',
      '法院公告1 项',
      '历史开庭公告3 项',
    ]);
    expect(within(overview).getByTestId('source-signal-report-overview-surroundings')).toHaveTextContent('宁波翼腾精密制造有限公司');
  });

  it('风险概览无法结构化时退回原句并保持紧凑', async () => {
    vi.spyOn(api, 'sourceSignalDetail').mockResolvedValue(detailWithOverviewFallback);
    const user = userEvent.setup();
    render(<Harness />);

    await openReport(user);

    const dialog = screen.getByRole('dialog');
    const overview = await within(dialog).findByTestId('source-signal-report-overview');
    expect(overview).toHaveTextContent('上游仅返回一段无法结构化的风险说明');
    expect(within(overview).queryByTestId('source-signal-report-overview-items')).not.toBeInTheDocument();
  });

  it('同一案号的司法解析、开庭公告、法院公告合并为一条案件', async () => {
    vi.spyOn(api, 'sourceSignalDetail').mockResolvedValue(detailWithReport);
    const user = userEvent.setup();
    render(<Harness />);

    await openReport(user);

    const dialog = screen.getByRole('dialog');
    const hitGroup = within(dialog).getByTestId('source-signal-report-group-hit');
    const caseGroup = within(hitGroup).getByTestId('source-signal-case-group');

    expect(within(caseGroup).getByText(caseNo)).toBeInTheDocument();
    expect(caseGroup).toHaveTextContent('来源：司法解析 · 开庭公告 · 法院公告');
    expect(caseGroup).toHaveTextContent('买卖合同纠纷');
    expect(caseGroup).toHaveTextContent('昆山市人民法院千灯法庭');
    expect(caseGroup).toHaveTextContent('本院受理原告');
    // 开庭日期在司法解析与开庭公告中重复，只保留一次。
    expect((caseGroup.textContent?.match(/2025-12-10/g) ?? []).length).toBe(1);
    expect(within(hitGroup).getAllByText(caseNo)).toHaveLength(1);
    expect(within(caseGroup).queryByText('历史变更记录')).not.toBeInTheDocument();
    expect(within(hitGroup).getByText('历史变更记录')).toBeInTheDocument();
  });

  it('非变更记录维度仍按分号拆成列表项，摘要中已有的证据不再重复成排', async () => {
    vi.spyOn(api, 'sourceSignalDetail').mockResolvedValue(detailWithNonChangeMultiClause);
    const user = userEvent.setup();
    render(<Harness />);

    await openReport(user);

    const dialog = screen.getByRole('dialog');
    const hitGroup = await within(dialog).findByTestId('source-signal-report-group-hit');
    const card = within(hitGroup).getByText('实际控制人').closest('li');
    if (card === null) throw new Error('未找到实际控制人卡片');
    const summary = within(card).getByTestId('source-signal-dimension-summary');

    const clauses = within(summary).getAllByRole('listitem');
    expect(clauses.map((item) => item.textContent)).toEqual([
      '实际控制人为张某某',
      '持股比例 45%',
    ]);
    expect(summary.querySelector('p')).toBeNull();

    expect(within(card).queryByRole('list', {name: '实际控制人证据引用'})).not.toBeInTheDocument();
    const diagnostics = card.querySelector('details');
    expect(diagnostics).not.toHaveAttribute('open');
    expect(diagnostics).toHaveTextContent('技术字段：get_actual_controller');
  });

  it('历史变更记录按记录分块，新增/退出成为块内子项，名单保持整段', async () => {
    vi.spyOn(api, 'sourceSignalDetail').mockResolvedValue(detailWithReport);
    const user = userEvent.setup();
    render(<Harness />);

    await openReport(user);

    const dialog = screen.getByRole('dialog');
    const hitGroup = await within(dialog).findByTestId('source-signal-report-group-hit');
    const changeCard = findChangeCard(hitGroup);
    const summary = within(changeCard).getByTestId('source-signal-dimension-summary');
    const records = within(summary).getAllByTestId('source-signal-change-record');
    expect(records).toHaveLength(3);

    // 普通记录：标题 + 一整段内容，不拆成圆点。
    expect(records[0]).toHaveTextContent('2026-01-09 高级管理人员备案');
    expect(records[0]).toHaveTextContent('张某某 → 李某某');
    expect(within(records[0]!).queryAllByTestId('source-signal-change-item')).toHaveLength(0);

    // 新增 / 退出：同一记录内两个子项。
    expect(records[1]).toHaveTextContent('2025-12-01 经营范围变更');
    const items = within(records[1]!).getAllByTestId('source-signal-change-item');
    expect(items.map((item) => item.textContent)).toEqual([
      '新增精密零件加工',
      '退出旧设备销售',
    ]);
    expect(items[0]).toHaveTextContent('新增');
    expect(items[0]).toHaveTextContent('精密零件加工');
    expect(items[1]).toHaveTextContent('退出');

    // 名单 / 长文本：内容中的「；」保留在同一段，不拆成子项。
    expect(records[2]).toHaveTextContent('2025-11-20 主要人员备案');
    expect(records[2]).toHaveTextContent('张三、李四、王五；赵六');
    expect(within(records[2]!).queryAllByTestId('source-signal-change-item')).toHaveLength(0);

    expect(changeCard).toHaveTextContent('低风险');
    expect(changeCard.querySelector('details')).toHaveTextContent('技术字段：get_change_records');
  });

  it('证据与摘要去重，仅保留摘要之外的条目并收进折叠区', async () => {
    vi.spyOn(api, 'sourceSignalDetail').mockResolvedValue(detailWithDistinctEvidence);
    const user = userEvent.setup();
    render(<Harness />);

    await openReport(user);

    const dialog = screen.getByRole('dialog');
    const hitGroup = await within(dialog).findByTestId('source-signal-report-group-hit');
    const caseGroup = within(hitGroup).getByTestId('source-signal-case-group');
    const evidence = within(caseGroup).getByRole('list', {name: `${caseNo}证据引用`, hidden: true});
    expect(within(evidence).getAllByRole('listitem', {hidden: true}).map((item) => item.textContent?.trim())).toEqual([
      '·中国裁判文书网',
    ]);
    expect((caseGroup.textContent?.match(/中国裁判文书网/g) ?? []).length).toBe(1);
    expect(caseGroup.querySelector('details')).toHaveTextContent('get_judicial_case');
    expect(caseGroup.querySelector('details')).toHaveTextContent('get_court_hearing');
    expect(caseGroup.querySelector('details')).toHaveTextContent('get_court_notice');
  });

  it('非变更记录维度的单句摘要仍渲染为段落', async () => {
    vi.spyOn(api, 'sourceSignalDetail').mockResolvedValue(detailWithSingleClauseHit);
    const user = userEvent.setup();
    render(<Harness />);

    await openReport(user);

    const dialog = screen.getByRole('dialog');
    const hitGroup = await within(dialog).findByTestId('source-signal-report-group-hit');
    const card = within(hitGroup).getByText('实际控制人').closest('li');
    if (card === null) throw new Error('未找到实际控制人卡片');
    const summary = within(card).getByTestId('source-signal-dimension-summary');

    expect(summary.tagName).toBe('P');
    expect(summary).toHaveTextContent('实际控制人为张某某');
    expect(summary.querySelector('ul')).toBeNull();
  });

  it('维度摘要使用平衡换行并保留长标识符换行（text-balance + break-words）', async () => {
    vi.spyOn(api, 'sourceSignalDetail').mockResolvedValue(detailWithReport);
    const user = userEvent.setup();
    render(<Harness />);

    await openReport(user);
    await screen.findByTestId('source-signal-report-attribution');

    const summaries = screen.getAllByTestId('source-signal-dimension-summary');
    expect(summaries.length).toBeGreaterThan(0);
    for (const summary of summaries) {
      expect(summary.className).toContain('text-balance');
      expect(summary.className).toContain('break-words');
      expect(summary.className).toContain('whitespace-pre-wrap');
    }
  });

  it('ESC 关闭并把焦点还原到触发按钮', async () => {
    vi.spyOn(api, 'sourceSignalDetail').mockResolvedValue(detailWithReport);
    const user = userEvent.setup();
    render(<Harness />);

    await openReport(user);
    await screen.findByTestId('source-signal-report-attribution');

    await user.keyboard('{Escape}');

    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(screen.getByRole('button', {name: '打开报告'})).toHaveFocus();
  });

  it('Tab 焦点陷阱：从最后一个可聚焦元素回卷到第一个', async () => {
    // 用错误态构造两个可聚焦元素（关闭 + 重试），焦点陷阱才有回卷语义。
    vi.spyOn(api, 'sourceSignalDetail').mockRejectedValue(new ApiError(500, '报告服务暂不可用'));
    const user = userEvent.setup();
    render(<Harness />);

    await openReport(user);
    const dialog = await screen.findByRole('dialog');
    await within(dialog).findByRole('alert');

    const focusables = within(dialog).getAllByRole('button');
    const first = focusables[0]!;
    const last = focusables[focusables.length - 1]!;
    expect(first).toBe(dialog.querySelector('button'));

    last.focus();
    await user.tab();
    expect(first).toHaveFocus();

    first.focus();
    await user.tab({shift: true});
    expect(last).toHaveFocus();
  });

  it('详情端点 500 时显示错误态并可重试恢复，且始终可关闭', async () => {
    const request = vi.spyOn(api, 'sourceSignalDetail')
      .mockRejectedValueOnce(new ApiError(500, '报告服务暂不可用'))
      .mockResolvedValueOnce(detailWithReport);
    const user = userEvent.setup();
    render(<Harness />);

    await openReport(user);

    const dialog = screen.getByRole('dialog');
    expect(await within(dialog).findByRole('alert')).toHaveTextContent('报告服务暂不可用');
    expect(within(dialog).getByRole('button', {name: '关闭完整报告'})).toBeEnabled();

    await user.click(within(dialog).getByRole('button', {name: '重试'}));

    expect(await within(dialog).findByTestId('source-signal-report-attribution')).toBeInTheDocument();
    expect(request).toHaveBeenCalledTimes(2);
  });

  it('权限错误上报会话边界，非权限错误不上报', async () => {
    const onRequestError = vi.fn();
    vi.spyOn(api, 'sourceSignalDetail').mockRejectedValueOnce(new ApiError(500, '内部错误'));
    const user = userEvent.setup();
    render(<Harness onRequestError={onRequestError} />);
    await openReport(user);
    await screen.findByRole('alert');
    expect(onRequestError).not.toHaveBeenCalled();
    await user.keyboard('{Escape}');

    vi.mocked(api.sourceSignalDetail).mockRejectedValueOnce(new ApiError(403, '权限不足'));
    await openReport(user);
    await waitFor(() => expect(onRequestError).toHaveBeenCalledWith(expect.objectContaining({status: 403})));
  });

  it('非报告记录显示 no-report 状态与完整正文，不显示天眼查署名', async () => {
    vi.spyOn(api, 'sourceSignalDetail').mockResolvedValue(detailWithoutReport);
    const user = userEvent.setup();
    render(<Harness />);

    await user.click(screen.getByRole('button', {name: '打开非报告记录'}));

    const dialog = screen.getByRole('dialog');
    expect(await within(dialog).findByTestId('source-signal-report-no-report')).toHaveTextContent('没有结构化多维度报告');
    expect(within(dialog).getByText(longContent)).toBeInTheDocument();
    expect(within(dialog).queryByTestId('source-signal-report-attribution')).not.toBeInTheDocument();
    expect(within(dialog).queryByTestId('source-signal-report-group-hit')).not.toBeInTheDocument();
  });

  it('报告被截断时显示截断说明', async () => {
    vi.spyOn(api, 'sourceSignalDetail').mockResolvedValue({
      ...detailWithReport,
      report: null,
      report_truncated: true,
    });
    const user = userEvent.setup();
    render(<Harness />);

    await openReport(user);

    expect(await screen.findByTestId('source-signal-report-no-report')).toHaveTextContent('原始报告过大');
  });

  it('切换激活记录时旧请求晚到的响应不得覆盖新记录的响应', async () => {
    const pending: Array<(value: SourceSignalDetailRead) => void> = [];
    vi.spyOn(api, 'sourceSignalDetail').mockImplementation(() => new Promise((resolve) => {
      pending.push(resolve);
    }));
    const user = userEvent.setup();
    render(<Harness />);

    await openReport(user);
    await user.keyboard('{Escape}');
    await user.click(screen.getByRole('button', {name: '打开非报告记录'}));

    // 旧请求（91）晚于新请求（92）返回：不得遮蔽新记录的 no-report 响应。
    pending[1]!(detailWithoutReport);
    expect(await screen.findByTestId('source-signal-report-no-report')).toBeInTheDocument();
    pending[0]!(detailWithReport);
    await new Promise((resolve) => setTimeout(resolve, 30));
    expect(screen.queryByTestId('source-signal-report-attribution')).not.toBeInTheDocument();
    expect(screen.getByTestId('source-signal-report-no-report')).toBeInTheDocument();
  });

  it('关闭后晚到的响应不更新弹窗状态（再次打开仍从加载态开始）', async () => {
    const pending: Array<(value: SourceSignalDetailRead) => void> = [];
    vi.spyOn(api, 'sourceSignalDetail').mockImplementation(() => new Promise((resolve) => {
      pending.push(resolve);
    }));
    const user = userEvent.setup();
    render(<Harness />);

    await openReport(user);
    await user.keyboard('{Escape}');
    pending[0]!(detailWithReport);
    await new Promise((resolve) => setTimeout(resolve, 30));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();

    await openReport(user);
    const dialog = screen.getByRole('dialog');
    expect(within(dialog).getByText('正在加载完整报告…')).toBeInTheDocument();
  });

  it('遮罩层级 z-[60] 高于移动端导航 z-50，且弹窗位于遮罩内', async () => {
    vi.spyOn(api, 'sourceSignalDetail').mockResolvedValue(detailWithReport);
    const user = userEvent.setup();
    render(<Harness />);

    await openReport(user);

    const overlay = await screen.findByTestId('source-signal-report-overlay');
    expect(overlay.className).toContain('z-[60]');
    expect(overlay.className).not.toContain('z-50');
    expect(overlay).toContainElement(screen.getByRole('dialog'));
  });
});
