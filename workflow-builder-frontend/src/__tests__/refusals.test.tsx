import { useState } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import AgentChatPanel from '../components/agents/AgentChatPanel';
import AgentChatSidebar from '../components/agents/AgentChatSidebar';
import ExecuteModal from '../components/modals/ExecuteModal';
import { deleteChatThread, getChatHistory, listChatThreads, streamAgentChat } from '../api/agents';
import { uploadAttachment } from '../api/execution';
import { followRun, startRun } from '../api/runs';
import { useUIStore } from '../stores/uiStore';
import { formatApiErrorMessage } from '../utils/formatApiErrorMessage';

vi.mock('../api/execution', () => ({ uploadAttachment: vi.fn(), terminateThread: vi.fn() }));
vi.mock('../api/approvals', () => ({ listApprovals: vi.fn().mockResolvedValue({ to_give: [], to_receive: [], done: [] }) }));
vi.mock('../api/runs', () => ({
  startRun: vi.fn(), resumeRun: vi.fn(), followRun: vi.fn(), terminateRun: vi.fn(), getRunStatus: vi.fn(),
}));
vi.mock('../api/agents', () => ({
  streamAgentChat: vi.fn(), resumeAgentChat: vi.fn(), getChatHistory: vi.fn(), listChatThreads: vi.fn(), deleteChatThread: vi.fn(),
}));

/** An error as the client makes it from the answer of the server. */
const refused = (status: number, code: string, detail = 'x') =>
  Object.assign(new Error(formatApiErrorMessage({ detail, code })!), { status, code });
const GONE = () => refused(404, 'conversation_not_found');
const BUSY = () => refused(503, 'conversation_owner_unknown', 'This conversation cannot be opened right now. Please try again in a moment.');
const HELLO = { id: 'm', role: 'assistant', content: 'Hello again', tool_calls: [], created_at: 'x' };

let fail: (err: Error) => void;
const box = () => screen.getByRole('textbox', { name: 'Message' });

function Chat({ thread = null }: { thread?: string | null }) {
  const [selected, setSelected] = useState(thread);
  return (
    <MemoryRouter>
      <output>{selected ?? 'new'}</output>
      <AgentChatPanel agentId="a1" selectedThreadId={selected} onThreadChange={setSelected} />
    </MemoryRouter>
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  useUIStore.setState({ toasts: [] });
  vi.mocked(getChatHistory).mockResolvedValue({ thread_id: 't', messages: [HELLO] } as never);
  vi.mocked(streamAgentChat).mockImplementation((_a, _m, _t, _f, _e, onError) => {
    fail = onError;
    return new AbortController();
  });
});

describe('the chat with an agent', () => {
  const send = async (text: string) => {
    if (text) await userEvent.type(box(), text);
    await userEvent.click(screen.getByRole('button', { name: 'Send' }));
  };

  it('begins anew when the server does not continue the conversation', async () => {
    render(<Chat thread="t" />);
    await screen.findByText('Hello again');
    await send('Hi');
    await act(async () => fail(GONE()));
    expect(screen.getByRole('alert')).toHaveTextContent(/cannot be continued.*Send your text again/);
    expect(box()).toHaveValue('Hi');
    expect(screen.getByText('new')).toBeInTheDocument();
    await send('');
    expect(vi.mocked(streamAgentChat).mock.calls.map((c) => c[2])).toEqual(['t', null]);
    expect(getChatHistory).toHaveBeenCalledTimes(1);
  });

  it('says that a file is not the own one, and does not go on waiting', async () => {
    render(<Chat />);
    await send('Read it');
    await act(async () => fail(refused(422, '', 'An attached file is not one of your uploads, so nothing was started. Please attach it again.')));
    expect(screen.getByRole('alert')).toHaveTextContent(/not one of your uploads.*attach it again/);
    expect(box()).toBeEnabled();
  });

  it('keeps the text and the files when they are too many', async () => {
    vi.mocked(uploadAttachment).mockImplementation(async (file) => (
      { attachment: { file_url: file.name, file_type: 'text', mime_type: 'application/vnd.ms-excel', original_name: file.name } }
    ) as never);
    const { container } = render(<Chat />);
    const files = Array.from({ length: 11 }, (_, i) => new File(['x'], `${i}.csv`));
    await userEvent.upload(container.querySelector<HTMLInputElement>('input[type=file]')!, files);
    await send('Read these');
    expect(screen.queryByText('Text: 0.csv')).not.toBeInTheDocument();
    const reason = 'You can attach at most 10 files to one message. 11 are attached.';
    await act(async () => fail(refused(422, '', reason)));
    expect(screen.getByRole('alert')).toHaveTextContent(reason);
    expect(box()).toHaveValue('Read these');
    expect(screen.getAllByText(/^Text: \d+\.csv$/)).toHaveLength(11);
  });

  it('begins anew also when the stream says it, where there is no status', async () => {
    render(<Chat thread="t" />);
    await screen.findByText('Hello again');
    await send('Hi');
    const onEvent = vi.mocked(streamAgentChat).mock.calls[0][4];
    await act(async () => onEvent({ type: 'error', message: 'Gone.', code: 'conversation_not_found' } as never));
    expect(box()).toHaveValue('Hi');
    expect(screen.getByText('new')).toBeInTheDocument();
  });

  it.each([
    ['503', BUSY, /try again in a moment/i], ['403', () => refused(403, 'agent_not_allowed'), /may not use this agent/],
  ])('keeps the text after a %s', async (_status, error, text) => {
    render(<Chat />);
    await send('Hi');
    await act(async () => fail(error()));
    expect(screen.getByRole('alert')).toHaveTextContent(text);
    expect(box()).toHaveValue('Hi');
    expect(box()).toBeEnabled();
  });

  it('opens a new chat when the one that was selected is gone', async () => {
    vi.mocked(getChatHistory).mockRejectedValue(GONE());
    render(<Chat thread="t" />);
    expect(await screen.findByRole('alert')).toHaveTextContent(/cannot be continued/);
    expect(screen.getByText('new')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Try again' })).not.toBeInTheDocument();
    expect(getChatHistory).toHaveBeenCalledTimes(1);
  });

  it('loads a conversation again that could not be opened', async () => {
    vi.mocked(getChatHistory).mockRejectedValueOnce(BUSY());
    render(<Chat thread="t" />);
    await userEvent.click(await screen.findByRole('button', { name: 'Try again' }));
    expect(await screen.findByText('Hello again')).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('says why a conversation was not deleted', async () => {
    vi.mocked(listChatThreads).mockResolvedValue([{ thread_id: 't', last_message: 'Hello' }] as never);
    vi.mocked(deleteChatThread).mockRejectedValue(BUSY());
    render(<AgentChatSidebar agentId="a1" activeThreadId={null} onSelect={vi.fn()} onNewChat={vi.fn()} />);
    await userEvent.click(await screen.findByRole('button', { name: 'Delete conversation: Hello' }));
    expect(useUIStore.getState().toasts[0].message).toMatch(/try again in a moment/i);
    expect(screen.getByText('Hello')).toBeInTheDocument();
  });
});

it('runs a workflow in a new conversation when the server does not continue the old one', async () => {
  vi.mocked(startRun).mockResolvedValueOnce({ run_id: 'r1', thread_id: 't1', status: 'queued' }).mockRejectedValueOnce(GONE());
  vi.mocked(followRun).mockImplementation((_id, onEvent) => {
    setTimeout(() => onEvent({ type: 'done', response: 'ok' }));
    return new AbortController();
  });
  render(<MemoryRouter><ExecuteModal open workflowId="wf" onClose={vi.fn()} /></MemoryRouter>);
  const run = () => userEvent.click(screen.getByRole('button', { name: /^run/i }));
  await userEvent.type(screen.getByLabelText('Message'), 'Go');
  await run();
  await screen.findByText('ok');
  await run();
  expect(await screen.findByRole('alert')).toHaveTextContent(/cannot be continued.*The next Run starts a new conversation/);
  expect(screen.getByLabelText('Message')).toHaveValue('Go');
  await run();
  expect(vi.mocked(startRun).mock.calls.map((c) => c[2])).toEqual([undefined, 't1', undefined]);
});
