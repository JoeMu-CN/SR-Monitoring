import {cleanup, render, screen} from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import {api, type LlmUsage} from '../api';
import {LlmUsageTag} from './LlmUsageTag';

vi.mock('../api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../api')>();
  return {
    ...actual,
    api: {...actual.api, llmUsage: vi.fn()},
  };
});

const baseUsage: LlmUsage = {
  provider: 'openai-compatible',
  model: 'deepseek-v4-flash',
  as_of: '2026-12-01T02:00:00Z',
  calls: {today: 68, today_succeeded: 66, total: 2408, total_succeeded: 2397},
  tokens: {input_tokens: 8407, output_tokens: 9132, scope: 'research_only'},
  balance: {
    is_available: true,
    currency: 'CNY',
    total_balance: '123.45',
    granted_balance: '0.00',
    topped_up_balance: '123.45',
  },
  balance_error: null,
};

beforeEach(() => {
  vi.mocked(api.llmUsage).mockResolvedValue(baseUsage);
});

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe('LlmUsageTag', () => {
  it('加载后显示模型品牌名', async () => {
    render(<LlmUsageTag />);

    expect(await screen.findByText('DeepSeek')).toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'DeepSeek 模型用量'})).toBeInTheDocument();
  });

  it('点击展开显示余额、今日/累计次数，不展示赠金与 Token', async () => {
    const user = userEvent.setup();
    render(<LlmUsageTag />);

    await user.click(await screen.findByRole('button', {name: 'DeepSeek 模型用量'}));

    const dialog = screen.getByRole('dialog', {name: '模型用量'});
    expect(dialog).toHaveTextContent('¥123.45');
    expect(dialog).toHaveTextContent('今日');
    expect(dialog).toHaveTextContent('68');
    expect(dialog).toHaveTextContent('2,408');
    expect(dialog).not.toHaveTextContent('赠金');
    expect(dialog).not.toHaveTextContent('充值');
    expect(dialog).not.toHaveTextContent('Token');
  });

  it('余额不可用时只降级该行，次数照常展示', async () => {
    vi.mocked(api.llmUsage).mockResolvedValue({
      ...baseUsage,
      balance: null,
      balance_error: '余额查询网络失败',
    });
    const user = userEvent.setup();
    render(<LlmUsageTag />);

    await user.click(await screen.findByRole('button', {name: 'DeepSeek 模型用量'}));

    const dialog = screen.getByRole('dialog', {name: '模型用量'});
    expect(dialog).toHaveTextContent('余额查询网络失败');
    expect(dialog).toHaveTextContent('2,408');
  });

  it('接口失败时保留标签并提示用量暂不可用', async () => {
    vi.mocked(api.llmUsage).mockRejectedValue(new Error('network down'));
    const user = userEvent.setup();
    render(<LlmUsageTag />);

    await user.click(await screen.findByRole('button'));

    expect(screen.getByRole('dialog')).toHaveTextContent('用量暂不可用');
  });

  it('点击浮层外部关闭', async () => {
    const user = userEvent.setup();
    render(<LlmUsageTag />);

    await user.click(await screen.findByRole('button', {name: 'DeepSeek 模型用量'}));
    expect(screen.getByRole('dialog')).toBeInTheDocument();

    await user.click(document.body);

    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });
});
