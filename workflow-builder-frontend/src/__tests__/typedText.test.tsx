import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import AgentChatPanel from '../components/agents/AgentChatPanel';
import ExecuteModal from '../components/modals/ExecuteModal';
import { startAgentRun } from '../api/agents';
import { startRun } from '../api/runs';

vi.mock('../api/execution', () => ({ uploadAttachment: vi.fn(), terminateThread: vi.fn() }));
vi.mock('../api/approvals', () => ({ listApprovals: vi.fn() }));
vi.mock('../api/runs', () => ({
  startRun: vi.fn(), resumeRun: vi.fn(), followRun: vi.fn(), terminateRun: vi.fn(), getRunStatus: vi.fn(),
  getLatestRun: vi.fn().mockResolvedValue(null),
}));
vi.mock('../api/agents', () => ({
  startAgentRun: vi.fn(), resumeAgentRun: vi.fn(), getChatHistory: vi.fn().mockResolvedValue({ thread_id: 't', messages: [] }),
}));

describe('a text that is typed for an agent or a workflow', () => {
  const LONG = 'Ωmega <b>🙂</b> '.repeat(4_000).trim();

  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(startAgentRun).mockReturnValue(new Promise(() => {}));
    vi.mocked(startRun).mockReturnValue(new Promise(() => {}));
  });

  it.each([
    ['an agent', () => <AgentChatPanel agentId="a1" />, 'Type a message...', () => vi.mocked(startAgentRun).mock.calls],
    ['a workflow', () => <ExecuteModal open workflowId="wf" onClose={vi.fn()} />, 'Enter your message...', () => vi.mocked(startRun).mock.calls],
  ] as [string, () => JSX.Element, string, () => unknown[][]][])('is sent complete to %s, and not at all when it is only spaces', async (_what, page, name, sent) => {
    const user = userEvent.setup();
    render(<MemoryRouter>{page()}</MemoryRouter>);
    await user.type(screen.getByPlaceholderText(name), '   {Enter}');
    expect(sent()).toEqual([]);
    await user.click(screen.getByPlaceholderText(name));
    await user.paste(LONG);
    await user.keyboard('{Enter}');
    expect(sent()).toHaveLength(1);
    expect(sent()[0][1]).toBe(LONG);
  });
});
