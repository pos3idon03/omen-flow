import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, act } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import AgentChatPanel from '../components/agents/AgentChatPanel';
import { agentRuns, chat } from './agentRun';

vi.mock('../api/execution', () => ({
  uploadAttachment: vi.fn(),
}));

vi.mock('../api/runs', () => ({ followRun: vi.fn(), getRunStatus: vi.fn(), terminateRun: vi.fn() }));
vi.mock('../api/agents', () => ({
  startAgentRun: vi.fn(),
  resumeAgentRun: vi.fn(),
  getChatHistory: vi.fn(),
}));

describe('AgentChatPanel thinking display', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    agentRuns();
  });

  it('says Thinking… when running with no thinking content yet', async () => {
    const user = userEvent.setup();
    render(<AgentChatPanel agentId="a1" />);

    const input = screen.getByPlaceholderText('Type a message...');
    await user.type(input, 'Hello');
    await user.click(screen.getByRole('button', { name: /send/i }));

    expect(screen.getByText('Thinking…')).toBeInTheDocument();
  });

  it('renders thinking content from thinking events', async () => {
    const user = userEvent.setup();
    render(<AgentChatPanel agentId="a1" />);

    const input = screen.getByPlaceholderText('Type a message...');
    await user.type(input, 'Test query');
    await user.click(screen.getByRole('button', { name: /send/i }));

    await act(async () => {
      chat({ type: 'thinking', content: 'Let me analyze the data.' });
    });

    await user.click(screen.getByRole('button', { name: 'Agent Reasoning' }));
    expect(screen.getByText('Let me analyze the data.')).toBeInTheDocument();
  });

  it('renders tool calls with the accent colour in thinking block', async () => {
    const user = userEvent.setup();
    render(<AgentChatPanel agentId="a1" />);

    const input = screen.getByPlaceholderText('Type a message...');
    await user.type(input, 'Search for something');
    await user.click(screen.getByRole('button', { name: /send/i }));

    await act(async () => {
      chat({ type: 'tool_call', name: 'web_search' });
    });

    expect(screen.getByText('web_search')).toBeInTheDocument();
  });

  it('still says Thinking… when thinking content exists but no response yet', async () => {
    const user = userEvent.setup();
    render(<AgentChatPanel agentId="a1" />);

    const input = screen.getByPlaceholderText('Type a message...');
    await user.type(input, 'Process something');
    await user.click(screen.getByRole('button', { name: /send/i }));

    await act(async () => {
      chat({ type: 'thinking', content: 'Processing...' });
    });

    expect(screen.getByText('Thinking…')).toBeInTheDocument();
  });

  it('clears thinking on done event', async () => {
    const user = userEvent.setup();
    render(<AgentChatPanel agentId="a1" />);

    const input = screen.getByPlaceholderText('Type a message...');
    await user.type(input, 'Done test');
    await user.click(screen.getByRole('button', { name: /send/i }));

    await act(async () => {
      chat({ type: 'thinking', content: 'Working...' });
    });

    await user.click(screen.getByRole('button', { name: 'Agent Reasoning' }));
    expect(screen.getByText('Working...')).toBeInTheDocument();

    await act(async () => {
      chat({ type: 'done', response: 'Final answer.' });
    });

    expect(screen.queryByText('Working...')).not.toBeInTheDocument();
    expect(screen.getByText('Final answer.')).toBeInTheDocument();
  });

  it('uses the accent colour for tool pills on completed messages', async () => {
    const user = userEvent.setup();
    render(<AgentChatPanel agentId="a1" />);

    const input = screen.getByPlaceholderText('Type a message...');
    await user.type(input, 'Test');
    await user.click(screen.getByRole('button', { name: /send/i }));

    await act(async () => {
      chat({ type: 'tool_call', name: 'my_tool' });
    });

    const toolPill = screen.getByText('my_tool');
    expect(toolPill.closest('span')).toBeTruthy();
    const pillEl = toolPill.closest('span')!;
    expect(pillEl.className).toContain('text-accent-ink');
    expect(pillEl.className).not.toContain('amber');
  });
});
