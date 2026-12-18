import { act, fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import '@testing-library/jest-dom';
import { streamAgentChat } from '../api/agents';
import { getRunStatus, startRun, subscribeRunEvents } from '../api/runs';
import ChatView from '../components/chat/ChatView';
import { useChatStore } from '../stores/chatStore';
import type { SSEEvent } from '../types/execution';
import { AGENT_CONVERSATION, CONVERSATION, emptyPage, openPage } from './chatPage';
import { forget, history, last, open, records, streams } from './chatServer';

vi.mock('../api/history', async () => (await import('./chatServer')).history);
vi.mock('../api/chat', () => ({
  uploadAttachment: vi.fn(), terminateThread: vi.fn(), matchWorkflowRoute: vi.fn(), generateChatTitle: vi.fn().mockResolvedValue('Title'),
}));
vi.mock('../api/observability', () => ({ fetchWorkflowAvgDuration: vi.fn().mockResolvedValue({}) }));
vi.mock('../api/evaluations', () => ({ pollEvaluation: vi.fn().mockResolvedValue(null) }));
vi.mock('../api/approvals', () => ({ listApprovals: vi.fn().mockResolvedValue({ to_give: [], to_receive: [], done: [] }) }));
vi.mock('../api/runs', () => ({
  startRun: vi.fn(), resumeRun: vi.fn(), getRunStatus: vi.fn(), terminateRun: vi.fn(), subscribeRunEvents: vi.fn(), followRun: vi.fn(),
}));
vi.mock('../api/agents', () => ({ streamAgentChat: vi.fn(), resumeAgentChat: vi.fn() }));

const s = () => useChatStore.getState();
const OTHER = { ...AGENT_CONVERSATION, id: 'c2', threadId: 'thread-2' };
const status = (label: string, node?: string): SSEEvent => ({ type: 'status', phase: 'tool', label, node });
const send = (...events: unknown[]) => {
  act(() => events.forEach((e) => last().send(e as SSEEvent)));
  act(() => vi.advanceTimersByTime(0));
};
const pass = (ms: number) => act(() => vi.advanceTimersByTime(ms));
const plan = (states: string, node?: string): SSEEvent => ({
  type: 'plan_progress', node,
  steps: [...states].map((c, i) => ({
    title: `Step no. ${i + 1}`, status: ({ d: 'done', a: 'active', f: 'failed', '.': 'pending' } as const)[c as 'd'],
  })),
});
const rows = () => screen.getAllByRole('listitem').map((row) => row.textContent);
const line = () => screen.getByTestId('run-status');

const tool = { type: 'tool_call', name: 'web_search' };
const done = { type: 'done', response: 'The answer.' };
const times = (n: number, event: unknown) => Array.from({ length: n }, () => event);

/** A request is at work in the conversation on the screen. From now on the test turns the clock. */
async function working(conversation = AGENT_CONVERSATION, ...others: typeof OTHER[]) {
  await openPage(conversation, ...others);
  await s().sendMessage('Look it up');
  vi.useFakeTimers();
  render(<MemoryRouter><ChatView /></MemoryRouter>);
}

beforeEach(() => {
  vi.clearAllMocks();
  forget();
  emptyPage();
  Element.prototype.scrollIntoView = vi.fn();
  vi.mocked(subscribeRunEvents).mockImplementation((id, e, f, d) => open(id, e as never, f, d));
  vi.mocked(streamAgentChat).mockImplementation((_a, _m, e, f, d) => open('agent', e as never, f, d));
  vi.mocked(startRun).mockResolvedValue({ run_id: 'run-1', thread_id: 'thread-1', status: 'queued' });
});
afterEach(() => { vi.useRealTimers(); });

describe('what happens now', () => {
  it('is Thinking until the server says more, then only the newest action', async () => {
    await working();
    expect(line()).toHaveTextContent('Thinking…');
    pass(1000);
    send(status('Searching the news'));
    expect(line()).toHaveTextContent(/^Searching the news$/);
  });

  it('stays for a second, and what came in between is left out', async () => {
    await working();
    pass(1000);
    send(status('First'));
    pass(300);
    send(status('Second'));
    pass(300);
    send(status('Third'));
    pass(399);
    expect(line()).toHaveTextContent('First');
    pass(1);
    expect(line()).toHaveTextContent('Third');
    pass(5000);
    expect(line()).toHaveTextContent('Third');
  });

  it('is announced politely, without the timer', async () => {
    await working();
    expect(line()).toHaveAttribute('role', 'status');
    pass(65_000);
    expect(screen.getByText('1:05')).toBeInTheDocument();
    expect(line()).not.toHaveTextContent('1:05');
  });

  it('is of the conversation on the screen, and is there again on the way back', async () => {
    await working(AGENT_CONVERSATION, OTHER);
    const first = last();
    pass(1000);
    send(status('Searching the news'));
    await act(() => s().switchConversation('c2'));
    expect(screen.queryByTestId('run-status')).toBeNull();
    useChatStore.setState({ positionMode: 'agents', selectedAgentId: 'a1' });
    await act(() => s().sendMessage('Hi'));
    expect(line()).toHaveTextContent('Thinking…');
    act(() => first.send(status('Reading web pages')));
    pass(2000);
    expect(line()).toHaveTextContent('Thinking…');
    await act(() => s().switchConversation('c1'));
    expect(line()).toHaveTextContent('Reading web pages');
    expect(streams).toHaveLength(2);
  });

  it('is the name of the agent with a server that says nothing about it', async () => {
    await working(CONVERSATION);
    pass(1000);
    send({ type: 'chunk', node: 'writer', content: 'x' });
    expect(line()).toHaveTextContent('writer reasoning');
    expect(screen.getByText('Processing with Writer...')).toBeInTheDocument();
  });

  it.each([
    { type: 'status' }, { type: 'status', label: 7 }, { type: 'status', label: '', node: {} },
    { type: 'plan_progress' }, { type: 'plan_progress', steps: 'x' }, { type: 'plan_progress', steps: [null, 3, {}, { title: 4 }] },
    { type: 'something_new' },
  ])('is not changed by %j', async (event) => {
    await working();
    pass(1000);
    send(event);
    expect(line()).toHaveTextContent('Thinking…');
    expect(screen.queryByRole('button', { name: /steps/ })).toBeNull();
    send({ type: 'status', phase: 'unheard_of', label: 'Doing it' });
    expect(line()).toHaveTextContent('Doing it');
  });
});

describe('the plan', () => {
  it('is counted, with the step that is at work', async () => {
    await working();
    send(plan('ddddddda..'));
    expect(screen.getByText('Step 8 of 10')).toBeInTheDocument();
    expect(rows()).toEqual(['7 steps done', 'Step no. 8', '2 steps left']);
    send(plan('ddddddddda'));
    expect(screen.getByText('Step 10 of 10')).toBeInTheDocument();
    expect(rows()).toEqual(['9 steps done', 'Step no. 10']);
  });

  it('opens whole, follows the run while it is open, and closes again', async () => {
    await working();
    send(plan('da.'));
    const button = screen.getByRole('button', { name: 'Show all steps' });
    expect(button).toHaveAttribute('aria-expanded', 'false');
    fireEvent.click(button);
    expect(button).toHaveAttribute('aria-expanded', 'true');
    expect(rows()).toEqual(['Step no. 1 (done)', 'Step no. 2 (at work)', 'Step no. 3 (not begun)']);
    send(plan('dda'));
    expect(rows()[1]).toBe('Step no. 2 (done)');
    fireEvent.click(screen.getByRole('button', { name: 'Show fewer steps' }));
    expect(rows()).toEqual(['2 steps done', 'Step no. 3']);
  });

  it('says in words which step failed, also while it is closed', async () => {
    await working();
    send(plan('dfa.'));
    expect(rows()).toEqual(['1 step done', '1 step failed', 'Step no. 3', '1 step left']);
    expect(screen.getByText('Step 3 of 4')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Show all steps' }));
    expect(rows()[1]).toBe('Step no. 2 (failed)');
  });

  it('is of the agent that reported last, with its name once there are two', async () => {
    await working(CONVERSATION);
    send(plan('a..', 'Researcher'));
    expect(screen.queryByText('Researcher')).toBeNull();
    send(plan('da', 'Writer'));
    expect(screen.getByText('Writer')).toBeInTheDocument();
    expect(screen.getByText('Step 2 of 2')).toBeInTheDocument();
    send(plan('da.', 'Researcher'));
    expect(screen.getByText('Researcher')).toBeInTheDocument();
    expect(screen.queryByText('Writer')).toBeNull();
    expect(screen.getByText('Step 2 of 3')).toBeInTheDocument();
  });

  it('takes the place of the estimate and the list of agents', async () => {
    await working(CONVERSATION);
    act(() => useChatStore.setState({ expectedDuration: 60_000 }));
    send({ type: 'chunk', node: 'researcher', content: 'x' }, { type: 'chunk', node: 'writer', content: 'x' }, status('Writing'));
    expect(screen.getByText('est. 1m')).toBeInTheDocument();
    expect(screen.getByText('Processing with Writer...')).toBeInTheDocument();
    send(plan('a.', 'writer'));
    expect(screen.queryByText('est. 1m')).toBeNull();
    expect(screen.queryByText('Processing with Writer...')).toBeNull();
  });
});

it('a single agent is not listed below what it does', async () => {
  await working(CONVERSATION);
  send({ type: 'chunk', node: 'writer', content: 'x' }, status('Writing the answer', 'writer'));
  expect(screen.queryByText('Processing with Writer...')).toBeNull();
});

it('a file that is read says so once, without "Thinking…" beside it', async () => {
  await working();
  send({ type: 'doc_progress', filename: 'a.pdf', step: 'reading_pages', progress: 0.5 });
  expect(screen.getByText('Reading pages…')).toBeInTheDocument();
  expect(screen.queryByText('Thinking…')).toBeNull();
  send(status('Searching the news'));
  pass(1000);
  expect(screen.queryByText('Reading pages…')).toBeNull();
  expect(line()).toHaveTextContent('Searching the news');
});

describe('files that are read at the same time', () => {
  const read = (index: number | undefined, filename: string) =>
    ({ type: 'doc_progress', index, filename, step: 'processing', progress: 0, method: 'auto' });
  const isRead = (index: number | undefined, filename: string) => ({ type: 'doc_done', index, filename });

  it.each([
    ['their place in the message, also with the same name', [[0, 'a.jpg'], [1, 'a.jpg'], [2, 'c.jpg']]],
    ['their names, from an older server', [[undefined, 'a.jpg'], [undefined, 'b.jpg'], [undefined, 'c.jpg']]],
  ] as [string, [number | undefined, string][]][])('are counted in one line by %s', async (_how, files) => {
    await working();
    pass(1000);
    send(...files.map((file) => read(...file)));
    expect(line()).toHaveTextContent(/^Reading 3 files…$/);
    expect(screen.queryByText('Processing document…')).toBeNull();
    pass(1000);
    send(isRead(...files[1]));
    expect(line()).toHaveTextContent(/^Reading 2 files…$/);
    pass(1000);
    send(isRead(...files[0]));
    // The last one is shown as a single file is.
    expect(screen.getByText('c.jpg')).toBeInTheDocument();
    expect(screen.getByText('Processing document…')).toBeInTheDocument();
    expect(screen.queryByTestId('run-status')).toBeNull();
    send(isRead(...files[2]));
    pass(1000);
    expect(screen.queryByText('Processing document…')).toBeNull();
    expect(line()).toHaveTextContent('Thinking…');
  });

  it.each([
    ['a stop', { type: 'terminated' }],
    ['an error', { type: 'error', message: 'No.' }],
  ])('are not there any more after %s, nor in the next message', async (_what, event) => {
    await working();
    send(read(0, 'a.jpg'), read(1, 'b.jpg'), event);
    expect(screen.queryByTestId('running-dialog')).toBeNull();
    await act(() => s().sendMessage('Again'));
    expect(line()).toHaveTextContent('Thinking…');
    send(read(2, 'c.jpg'));
    expect(screen.getByText('c.jpg')).toBeInTheDocument();
  });
});

describe('when the answer comes', () => {
  it('it all folds into one line at the answer, which is there again after a reload', async () => {
    await working();
    send(...times(14, tool), plan('ddddddddda'));
    pass(520_000);
    send(done);
    expect(screen.getByText('10 steps · 14 tools · 8:40')).toBeInTheDocument();
    expect(screen.queryByTestId('running-dialog')).toBeNull();
    expect(screen.queryByText(/Completed in/)).toBeNull();
    vi.useRealTimers();
    await act(async () => {});
    expect(records).toHaveLength(1);
    await act(() => openPage(AGENT_CONVERSATION));
    expect(screen.getByText('10 steps · 14 tools · 8:40')).toBeInTheDocument();
  });

  it.each([
    ['1 tool · 0:05', [tool]],
    ['1 step · 0:05', [plan('d')]],
    ['2 of 4 steps · 1 failed · 0:05', [plan('ddf.')]],
    ['5 steps · 2 tools · 0:05', [plan('dd', 'Researcher'), tool, plan('dda', 'Writer'), tool]],
  ])('the line leaves out what is not known: %s', async (text, events) => {
    await working();
    send(...events);
    pass(5000);
    send(done);
    expect(screen.getByText(text)).toBeInTheDocument();
  });

  it('there is no line without a plan and without tools', async () => {
    await working();
    send(status('Writing the answer'));
    pass(5000);
    send(done);
    expect(screen.getByText('The answer.')).toBeInTheDocument();
    expect(screen.queryByText(/0:05/)).toBeNull();
  });
});

describe('after a reload', () => {
  async function reloaded() {
    await openPage(CONVERSATION);
    await s().sendMessage('Look it up');
    emptyPage();
    history.listConversations.mockResolvedValueOnce([
      { id: 'c1', title: 'Memo', mode: 'manual', workflow_id: 'wf', thread_id: 'thread-1', created_at: 'x' },
    ]);
    vi.mocked(getRunStatus).mockResolvedValue({ run_id: 'run-1', status: 'running', last_event_id: '90-0' });
    await s().hydrate();
    vi.useFakeTimers();
    render(<MemoryRouter><ChatView /></MemoryRouter>);
  }

  it('counts each file once when its events come again', async () => {
    await reloaded();
    const read = (index: number) => ({ type: 'doc_progress', index, filename: 'a.jpg' });
    send(read(0), read(1), read(0), read(1));
    pass(1000);
    expect(line()).toHaveTextContent(/^Reading 2 files…$/);
    send({ type: 'doc_done', index: 0, filename: 'a.jpg' }, { type: 'doc_done', index: 1, filename: 'a.jpg' });
    pass(1000);
    expect(line()).toHaveTextContent('Thinking…');
  });

  it('reads the run from its first event, shows only the newest state, and counts all tools', async () => {
    await reloaded();
    expect(vi.mocked(subscribeRunEvents).mock.lastCall![4]).toBeUndefined();
    send(status('One'), tool, plan('a..'), status('Two'), tool, plan('da.'), status('Three'));
    expect(screen.getByText('Step 2 of 3')).toBeInTheDocument();
    const seen = new Set<string | null>();
    for (let i = 0; i < 40; i++) { seen.add(line().textContent); pass(100); }
    expect([...seen]).toEqual(['Thinking…', 'Three']);
    send(done);
    expect(screen.getByText(/^2 of 3 steps · 2 tools/)).toBeInTheDocument();
  });
});
