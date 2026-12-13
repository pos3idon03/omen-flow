import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { streamDeepAgentPlan, createDeepAgentConversation } from '../api/deepAgent';
import { startRun } from '../api/runs';
import ChatView from '../components/chat/ChatView';
import DeepAgentInput from '../components/deepAgent/DeepAgentInput';
import { useDeepAgentStore } from '../stores/deepAgentStore';
import { contents, CONVERSATION, openPage } from './chatPage';
import { forget } from './chatServer';

vi.mock('../api/history', async () => (await import('./chatServer')).history);
vi.mock('../api/chat', () => ({
  uploadAttachment: vi.fn(), terminateThread: vi.fn(), matchWorkflowRoute: vi.fn(), generateChatTitle: vi.fn().mockResolvedValue('T'),
}));
vi.mock('../api/runs', () => ({
  startRun: vi.fn(), resumeRun: vi.fn(), getRunStatus: vi.fn(), terminateRun: vi.fn(), subscribeRunEvents: vi.fn(), followRun: vi.fn(),
}));
vi.mock('../api/approvals', () => ({ listApprovals: vi.fn().mockResolvedValue({ to_give: [], to_receive: [], done: [] }) }));
vi.mock('../api/deepAgent', () => ({
  streamDeepAgentPlan: vi.fn(), createDeepAgentConversation: vi.fn(), saveDeepAgentMessage: vi.fn(),
}));

const LONG = 'Ωmega <b>🙂</b>\n'.repeat(4_000).trim();

beforeEach(() => {
  vi.clearAllMocks();
  forget();
  Element.prototype.scrollIntoView = vi.fn();
  vi.mocked(startRun).mockReturnValue(new Promise(() => {}));
  vi.mocked(createDeepAgentConversation).mockResolvedValue({ id: 'A' } as never);
  vi.mocked(streamDeepAgentPlan).mockReturnValue(new AbortController());
  useDeepAgentStore.setState(useDeepAgentStore.getInitialState(), true);
});

describe.each([
  ['the chat', async () => {
    await openPage(CONVERSATION);
    render(<MemoryRouter><ChatView /></MemoryRouter>);
  }, () => vi.mocked(startRun).mock.calls.map((call) => call[1])],
  ['the box for a plan', async () => { render(<DeepAgentInput />); }, () => vi.mocked(streamDeepAgentPlan).mock.calls.map((call) => call[0])],
] as [string, () => Promise<void>, () => unknown[]][])('a text in %s', (_where, show, sent) => {
  const type = async (value: string) => {
    await show();
    const box = screen.getByRole('textbox', { name: 'Message' });
    fireEvent.change(box, { target: { value } });
    fireEvent.keyDown(box, { key: 'Enter' });
  };

  it.each(['', '   ', '\n\t  \n'])('is not sent when there is nothing in it: %j', async (nothing) => {
    await type(nothing);
    expect(screen.queryByRole('button', { name: 'Send' })).not.toBeInTheDocument();
    await Promise.resolve();
    expect(sent()).toEqual([]);
  });

  it('is sent complete when it is very long, without the spaces around it', async () => {
    await type(`  ${LONG} \n`);
    await vi.waitFor(() => expect(sent()).toHaveLength(1));
    expect(JSON.stringify(sent()[0])).toContain(JSON.stringify(LONG).slice(1, -1));
  });
});

it('a sent text is shown as it was typed, and none of it becomes a part of the page', async () => {
  await openPage(CONVERSATION);
  const { container } = render(<MemoryRouter><ChatView /></MemoryRouter>);
  const text = 'See <img src=x onerror=alert(1)> and <script>alert(2)</script>';
  const box = screen.getByRole('textbox', { name: 'Message' });
  fireEvent.change(box, { target: { value: text } });
  fireEvent.keyDown(box, { key: 'Enter' });
  await vi.waitFor(() => expect(contents()).toEqual([`user: ${text}`]));
  expect(await screen.findByText(text)).toBeInTheDocument();
  expect(container.querySelector('img[src="x"], script')).toBeNull();
});
