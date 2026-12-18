import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Link, MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { streamAgentChat } from '../api/agents';
import { terminateThread, uploadAttachment } from '../api/chat';
import { createDeepAgentConversation, getDeepAgentConversation, streamDeepAgentPlan, terminateDeepAgentRun } from '../api/deepAgent';
import { listThreads } from '../api/history';
import { getRunStatus, subscribeRunEvents } from '../api/runs';
import DeepAgentPage from '../pages/DeepAgentPage';
import HomePage from '../pages/HomePage';
import PositionChatPage from '../pages/PositionChatPage';
import ThreadsPage from '../pages/ThreadsPage';
import { useAuthStore } from '../stores/authStore';
import { useChatStore } from '../stores/chatStore';
import { useDeepAgentStore } from '../stores/deepAgentStore';
import { guardEvent } from './approvalRow';
import { contents, emptyPage } from './chatPage';
import { forget, history, last, open, records, streams } from './chatServer';

vi.mock('../api/history', async () => ({
  ...(await import('./chatServer')).history,
  listThreads: vi.fn().mockResolvedValue({ threads: [], total: 0, has_more: false }),
}));
vi.mock('../api/chat', () => ({
  uploadAttachment: vi.fn(), terminateThread: vi.fn(), matchWorkflowRoute: vi.fn(), generateChatTitle: vi.fn().mockResolvedValue('Title'),
}));
vi.mock('../api/runs', () => ({
  startRun: vi.fn(), resumeRun: vi.fn(), getRunStatus: vi.fn(), terminateRun: vi.fn(), subscribeRunEvents: vi.fn(), followRun: vi.fn(),
}));
vi.mock('../api/agents', () => ({ streamAgentChat: vi.fn(), resumeAgentChat: vi.fn() }));
vi.mock('../api/approvals', () => ({ listApprovals: vi.fn().mockResolvedValue({ to_give: [], to_receive: [], done: [] }) }));
vi.mock('../api/llm', () => ({ listLLMConfigs: vi.fn().mockResolvedValue([]) }));
vi.mock('../api/jobPositions', () => ({
  getJobPosition: vi.fn(async (id: string) => ({ id, name: 'Buyer', description: '', workflows: [], agents: [{ id: 'a1', name: 'Writer' }] })),
}));
vi.mock('../api/workflows', () => ({ listWorkflows: vi.fn().mockResolvedValue([]) }));
vi.mock('../api/deepAgent', () => ({
  streamDeepAgentPlan: vi.fn(), createDeepAgentConversation: vi.fn(), saveDeepAgentMessage: vi.fn().mockResolvedValue({}),
  getDeepAgentConversation: vi.fn(), terminateDeepAgentRun: vi.fn(),
}));

const ASSISTANT = '00000000-0000-4000-8000-000000000001';
const FILE = { file_url: 'u', file_type: 'pdf', mime_type: 'application/pdf', original_name: 'doc.pdf', storage_path: 'p' };
const OLD = { id: 'old', title: 'Memo', mode: 'manual', workflow_id: 'wf', thread_id: 'thread-old', created_at: 'x' };
const NEW = {
  id: 'new-1', title: 'New Chat', mode: 'manual', thread_id: 'thread-new', created_at: 'y', conversation_type: 'agent', agent_id: ASSISTANT,
};

const s = () => useChatStore.getState();
const flush = () => act(() => new Promise((r) => setTimeout(r, 0)));
const box = () => screen.getByRole('textbox', { name: 'Message' });
/** Agent, text, conversation of the server and files of each message that was sent. */
const sent = () => vi.mocked(streamAgentChat).mock.calls.map((c) => ({ agent: c[0], text: c[1], thread: c[5], files: c[6] }));

function Where() {
  return <output aria-label="path">{useLocation().pathname}</output>;
}
const path = () => screen.getByLabelText('path').textContent;

async function visit(at = '/') {
  const page = render(
    <MemoryRouter initialEntries={[at]}>
      <Where />
      <Link to="/">Go home</Link>
      <Link to="/threads/new-1">Go to the thread</Link>
      <Link to="/position/p1">Go to the position</Link>
      <Routes>
        <Route path="/" element={<HomePage />} />
        <Route path="/threads/:conversationId?" element={<ThreadsPage />} />
        <Route path="/position/:positionId" element={<PositionChatPage />} />
        <Route path="/deep-agent/:conversationId?" element={<DeepAgentPage />} />
      </Routes>
    </MemoryRouter>,
  );
  await flush();
  return page;
}

/** The page is loaded again while a run of an older conversation is at work. */
function leaveARunAtWork() {
  history.listConversations.mockResolvedValue([OLD]);
  localStorage.setItem('chat-active-run', JSON.stringify([{ conversationId: 'old', runId: 'run-1', startedAt: Date.now(), workflowId: 'wf' }]));
  vi.mocked(getRunStatus).mockResolvedValue({ run_id: 'run-1', status: 'running' });
}

beforeEach(() => {
  vi.clearAllMocks();
  forget();
  emptyPage();
  Element.prototype.scrollIntoView = vi.fn();
  useDeepAgentStore.setState(useDeepAgentStore.getInitialState(), true);
  useAuthStore.setState({ user: { id: 'u1', username: 'ann', email: 'a@x.io', platform_role: 'user', workflow_access: [] } as never });
  history.listConversations.mockResolvedValue([]);
  history.createConversation.mockImplementation(async (data: object) => ({ ...NEW, thread_id: null, ...data }));
  vi.mocked(uploadAttachment).mockResolvedValue({ attachment: FILE } as never);
  vi.mocked(subscribeRunEvents).mockImplementation((id, e, f, d) => open(id, e as never, f, d));
  vi.mocked(streamAgentChat).mockImplementation((_a, _m, e, f, d) => open('agent', e as never, f, d));
});

describe('a question on the home page', () => {
  it('goes to the assistant in a new thread, which opens, also when nothing else is set up', async () => {
    await visit();
    await userEvent.type(box(), 'Hello{Enter}');
    await waitFor(() => expect(sent()).toEqual([{ agent: ASSISTANT, text: 'Hello', thread: undefined, files: undefined }]));
    expect(history.createConversation).toHaveBeenCalledWith(expect.objectContaining({ agent_id: ASSISTANT, conversation_type: 'agent' }));
    expect(path()).toBe('/threads/new-1');
    act(() => last().send({ type: 'done', response: 'Hi Ann.' }));
    expect(await screen.findByText('Hi Ann.')).toBeInTheDocument();
  });

  it('takes its files with it', async () => {
    const { container } = await visit();
    await userEvent.upload(container.querySelector<HTMLInputElement>('input[type=file]')!, new File(['%PDF'], 'doc.pdf', { type: 'application/pdf' }));
    await userEvent.type(box(), 'Read this{Enter}');
    await waitFor(() => expect(sent()).toMatchObject([{ agent: ASSISTANT, text: 'Read this', files: [FILE] }]));
  });

  it.each(['at once', 'after a reload'])('is followed up with the same agent in the same thread: %s', async (when) => {
    const page = await visit();
    await userEvent.type(box(), 'Hello{Enter}');
    await waitFor(() => expect(streams).toHaveLength(1));
    act(() => {
      last().send({ type: 'thread_id', thread_id: 'thread-new' } as never);
      last().send({ type: 'done', response: 'Hi Ann.' });
    });
    await flush();
    if (when === 'after a reload') {
      page.unmount();
      emptyPage();
      history.listConversations.mockResolvedValue([NEW]);
      await visit('/threads/new-1');
    }
    await userEvent.type(box(), 'And now?{Enter}');
    await waitFor(() => expect(sent()).toHaveLength(2));
    expect(sent()[1]).toMatchObject({ agent: ASSISTANT, text: 'And now?', thread: 'thread-new' });
    expect(history.createConversation).toHaveBeenCalledTimes(1);
  });

  it('can be sent again to the assistant when the server has turned it away', async () => {
    await visit();
    await userEvent.type(box(), 'Hello{Enter}');
    await waitFor(() => expect(streams).toHaveLength(1));
    act(() => last().fail(Object.assign(new Error('Not now.'), { status: 503 })));
    await flush();
    expect(screen.getByRole('alert')).toHaveTextContent('Not now.');
    expect(box()).toHaveValue('Hello');
    await userEvent.type(box(), '{Enter}');
    await waitFor(() => expect(sent()).toHaveLength(2));
    expect(sent()[1]).toMatchObject({ agent: ASSISTANT, text: 'Hello' });
  });

  it('comes back with all its files and the reason when they are too many', async () => {
    vi.mocked(uploadAttachment).mockImplementation(async (file) => ({ attachment: { ...FILE, original_name: file.name } }) as never);
    const { container } = await visit();
    const names = Array.from({ length: 11 }, (_, i) => `${i}.pdf`);
    await userEvent.upload(container.querySelector<HTMLInputElement>('input[type=file]')!, names.map((name) => new File(['x'], name)));
    await userEvent.type(box(), 'Read these{Enter}');
    await waitFor(() => expect(streams).toHaveLength(1));
    const reason = 'You can attach at most 10 files to one message. 11 are attached.';
    act(() => last().fail(Object.assign(new Error(reason), { status: 422 })));
    await flush();
    expect(screen.getByRole('alert')).toHaveTextContent(reason);
    expect(box()).toHaveValue('Read these');
    expect(contents('new-1')).toEqual([]);
    await userEvent.click(screen.getByRole('button', { name: 'Remove 10.pdf' }));
    await userEvent.click(screen.getByRole('button', { name: 'Send' }));
    await waitFor(() => expect(sent()).toHaveLength(2));
    expect(sent()[1].files?.map((f) => f.original_name)).toEqual(names.slice(0, 10));
  });

  it('is sent again without what only the server may say about a file', async () => {
    vi.mocked(uploadAttachment).mockResolvedValue({ attachment: { ...FILE, long_document: false, unread: false } } as never);
    const { container } = await visit();
    await userEvent.upload(container.querySelector<HTMLInputElement>('input[type=file]')!, new File(['x'], 'doc.pdf'));
    await userEvent.type(box(), 'Read this{Enter}');
    await waitFor(() => expect(streams).toHaveLength(1));
    act(() => last().fail(Object.assign(new Error('Not now.'), { status: 503 })));
    await flush();
    await userEvent.click(screen.getByRole('button', { name: 'Send' }));
    await waitFor(() => expect(sent()).toHaveLength(2));
    const [file] = sent()[1].files as unknown as Record<string, unknown>[];
    expect(file).toMatchObject({ storage_path: 'p', original_name: 'doc.pdf' });
    expect(file.long_document).not.toBe(true);
    expect(file.unread).not.toBe(true);
  });

  it('stays in the box with the reason when no thread could be made', async () => {
    history.createConversation.mockRejectedValueOnce(new Error('The server cannot be reached.'));
    await visit();
    await userEvent.type(box(), 'Hello{Enter}');
    expect(await screen.findByRole('alert')).toHaveTextContent('The server cannot be reached.');
    expect(path()).toBe('/');
    expect(box()).toHaveValue('Hello');
    expect(sent()).toEqual([]);
    await userEvent.type(box(), '{Enter}');
    await waitFor(() => expect(path()).toBe('/threads/new-1'));
    expect(sent()).toHaveLength(1);
  });

  it('is sent once, and the box says that it is on its way', async () => {
    let reply!: (value: unknown) => void;
    history.createConversation.mockReturnValueOnce(new Promise((r) => { reply = r; }));
    await visit();
    await userEvent.type(box(), 'Hello{Enter}');
    expect(box()).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Sending' })).toBeDisabled();
    await act(async () => reply({ ...NEW, thread_id: null }));
    await waitFor(() => expect(sent()).toHaveLength(1));
    expect(history.createConversation).toHaveBeenCalledTimes(1);
  });
});

describe('while the assistant reads the attached files', () => {
  const READING = { type: 'doc_progress', filename: 'doc.pdf', step: 'processing', progress: 0, method: 'auto' } as never;
  const progress = () => screen.queryByText('Processing document…');

  async function reading() {
    const page = await visit();
    await userEvent.type(box(), 'Read this{Enter}');
    await waitFor(() => expect(streams).toHaveLength(1));
    act(() => {
      last().send({ type: 'thread_id', thread_id: 'thread-new' } as never);
      last().send(READING);
    });
    expect(progress()).toBeInTheDocument();
    expect(screen.getByText('doc.pdf')).toBeInTheDocument();
    return page;
  }

  it.each([
    ['the file is read', { type: 'doc_done', filename: 'doc.pdf' }],
    ['the answer begins', { type: 'chunk', content: 'It' }],
    ['the answer is there', { type: 'done', response: 'It says no.' }],
    ['it fails', { type: 'error', message: 'No.' }],
    ['it was stopped', { type: 'terminated' }],
  ])('shows which one until %s', async (_when, event) => {
    await reading();
    act(() => last().send(event as never));
    expect(progress()).not.toBeInTheDocument();
  });

  it('can be stopped', async () => {
    vi.mocked(terminateThread).mockResolvedValue({ status: 'stopping' } as never);
    await reading();
    await userEvent.click(screen.getByRole('button', { name: 'Stop' }));
    expect(terminateThread).toHaveBeenCalledWith('thread-new');
    act(() => last().send({ type: 'terminated' }));
    expect(box()).toBeEnabled();
  });

  it('can be left and opened again', async () => {
    await reading();
    await userEvent.click(screen.getByText('Go home'));
    act(() => last().send({ type: 'doc_done', filename: 'doc.pdf' } as never));
    act(() => last().send({ type: 'done', response: 'It says no.' }));
    await userEvent.click(screen.getByText('Go to the thread'));
    expect(await screen.findByText('It says no.')).toBeInTheDocument();
    expect(progress()).not.toBeInTheDocument();
  });

  it('has the text and can go on after a reload', async () => {
    const page = await reading();
    page.unmount();
    emptyPage();
    history.listConversations.mockResolvedValue([NEW]);
    await visit('/threads/new-1');
    expect(await screen.findByText('Read this')).toBeInTheDocument();
    expect(progress()).not.toBeInTheDocument();
    await userEvent.type(box(), 'And now?{Enter}');
    await waitFor(() => expect(sent()).toHaveLength(2));
    expect(sent()[1]).toMatchObject({ text: 'And now?', thread: 'thread-new' });
  });
});

describe('an older conversation behind the home page', () => {
  it('with a run at work neither blocks the box nor gets the question', async () => {
    leaveARunAtWork();
    await visit();
    expect(s()).toMatchObject({ activeConversationId: 'old', running: true });
    expect(box()).toBeEnabled();
    expect(screen.queryByRole('button', { name: /stop/i })).not.toBeInTheDocument();
    await userEvent.type(box(), 'Hello{Enter}');
    await waitFor(() => expect(sent()).toMatchObject([{ agent: ASSISTANT, text: 'Hello', thread: undefined }]));
    expect(path()).toBe('/threads/new-1');
    expect(contents('old')).toEqual([]);
    expect(contents('new-1')).toEqual(['user: Hello']);
  });

  it('that is picked up while the question is sent does not keep the new thread from opening', async () => {
    leaveARunAtWork();
    let status!: (value: never) => void;
    vi.mocked(getRunStatus).mockReturnValue(new Promise((r) => { status = r; }));
    let reply!: (value: unknown) => void;
    history.createConversation.mockReturnValueOnce(new Promise((r) => { reply = r; }));
    await visit();
    await userEvent.type(box(), 'Hello{Enter}');
    await act(async () => status({ run_id: 'run-1', status: 'running' } as never));
    expect(s().activeConversationId).toBe('old');
    await act(async () => reply({ ...NEW, thread_id: null }));
    await waitFor(() => expect(path()).toBe('/threads/new-1'));
    expect(contents('old')).toEqual([]);
  });

  it('with an open question does not get the text as its answer', async () => {
    history.listConversations.mockResolvedValue([OLD]);
    records.push({
      id: 'r1', chat_id: 'old', query: 'Write it', response: 'Send it?', order_number: 1, workflow_name: null, message_type: 'clarifier', created_at: 'x',
      metadata: { ...guardEvent({ to: 'board' }), workflow_id: 'wf' },
    } as never);
    await visit();
    await act(() => s().switchConversation('old'));
    expect(box()).toHaveAttribute('placeholder', expect.stringMatching(/ask anything, or attach a file/i));
    await userEvent.type(box(), 'Hello{Enter}');
    await waitFor(() => expect(sent()).toMatchObject([{ agent: ASSISTANT, text: 'Hello' }]));
    expect(contents('old')).toEqual(['user: Write it', expect.stringMatching(/^interrupt:/)]);
  });

  it('does not put its refused text into the box', async () => {
    await visit();
    act(() => useChatStore.setState({ activeConversationId: 'old', returned: { conversationId: 'old', text: 'An old text', attachments: [] } }));
    expect(box()).toHaveValue('');
    expect(s().returned?.text).toBe('An old text');
  });
});

describe('a position after the home page', () => {
  const selection = () => {
    const { positionMode, selectedAgentId, selectedWorkflowId, selectedJobPositionId, mode } = s();
    return { positionMode, selectedAgentId, selectedWorkflowId, selectedJobPositionId, mode };
  };

  it('has the mode and the selection that it had before', async () => {
    await visit('/position/p1');
    const before = selection();
    await userEvent.click(screen.getByText('Go home'));
    await userEvent.type(box(), 'Hello{Enter}');
    await waitFor(() => expect(sent()).toHaveLength(1));
    await userEvent.click(screen.getByText('Go to the position'));
    await flush();
    expect(selection()).toEqual(before);
    expect(before).toMatchObject({ positionMode: 'workflows', selectedAgentId: null, selectedJobPositionId: 'p1' });
  });

  it('stays open when the thread is made only then', async () => {
    let reply!: (value: unknown) => void;
    history.createConversation.mockReturnValueOnce(new Promise((r) => { reply = r; }));
    await visit();
    await userEvent.type(box(), 'Hello{Enter}');
    await userEvent.click(screen.getByText('Go to the position'));
    await act(async () => reply({ ...NEW, thread_id: null }));
    await waitFor(() => expect(sent()).toMatchObject([{ agent: ASSISTANT, text: 'Hello' }]));
    expect(path()).toBe('/position/p1');
    expect(s().activeConversationId).toBeNull();
  });
});

describe('the switch on the home page', () => {
  const choice = (name: string) => screen.getByRole('radio', { name });

  it('begins with the assistant on each visit, and works with the keyboard', async () => {
    await visit();
    expect(screen.getByRole('radiogroup', { name: 'Who answers' })).toBeInTheDocument();
    expect(choice('General tasks')).toBeChecked();
    choice('General tasks').focus();
    await userEvent.keyboard('{ArrowRight}');
    expect(choice('Complex tasks')).toBeChecked();
    expect(box()).toHaveAttribute('placeholder', expect.stringMatching(/plan and execute/));
    await userEvent.click(screen.getByText('Go to the position'));
    await userEvent.click(screen.getByText('Go home'));
    expect(choice('General tasks')).toBeChecked();
  });

  it('sends a text to the Deep Agent, whose plan takes the page', async () => {
    vi.mocked(createDeepAgentConversation).mockResolvedValue({ id: 'A' } as never);
    vi.mocked(streamDeepAgentPlan).mockReturnValue(new AbortController());
    await visit();
    await userEvent.click(choice('Complex tasks'));
    await userEvent.type(box(), 'Plan it{Enter}');
    await waitFor(() => expect(streamDeepAgentPlan).toHaveBeenCalled());
    expect(vi.mocked(streamDeepAgentPlan).mock.calls[0][0]).toBe('Plan it');
    expect(screen.queryByRole('radiogroup')).not.toBeInTheDocument();
    expect(sent()).toEqual([]);
    expect(history.createConversation).not.toHaveBeenCalled();
  });

  it('keeps what was typed for the assistant', async () => {
    await visit();
    await userEvent.type(box(), 'Half a question');
    await userEvent.click(choice('Complex tasks'));
    expect(box()).toHaveValue('');
    await userEvent.click(choice('General tasks'));
    expect(box()).toHaveValue('Half a question');
  });
});

describe('the button "New thread"', () => {
  const press = () => userEvent.click(screen.getByRole('button', { name: 'New thread' }));
  const SAID = { id: 'm1', role: 'user', content: 'Plan it', messageType: 'message', timestamp: 'x' } as const;
  const plan = (planStatus: string, more = {}) =>
    act(() => useDeepAgentStore.setState({ conversationId: 'A', planStatus, messages: [SAID], ...more } as never));
  const expectReadyBox = () => {
    expect(path()).toBe('/');
    expect(screen.getByRole('radio', { name: 'General tasks' })).toBeChecked();
    expect(box()).toHaveFocus();
    expect(box()).toHaveValue('');
  };

  it('is above the list, and opens the box of the assistant, ready to type', async () => {
    await visit('/threads');
    await press();
    expectReadyBox();
  });

  it('is in an open plan', async () => {
    vi.mocked(listThreads).mockResolvedValueOnce({ threads: [{ id: 'A', kind: 'deep_agent', title: 'A', conversation_type: 'deep_agent' }], total: 1, has_more: false } as never);
    vi.mocked(getDeepAgentConversation).mockResolvedValue({ id: 'A', title: 'A', status: 'completed', messages: [] } as never);
    await visit('/threads/A');
    expect(screen.getByRole('button', { name: 'Back to the threads' })).toBeInTheDocument();
    await press();
    expectReadyBox();
  });

  it('leaves the run of an open thread at work, which can be opened again', async () => {
    await visit();
    await userEvent.type(box(), 'Hello{Enter}');
    await waitFor(() => expect(streams).toHaveLength(1));
    await press();
    expectReadyBox();
    expect(last().controller.signal.aborted).toBe(false);
    act(() => last().send({ type: 'done', response: 'Hi Ann.' }));
    await userEvent.click(screen.getByText('Go to the thread'));
    expect(await screen.findByText('Hi Ann.')).toBeInTheDocument();
    expect(contents('new-1')).toEqual(['user: Hello', 'assistant: Hi Ann.']);
  });

  it.each(['done', 'stopped', 'left', 'error'])('takes a plan from the screen that is over for the person: %s', async (status) => {
    await visit('/threads');
    plan(status);
    await press();
    expectReadyBox();
    expect(useDeepAgentStore.getState()).toMatchObject({ planStatus: 'idle', conversationId: null });
    expect(terminateDeepAgentRun).not.toHaveBeenCalled();
  });

  it.each([
    'planning', 'awaiting_approval', 'awaiting_clarification', 'awaiting_step_clarification', 'executing', 'unknown',
  ])('shows the box and leaves a plan as it is that is not over: %s', async (status) => {
    const controller = new AbortController();
    await visit('/threads');
    plan(status, { runId: 'run-A', controller });
    const before = useDeepAgentStore.getState();
    await press();
    expectReadyBox();
    expect(useDeepAgentStore.getState()).toEqual(before);
    expect(controller.signal.aborted).toBe(false);

    // A text for the Deep Agent would go into that plan, so there is the way to it instead.
    await userEvent.type(box(), 'Half a question');
    await userEvent.click(screen.getByRole('radio', { name: 'Complex tasks' }));
    expect(screen.queryByRole('textbox')).not.toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Open the plan' })).toHaveAttribute('href', '/deep-agent/A');
    await userEvent.click(screen.getByRole('radio', { name: 'General tasks' }));
    await userEvent.type(box(), '{Enter}');
    await waitFor(() => expect(sent()).toMatchObject([{ agent: ASSISTANT, text: 'Half a question' }]));
    expect(useDeepAgentStore.getState()).toEqual(before);
  });

  it('lets a new plan take the page', async () => {
    vi.mocked(createDeepAgentConversation).mockResolvedValue({ id: 'B' } as never);
    vi.mocked(streamDeepAgentPlan).mockReturnValue(new AbortController());
    await visit('/threads');
    plan('done');
    await press();
    await userEvent.click(screen.getByRole('radio', { name: 'Complex tasks' }));
    await userEvent.type(box(), 'Another{Enter}');
    await waitFor(() => expect(screen.queryByRole('radiogroup')).not.toBeInTheDocument());
    expect(useDeepAgentStore.getState().conversationId).toBe('B');
  });

  it('shows why a new plan could not be made', async () => {
    vi.mocked(createDeepAgentConversation).mockRejectedValue(new Error('No.'));
    await visit('/threads');
    await press();
    await userEvent.click(screen.getByRole('radio', { name: 'Complex tasks' }));
    await userEvent.type(box(), 'Another{Enter}');
    expect(await screen.findByRole('alert')).toHaveTextContent('Failed to create conversation');
  });

  it('does not change other visits: no focus, and a plan takes the page', async () => {
    await visit();
    expect(box()).not.toHaveFocus();
    plan('awaiting_approval');
    expect(screen.queryByRole('radiogroup')).not.toBeInTheDocument();
  });
});
