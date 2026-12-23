import { useState } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen } from '@testing-library/react';
import { AxiosError, type AxiosAdapter } from 'axios';
import { MemoryRouter } from 'react-router-dom';
import AgentChatPanel from '../components/agents/AgentChatPanel';
import AgentChatSidebar from '../components/agents/AgentChatSidebar';
import AgentPlannerChatPanel from '../components/agents/AgentPlannerChatPanel';
import ExecuteModal from '../components/modals/ExecuteModal';
import UnsentStops from '../components/shared/UnsentStops';
import apiClient from '../api/client';
import { approvalRow, guardEvent, RUN_OF_ROW } from './approvalRow';
import { plannerEvent } from './plannerRun';
import { answers } from './runAnswers';

// The real requests and streams of the app, against a server that keeps the runs, and a network that can go.

type Event = { type: string; [key: string]: unknown };
type Reader = { runId: string; controller: ReadableStreamDefaultController<Uint8Array> };

const READING: Event = { type: 'status', label: 'Reading web pages' };
const DONE: Event = { type: 'done', response: 'The memo.' };
const HOURS = 3 * 3_600_000;

/** The events of each run, by its id. Emptied when the server has let them go. */
const events = new Map<string, string[]>();
const readers = new Set<Reader>();
/** Each request that arrived. */
const arrived: { what: string; body?: Record<string, unknown> }[] = [];
/** Each time the events were asked for, also without a network: after which event. */
const asked: (string | undefined)[] = [];
let saved: { id: string; role: string; content: string; metadata?: object }[];
/** What the history of the thread says beside its messages. */
let state: { running_run_id?: string | null; open_question?: object | null; tool_selection?: object | null };
/** The runs by the id of the request that asked for them. Null: withdrawn. */
const requests = new Map<string, string | null>();
/** The latest run of the dialog of the workflow, beside what the server fills in. */
let latest: Record<string, unknown> | null;
let approvals: object;
let isOnline: boolean;
/** What fails has begun its run all the same. */
let isBegun: boolean;
/** The runs are of the planner. */
let isPlanner: boolean;
/** Holds the reply to the next request for a run until it is called. */
let hold: Promise<void> | null;
/** The next request for a run is lost on its way there, or its reply on the way back. */
let loses: 'request' | 'reply' | null;
let refuses: { status: number; data: object } | null;

const posts = () => arrived.filter(({ what }) => /start|resume/.test(what));
const stops = () => arrived.filter(({ what }) => /terminate/.test(what)).map(({ what }) => what);
const push = ({ controller }: Reader, line: string) => controller.enqueue(new TextEncoder().encode(line));
const pass = (ms = 0) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });

/** Something happens on the server, whoever is connected. */
async function happens(event: Event, runId = 'run-1') {
  const list = events.get(runId) ?? [];
  events.set(runId, list);
  list.push(`id: ${list.length + 1}-0\ndata: ${JSON.stringify(event)}\n\n`);
  readers.forEach((reader) => reader.runId === runId && push(reader, list[list.length - 1]));
  await pass();
}

/** The connection breaks. The browser may not know that it is offline. */
function cutNow(knows = true) {
  isOnline = false;
  vi.spyOn(navigator, 'onLine', 'get').mockReturnValue(!knows);
  readers.forEach(({ controller }) => controller.error(new TypeError('network')));
  readers.clear();
}

async function cut(knows?: boolean) {
  cutNow(knows);
  await pass();
}

async function back(tells: 'online' | 'visible' | 'nothing' = 'online') {
  isOnline = true;
  vi.spyOn(navigator, 'onLine', 'get').mockReturnValue(true);
  if (tells === 'online') window.dispatchEvent(new Event('online'));
  if (tells === 'visible') document.dispatchEvent(new Event('visibilitychange'));
  await pass();
}

const server: AxiosAdapter = async (config) => {
  const reply = (data: unknown) => ({ data, status: 200, statusText: 'OK', headers: {}, config });
  const path = config.url!;
  if (!isOnline) throw new AxiosError('Network Error', 'ERR_NETWORK', config);
  arrived.push({ what: `${config.method} ${path}`, body: config.data ? JSON.parse(config.data) : undefined });
  const withdrawn = path.match(/^\/runs\/requests\/([\w-]+)\/withdraw$/)?.[1];
  if (withdrawn) {
    if (!requests.has(withdrawn)) requests.set(withdrawn, null);
    const runId = requests.get(withdrawn);
    const { nothing_began, had_begun } = answers.withdraw;
    if (!runId) return reply(nothing_began);
    return reply({ ...had_begun, run_id: runId, ...(isPlanner ? { thread_id: null, conversation_id: 'thread-1' } : {}) });
  }
  if (/\/(start|resume)$/.test(path)) {
    if (refuses) {
      if (isBegun) {
        events.set('run-1', []);
        requests.set(JSON.parse(config.data).request_id, 'run-1');
      }
      throw new AxiosError('refused', undefined, config, null, { ...refuses, statusText: '', headers: {}, config });
    }
    const loss = loses;
    loses = null;
    if (loss) cutNow();
    if (loss === 'request') throw new AxiosError('Network Error', 'ERR_NETWORK', config);
    const runId = `run-${posts().length}`;
    events.set(runId, []);
    requests.set(JSON.parse(config.data).request_id, runId);
    isPlanner = path.includes('/planner/');
    await hold;
    if (loss) throw new AxiosError('Network Error', 'ERR_NETWORK', config);
    return reply(isPlanner
      ? { ...answers.agent_planner.start, run_id: runId, conversation_id: 'thread-1' }
      : { ...answers.start.without_a_conversation, run_id: runId });
  }
  const runId = path.match(/^\/runs\/([\w-]+)\/status$/)?.[1];
  if (runId) return reply({ ...answers.run_status[events.get(runId)?.length ? 'running' : 'queued'], run_id: runId });
  if (path.endsWith('/my-latest-run')) {
    const { running, waiting, over } = answers.my_latest_run;
    const run = latest?.is_running ? running : latest?.is_waiting ? waiting : over;
    return reply(latest && { ...run, message: 'Write it', response: null, ...latest });
  }
  if (path.startsWith('/approvals')) return reply(approvals);
  if (path.endsWith('/terminate')) return reply({ terminated: true, outcome: 'not_yet', message: 'Stopping.' });
  if (path.endsWith('/threads')) {
    return reply({ threads: [{ thread_id: 'thread-1', last_message: 'Write it', last_role: 'user', ...state }] });
  }
  return reply({ thread_id: 'thread-1', messages: structuredClone(saved), response: 'The memo.', ...state });
};

const adapter = apiClient.defaults.adapter;

beforeEach(() => {
  vi.useFakeTimers();
  events.clear();
  readers.clear();
  arrived.length = 0;
  asked.length = 0;
  saved = [{ id: 'm1', role: 'user', content: 'Write it' }];
  approvals = { to_give: [], to_receive: [approvalRow()], done: [] };
  latest = null;
  isPlanner = false;
  isBegun = false;
  isOnline = true;
  hold = null;
  loses = null;
  refuses = null;
  state = {};
  requests.clear();
  apiClient.defaults.adapter = server;
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (url, init) => {
    const runId = String(url).match(/\/runs\/([\w-]+)\/events/)![1];
    const after = (init!.headers as Record<string, string>)['Last-Event-ID'];
    asked.push(after);
    if (!isOnline) throw new TypeError('Failed to fetch');
    return new Response(new ReadableStream<Uint8Array>({
      start(controller) {
        const reader = { runId, controller };
        // A run whose events are gone says nothing at all.
        (events.get(runId) ?? []).slice(parseInt(after ?? '0', 10)).forEach((line) => push(reader, line));
        readers.add(reader);
        init!.signal!.addEventListener('abort', () => {
          if (readers.delete(reader)) controller.error(new DOMException('Aborted', 'AbortError'));
        });
      },
    }));
  });
});

afterEach(() => {
  apiClient.defaults.adapter = adapter;
  vi.restoreAllMocks();
  vi.useRealTimers();
});

/** Like the page of an agent: it selects the thread that the chat reports. */
function Page() {
  const [selected, select] = useState<string | null>(null);
  return (
    <>
      <button onClick={() => select('thread-other')}>other</button>
      <button onClick={() => select('thread-1')}>first</button>
      <output>{selected ?? 'new'}</output>
      <UnsentStops />
      <AgentChatPanel agentId="a1" selectedThreadId={selected} onThreadChange={select} />
    </>
  );
}

const AGENT = { page: <Page />, box: 'Message', send: 'Send', keeps: 'The agent keeps working on the server.' };
const WORKFLOW = {
  page: <ExecuteModal open workflowId="wf" onClose={vi.fn()} />, box: 'Message', send: 'Run',
  keeps: 'The workflow keeps running on the server.',
};
type Screen = typeof AGENT;
const CHECKING = /Checking whether your message has arrived/;
const BOTH: [string, Screen][] = [['an agent', AGENT], ['a workflow', WORKFLOW]];

const press = async (name: string) => {
  fireEvent.click(screen.getByRole('button', { name }));
  await pass();
};

async function send({ page, box, send: button }: Screen = AGENT) {
  const view = render(<MemoryRouter>{page}</MemoryRouter>);
  await pass();
  fireEvent.change(screen.getByLabelText(box), { target: { value: 'Write it' } });
  await press(button);
  return view;
}

async function atWork(where: Screen = AGENT) {
  const view = await send(where);
  await happens({ type: 'thread_id', thread_id: 'thread-1' });
  await happens(READING);
  return view;
}

describe.each(BOTH)('the connection to the run of %s is lost', (_what, where) => {
  const OFFLINE = `You are offline. ${where.keeps}`;

  it('and is back: one quiet line, and on from the last event', async () => {
    await atWork(where);
    await cut();
    expect(screen.getByText(OFFLINE).closest('[role="status"]')).toHaveAttribute('aria-live', 'polite');
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Stop' })).toBeEnabled();

    await happens({ type: 'chunk', content: 'Half', node: 'agent' });
    await back();
    expect(asked).toEqual([undefined, '2-0']);
    expect(screen.queryByText(OFFLINE)).not.toBeInTheDocument();
    expect(screen.getByText('Half')).toBeInTheDocument();
    await happens(DONE);
    expect(screen.getByText('The memo.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Stop' })).not.toBeInTheDocument();
    expect(posts()).toHaveLength(1);
  });

  it('and the browser does not know that it is offline', async () => {
    await atWork(where);
    await cut(false);
    expect(screen.getByText(`Reconnecting… ${where.keeps}`)).toBeInTheDocument();
  });

  it('for hours, which is much longer than five attempts', async () => {
    await atWork(where);
    await cut();
    await pass(HOURS);
    expect(asked.length).toBeGreaterThan(100);
    expect(screen.getByText(OFFLINE)).toBeInTheDocument();
    await happens(DONE);
    await back('nothing');
    await pass(30_000);
    expect(screen.getByText('The memo.')).toBeInTheDocument();
    expect(posts()).toHaveLength(1);
  });

  it.each(['online', 'visible'] as const)('and is opened at once when the page is %s', async (tells) => {
    await atWork(where);
    await cut();
    await pass(600_000);
    const before = asked.length;
    await back(tells);
    expect(asked).toHaveLength(before + 1);
    expect(screen.queryByText(OFFLINE)).not.toBeInTheDocument();
  });

  it('while the run ends, and its events are gone: what is saved is shown', async () => {
    await atWork(where);
    await cut();
    saved.push({ id: 'm2', role: 'assistant', content: 'The memo.' });
    latest = { response: 'The memo.' };
    events.set('run-1', []);
    await back();
    expect(screen.getByText('The memo.')).toBeInTheDocument();
    expect(screen.getByText(/can no longer be followed here/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Stop' })).not.toBeInTheDocument();
    expect(readers.size).toBe(0);
    expect(posts()).toHaveLength(1);
  });

  it('before its first event, for longer than the events are kept', async () => {
    await send(where);
    await cut();
    await pass(HOURS);
    await back();
    expect(screen.getByText(/can no longer be followed here/)).toBeInTheDocument();
  });

  it('while it waits in the queue: it is not called over', async () => {
    await send(where);
    await cut();
    await back();
    expect(screen.queryByText(/can no longer be followed here/)).not.toBeInTheDocument();
    await happens(DONE);
    expect(screen.getByText('The memo.')).toBeInTheDocument();
  });

  it('and Stop ends the run when it is back', async () => {
    await atWork(where);
    await cut();
    await back();
    await press('Stop');
    expect(stops()).toEqual(['post /runs/run-1/terminate']);
    await happens({ type: 'terminated', message: 'This was stopped.' });
    expect(screen.getByText('This was stopped.')).toBeInTheDocument();
  });

  it.each([[false], [true]])('and Stop is pressed then: it says that the work may go on, and sends the stop later, also after closing: %s', async (closes) => {
    const { unmount } = await atWork(where);
    await cut();
    await press('Stop');
    await pass(2_000);
    expect(screen.getByText(/has not confirmed your stop yet, so the work may still go on/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Stopping...' })).toBeDisabled();
    if (closes) unmount();
    await back();
    expect(stops()).toEqual(['post /runs/run-1/terminate']);
    expect(screen.queryByText(/has not confirmed your stop/)).not.toBeInTheDocument();
    await pass(HOURS);
    expect(stops()).toHaveLength(1);
  });

  it('while it asks: the question is there, and its answer is followed', async () => {
    await atWork(where);
    await cut();
    await happens({ ...guardEvent({ to: 'board' }), type: 'interrupt', notification_channel: 'chat' });
    await back();
    await press('Approve');
    expect(posts()).toHaveLength(2);
    expect(posts()[1].body).toMatchObject({ interrupt_id: 'i1' });
    await cut();
    await happens(DONE, 'run-2');
    await back();
    expect(screen.getByText('The memo.')).toBeInTheDocument();
    expect(posts()).toHaveLength(2);
  });

  it('after the answer of a reviewer', async () => {
    await atWork(where);
    const question = { ...guardEvent({ to: 'board' }), notification_channel: 'approvals_page', resume_run_id: RUN_OF_ROW };
    await happens({ ...question, type: 'interrupt' });
    expect(screen.getByText(/You can close this page/)).toBeInTheDocument();
    await happens(READING, RUN_OF_ROW);
    await cut();
    expect(screen.getByText(OFFLINE)).toBeInTheDocument();
    events.set(RUN_OF_ROW, []);
    await back();
    expect(screen.getByText(/can no longer be followed here/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Stop' })).not.toBeInTheDocument();
  });

  it('says that it waits for a free place, but only while it does', async () => {
    const WAITS = 'Waiting for a free place…';
    // The status of an agent stays for a moment before the next one.
    const long = async () => { await pass(3_000); await pass(1_000); };
    await send(where);
    expect(screen.queryByText(WAITS)).not.toBeInTheDocument();
    await long();
    expect(screen.getByText(WAITS)).toBeInTheDocument();
    await cut();
    await long();
    expect(screen.queryByText(WAITS)).not.toBeInTheDocument();
    await back();
    await long();
    expect(screen.getByText(WAITS)).toBeInTheDocument();
    await happens({ type: 'thread_id', thread_id: 'thread-1' });
    await long();
    expect(screen.queryByText(WAITS)).not.toBeInTheDocument();
  });

  it('when the page is closed: the reading ends, the run does not', async () => {
    const { unmount } = await atWork(where);
    unmount();
    expect(readers.size).toBe(0);
    await pass(HOURS);
    expect(asked).toHaveLength(1);
    expect(stops()).toEqual([]);
  });

  it('when the page is closed before the run has an id: it is neither followed nor stopped', async () => {
    let reply!: () => void;
    hold = new Promise((r) => { reply = r; });
    const { unmount } = await send(where);
    unmount();
    reply();
    await pass();
    expect(asked).toEqual([]);
    expect(stops()).toEqual([]);
  });

  it('with the reply to the request: the run is followed, and nothing is sent again', async () => {
    loses = 'reply';
    await send(where);
    expect(screen.getByText(CHECKING).closest('[role="status"]')).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    await pass(HOURS);
    await back();
    expect(screen.queryByText(CHECKING)).not.toBeInTheDocument();
    await happens(DONE);
    expect(screen.getByText('The memo.')).toBeInTheDocument();
    expect(posts()).toHaveLength(1);
  });

  it('with the request: it never starts, and the text is there to be sent', async () => {
    loses = 'request';
    await send(where);
    await back();
    expect([...requests.values()]).toEqual([null]);
    expect(screen.getByRole('alert')).toHaveTextContent(/nothing was started/);
    expect(screen.getByLabelText(where.box)).toHaveValue('Write it');
    expect(screen.getByRole('button', { name: where.send })).toBeEnabled();
    await pass(HOURS);
    expect(posts()).toHaveLength(1);
    await press(where.send);
    const [first, second] = posts().map(({ body }) => body!.request_id);
    expect(first).toMatch(/^[\da-f]{8}-[\da-f]{4}-4[\da-f]{3}-[89ab][\da-f]{3}-[\da-f]{12}$/);
    expect(second).not.toBe(first);
  });

  it('not, but the server failed and does not know: the run is followed if it had begun', async () => {
    refuses = { status: 503, data: { detail: 'Not known.', code: 'request_being_started' } };
    isBegun = true;
    await send(where);
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    await happens(DONE);
    expect(screen.getByText('The memo.')).toBeInTheDocument();
    expect(posts()).toHaveLength(1);
  });

  it.each([[true, /^Not now\.$/], [false, /nothing was started/]])('not, but the server failed, refused: %s: the text is there', async (refused, text) => {
    refuses = { status: 503, data: { detail: 'Not now.', ...(refused ? { refused } : {}) } };
    await send(where);
    expect(screen.getByRole('alert')).toHaveTextContent(text);
    expect(screen.getByLabelText(where.box)).toHaveValue('Write it');
    expect(arrived.some(({ what }) => what.includes('withdraw'))).toBe(!refused);
  });

  it('with an answer to a question: the question stays open', async () => {
    await atWork(where);
    await happens({ ...guardEvent({ to: 'board' }), type: 'interrupt', notification_channel: 'chat' });
    loses = 'request';
    await press('Approve');
    await back();
    expect(screen.getByRole('button', { name: 'Approve' })).toBeEnabled();
    expect(posts()).toHaveLength(2);
  });

  it('with the request, and Stop was pressed then: the run is stopped, also when the page is closed', async () => {
    loses = 'reply';
    const { unmount } = await send(where);
    await press('Stop');
    unmount();
    await back();
    expect(stops()).toEqual(['post /runs/run-1/terminate']);
    expect(asked).toEqual([]);
  });

  it.each([
    ['404', { detail: 'Agent not found' }, /Agent not found/],
    ['409', { detail: 'This conversation is still working on your last message.', code: 'thread_busy' }, /still working on your last/],
    ['409', { detail: 'This message was withdrawn, so it was not sent.', code: 'request_withdrawn' }, /withdrawn/],
  ])('is not what a refusal is: after a %s (%j) the text is there', async (status, data, text) => {
    refuses = { status: Number(status), data };
    await send(where);
    expect(screen.getByRole('alert')).toHaveTextContent(text);
    expect(screen.getByLabelText(where.box)).toHaveValue('Write it');
    expect(arrived.some(({ what }) => what.includes('withdraw'))).toBe(false);
  });
});

describe('the test chat of an agent', () => {
  it('shows the summary of the server, and has names for the buttons of the files', async () => {
    await atWork();
    await happens({ type: 'tool_call', name: 'Search' });
    await happens({ ...DONE, run_summary: '1 tool · 0:42' });
    expect(screen.getByText('1 tool · 0:42')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Attach files' })).toBeEnabled();
  });

  it('keeps the plan and the status while the connection is lost', async () => {
    await atWork();
    await happens({ type: 'plan_progress', node: 'agent', steps: [{ title: 'Read', status: 'done' }, { title: 'Write', status: 'active' }] });
    await cut();
    await pass(60_000);
    expect(screen.getByTestId('run-status')).toHaveTextContent('Reading web pages');
    expect(screen.getByText('Step 2 of 2')).toBeInTheDocument();
  });

  it.each([[false], [true]])('stops a run that has no id yet as soon as it has one, also after closing: %s', async (closes) => {
    let reply!: () => void;
    hold = new Promise((r) => { reply = r; });
    const { unmount } = await send();
    await press('Stop');
    expect(screen.getByRole('button', { name: 'Stopping...' })).toBeDisabled();
    expect(stops()).toEqual([]);
    if (closes) unmount();
    reply();
    await pass();
    expect(stops()).toEqual(['post /runs/run-1/terminate']);
  });

  it('does not take the person back from a conversation that was opened while the run was asked for', async () => {
    let reply!: () => void;
    hold = new Promise((r) => { reply = r; });
    await send();
    await press('other');
    reply();
    await pass();
    await happens({ type: 'thread_id', thread_id: 'thread-1' });
    expect(screen.getByText('thread-other')).toBeInTheDocument();
  });

  it('loads what is saved again on request when that fails', async () => {
    await atWork();
    await cut();
    events.set('run-1', []);
    const history = vi.fn().mockRejectedValueOnce(new AxiosError('The history is not reachable.'));
    apiClient.defaults.adapter = async (config) => {
      if (config.url!.endsWith('/history')) await history();
      return server(config);
    };
    await back();
    expect(screen.getByRole('alert')).toHaveTextContent('The history is not reachable.');
    await press('Try again');
    expect(screen.getByText(/can no longer be followed here/)).toBeInTheDocument();
  });

  it.each([
    ['error', { type: 'error', message: 'No model' }], ['stop', { type: 'terminated', message: 'This was stopped.' }],
  ] as [string, Event][])('shows the %s that the history has, and not a second time', async (_what, event) => {
    await atWork();
    const text = String(event.message);
    saved.push({ id: 'm2', role: 'assistant', content: text });
    await happens(event);
    expect(screen.getAllByText(text)).toHaveLength(1);
    expect(screen.getByText(text).closest('.rounded-lg')).not.toHaveAttribute('role', 'alert');
    await press('other');
    await press('first');
    expect(screen.getAllByText(text)).toHaveLength(1);
  });

  describe('opens a thread', () => {
    const open = async () => {
      render(<MemoryRouter><Page /></MemoryRouter>);
      await press('first');
    };
    const texts = () => [...document.querySelectorAll('.whitespace-pre-wrap, .rounded-lg p')].map((p) => p.textContent)
      .filter((text) => ['Write it', 'The memo.'].includes(text!));

    /** The run is at work on the server, and nobody here has started it. */
    async function working(...said: Event[]) {
      state = { running_run_id: 'run-1' };
      events.set('run-1', []);
      for (const event of [{ type: 'thread_id', thread_id: 'thread-1' }, ...said]) await happens(event);
    }

    it('whose run is at work: it is followed from the first event, and can be stopped', async () => {
      await working(READING);
      await open();
      expect(asked).toEqual([undefined]);
      expect(screen.getByTestId('run-status')).toHaveTextContent('Reading web pages');
      await press('Stop');
      expect(stops()).toEqual(['post /runs/run-1/terminate']);
      state = {};
      saved.push({ id: 'm2', role: 'assistant', content: 'The memo.' });
      await happens(DONE);
      expect(texts()).toEqual(['Write it', 'The memo.']);
      expect(screen.queryByText(/can no longer be followed/)).not.toBeInTheDocument();
      expect(posts()).toEqual([]);
    });

    it.each([['before', true], ['after', false]])('whose run ends just then, its answer saved %s its last event: it is there once', async (_when, isSaved) => {
      await working(READING, DONE);
      if (isSaved) saved.push({ id: 'm2', role: 'assistant', content: 'The memo.' });
      await open();
      expect(texts()).toEqual(['Write it', 'The memo.']);
    });

    it('whose run waits in the queue: its message appears when it begins', async () => {
      saved = [];
      await working();
      await open();
      expect(screen.queryByText('Write it')).not.toBeInTheDocument();
      saved = [{ id: 'm1', role: 'user', content: 'Write it' }];
      await happens(READING);
      expect(texts()).toEqual(['Write it']);
      await happens(DONE);
      expect(texts()).toEqual(['Write it', 'The memo.']);
    });

    it('with an open question, which can be answered', async () => {
      state = { open_question: { ...guardEvent({ to: 'board' }), type: 'interrupt', notification_channel: 'chat' } };
      await open();
      state = {};
      await press('Approve');
      expect(posts()[0].body).toMatchObject({ decision: 'approved', interrupt_id: 'i1' });
      await happens(DONE);
      expect(texts()).toEqual(['Write it', 'The memo.']);
    });

    it('with a question for a reviewer, and follows the run after the answer', async () => {
      state = { open_question: {
        ...guardEvent({ to: 'board' }), type: 'interrupt', notification_channel: 'approvals_page', resume_run_id: RUN_OF_ROW,
      } };
      await open();
      expect(screen.getByText('Waiting for a reviewer')).toBeInTheDocument();
      await happens(DONE, RUN_OF_ROW);
      expect(texts()).toEqual(['Write it', 'The memo.']);
    });

    it('with a question that was answered long ago and whose run has not begun: it is not asked for again and again', async () => {
      approvals = { to_give: [], to_receive: [], done: [approvalRow({ status: 'approved', resolved_at: '2020-01-01T00:00:00Z' })] };
      state = { open_question: {
        ...guardEvent({ to: 'board' }), type: 'interrupt', notification_channel: 'approvals_page', resume_run_id: RUN_OF_ROW,
      } };
      await open();
      await pass(1_000);
      expect(arrived.filter(({ what }) => what.endsWith('/history'))).toHaveLength(2);
      expect(screen.getByRole('button', { name: 'Leave' })).toBeInTheDocument();
    });

    it('while another run is at work: that one goes on, and is followed again on the way back', async () => {
      await atWork();
      saved = [];
      await press('other');
      expect(readers.size).toBe(0);
      expect(screen.queryByRole('button', { name: 'Stop' })).not.toBeInTheDocument();
      expect(stops()).toEqual([]);
      saved = [{ id: 'm1', role: 'user', content: 'Write it' }];
      state = { running_run_id: 'run-1' };
      await press('first');
      expect(screen.getByTestId('run-status')).toHaveTextContent('Reading web pages');
      await happens(DONE);
      expect(texts()).toEqual(['Write it', 'The memo.']);
    });
  });

  it('follows the run that keeps the thread busy, with the text still in the box', async () => {
    await atWork();
    await happens(DONE);
    refuses = { status: 409, data: { detail: 'This conversation is still working on your last message.', code: 'thread_busy' } };
    state = { running_run_id: 'run-9' };
    events.set('run-9', []);
    fireEvent.change(screen.getByLabelText('Message'), { target: { value: 'More' } });
    await press('Send');
    expect(screen.getByRole('alert')).toHaveTextContent(/still working on your last/);
    expect(screen.getByRole('button', { name: 'Stop' })).toBeEnabled();
    expect(screen.getByLabelText('Message')).toHaveValue('More');
  });

  it('shows the question that was asked while nobody was connected, instead of a notice', async () => {
    await atWork();
    await cut();
    events.set('run-1', []);
    state = { open_question: { ...guardEvent({ to: 'board' }), type: 'interrupt', notification_channel: 'chat' } };
    await back();
    expect(screen.getByRole('button', { name: 'Approve' })).toBeEnabled();
    expect(screen.queryByText(/can no longer be followed/)).not.toBeInTheDocument();
  });

  it('says in the list which threads are at work, and no longer when they are not', async () => {
    state = { running_run_id: 'run-1' };
    render(<AgentChatSidebar agentId="a1" activeThreadId={null} onSelect={vi.fn()} onNewChat={vi.fn()} />);
    await pass();
    expect(screen.getByRole('button', { name: 'Write it (at work)' })).toBeInTheDocument();
    await cut();
    await pass(60_000);
    expect(screen.queryByText(/could not be loaded/i)).not.toBeInTheDocument();
    state = {};
    await back();
    await pass(15_000);
    expect(screen.getByRole('button', { name: 'Write it' })).toBeInTheDocument();
    const before = arrived.length;
    await pass(HOURS);
    expect(arrived).toHaveLength(before);
  });
});

describe('the planner of prompts', () => {
  const PLANNER = { box: 'What the agent should do', send: 'Generate', keeps: 'The planner keeps working on the server.' };
  const PLAN = '### Section 1: Role\nA planner of trips\n### Section 2: SOP\nAsk';
  const TOOLS = [{ name: 'Word', reason: 'writes' }, { name: 'Excel', reason: 'counts' }];
  const ANALYSIS = { logic_archetype: 'linear', failure_points: ['No budget'], negative_constraints: [] };
  const CHOICE = { ...answers.agent_planner.tool_selection, message: 'Pick the tools', recommended_tools: TOOLS, analysis: ANALYSIS };
  const RESULT = { ...plannerEvent('result'), content: PLAN, recommended_tools: TOOLS.slice(0, 1), analysis: ANALYSIS };
  const SAVED_RESULT = { id: 'm2', role: 'assistant', content: PLAN, metadata: { type: 'result', recommended_tools: TOOLS.slice(0, 1), analysis: ANALYSIS } };
  const SAVED_CHOICE = { id: 'mc', role: 'assistant', content: CHOICE.message, metadata: { type: 'tool_selection', ...CHOICE } };
  const use = vi.fn();

  function Planner({ first = null }: { first?: string | null }) {
    const [selected, select] = useState(first);
    return (
      <>
        <button onClick={() => select('other')}>other</button>
        <button onClick={() => select('thread-1')}>first</button>
        <output>{selected ?? 'new'}</output>
        <AgentPlannerChatPanel conversationId={selected} onConversationCreated={select} onUsePrompt={use} />
      </>
    );
  }
  const ask = () => send({ ...PLANNER, page: <Planner /> } as Screen);
  const open = async () => {
    const view = render(<MemoryRouter><Planner first="thread-1" /></MemoryRouter>);
    await pass();
    return view;
  };
  const count = (text: string) => screen.queryAllByText(text).length;

  it('asks once, takes the conversation of the server, and saves nothing itself', async () => {
    await ask();
    expect(screen.getByText('thread-1')).toBeInTheDocument();
    expect(count('Write it')).toBe(1);
    await happens({ type: 'phase_start', phase: 'analysis' });
    expect(screen.getByText('Analyzing Intent')).toBeInTheDocument();
    await happens(RESULT);
    await happens({ type: 'done' });
    expect(count('A planner of trips')).toBe(1);
    expect(screen.queryByRole('button', { name: 'Stop' })).not.toBeInTheDocument();
    expect(arrived.map(({ what }) => what)).toEqual(['post /agents/planner/start']);
    expect(posts()[0].body).toMatchObject({ intent: 'Write it', include_tool_recommendations: true, conversation_id: null });
    expect(posts()[0].body).not.toHaveProperty('conversation_history');
  });

  it('keeps its tool choice, and sends what was chosen with the same conversation', async () => {
    await ask();
    await happens({ type: 'awaiting_tool_selection', ...CHOICE });
    await happens({ type: 'done' });
    fireEvent.click(screen.getByRole('checkbox', { name: /Excel/ }));
    await press('Generate prompt');
    expect(posts()[1].body).toMatchObject({
      intent: 'Write it', selected_tool_names: ['Word'], conversation_id: 'thread-1',
    });
    expect(posts()[1].body).not.toHaveProperty('planner_analysis');
    await happens(RESULT, 'run-2');
    await happens({ type: 'done' }, 'run-2');
    expect(screen.queryByText('Confirm MCP tools')).not.toBeInTheDocument();
    expect(screen.getByText('Tools in this prompt')).toBeInTheDocument();
  });

  it('shows the events as the server sends them, from the analysis to the prompt', async () => {
    await ask();
    for (const event of answers.agent_planner.analysis) await happens(event);
    expect(screen.getByRole('checkbox', { name: /Gmail/ })).toBeChecked();
    await press('Generate prompt');
    expect(posts()[1].body).toMatchObject({ selected_tool_names: ['Gmail'] });
    for (const event of answers.agent_planner.synthesis) await happens(event, 'run-2');
    expect(screen.getByText('Tools in this prompt')).toBeInTheDocument();
    expect(screen.getByText(/Mailer/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Stop' })).not.toBeInTheDocument();
  });

  it('says that it waits for a free place', async () => {
    await ask();
    expect(screen.getByText('Thinking…')).toBeInTheDocument();
    await pass(3_000);
    expect(screen.getByText('Waiting for a free place…')).toBeInTheDocument();
  });

  it('loses nothing with the connection: one quiet line, and on from the last event', async () => {
    await ask();
    await happens({ type: 'phase_start', phase: 'analysis' });
    await cut();
    expect(screen.getByText(`You are offline. ${PLANNER.keeps}`)).toBeInTheDocument();
    await happens(RESULT);
    await happens({ type: 'done' });
    await back();
    expect(asked).toEqual([undefined, '1-0']);
    expect(count('A planner of trips')).toBe(1);
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(posts()).toHaveLength(1);
  });

  it('follows a run again after a reload, from the first event, and can stop it', async () => {
    state = { running_run_id: 'run-1' };
    await happens({ type: 'phase_start', phase: 'synthesis' });
    await open();
    expect(screen.getByText('Synthesizing Prompt')).toBeInTheDocument();
    await press('Stop');
    expect(stops()).toEqual(['post /runs/run-1/terminate']);
    await happens({ type: 'terminated', message: 'This was stopped.' });
    expect(screen.getByText('This was stopped.')).toBeInTheDocument();
    expect(posts()).toEqual([]);
  });

  it('shows a result once that was saved just before its last event', async () => {
    state = { running_run_id: 'run-1' };
    saved.push(SAVED_RESULT);
    await happens(RESULT);
    await open();
    await happens({ type: 'done' });
    expect(count('A planner of trips')).toBe(1);
  });

  it('has the choice, or the result with its tools, after a reload', async () => {
    state = { tool_selection: CHOICE };
    saved.push(SAVED_CHOICE);
    const { unmount } = await open();
    expect(screen.getByText('No budget')).toBeInTheDocument();
    expect(count('Pick the tools')).toBe(1);
    fireEvent.click(screen.getByRole('checkbox', { name: /Word/ }));
    await press('Generate prompt');
    expect(posts()[0].body).toMatchObject({ intent: 'Write it', selected_tool_names: ['Excel'], conversation_id: 'thread-1' });
    unmount();

    state = {};
    saved.push(SAVED_RESULT);
    await open();
    expect(screen.getByText('No budget')).toBeInTheDocument();
    expect(screen.getByText('Tools in this prompt')).toBeInTheDocument();
    await press('Use this prompt');
    expect(use).toHaveBeenCalledWith(expect.objectContaining({ tools: ['Word'] }));
  });

  it('leaves a run that is at work when another conversation is opened, and follows it again on the way back', async () => {
    await ask();
    await happens({ type: 'phase_start', phase: 'analysis' });
    await press('other');
    expect(readers.size).toBe(0);
    expect(screen.queryByRole('button', { name: 'Stop' })).not.toBeInTheDocument();
    expect(stops()).toEqual([]);
    state = { running_run_id: 'run-1' };
    await press('first');
    expect(screen.getByText('Analyzing Intent')).toBeInTheDocument();
  });

  it('reads what is saved when the run has ended and its events are gone', async () => {
    await ask();
    await happens({ type: 'phase_start', phase: 'analysis' });
    await cut();
    events.set('run-1', []);
    saved.push(SAVED_RESULT);
    await back();
    expect(count('A planner of trips')).toBe(1);
    expect(screen.queryByRole('button', { name: 'Stop' })).not.toBeInTheDocument();
  });

  it('shows the choice of tools that a run came to when its events are gone, and no word of a lost run', async () => {
    await ask();
    await happens({ type: 'phase_start', phase: 'analysis' });
    await cut();
    events.set('run-1', []);
    saved.push(SAVED_CHOICE);
    state = { tool_selection: CHOICE };
    await back();
    expect(screen.getByRole('checkbox', { name: /Word/ })).toBeChecked();
    expect(screen.queryByText(/can no longer be followed/)).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Stop' })).not.toBeInTheDocument();
  });

  it('never starts what was lost on its way, and has the text in the box', async () => {
    loses = 'request';
    await ask();
    expect(screen.getByText(CHECKING)).toBeInTheDocument();
    await back();
    expect([...requests.values()]).toEqual([null]);
    expect(screen.getByRole('alert')).toHaveTextContent(/nothing was started/);
    expect(screen.getByLabelText(PLANNER.box)).toHaveValue('Write it');
    expect(count('Write it')).toBe(0);
    expect(posts()).toHaveLength(1);
  });

  it('follows the run whose reply was lost, in the conversation that the server made', async () => {
    loses = 'reply';
    await ask();
    await back();
    expect(screen.getByText('thread-1')).toBeInTheDocument();
    await happens(RESULT);
    expect(count('A planner of trips')).toBe(1);
    expect(posts()).toHaveLength(1);
  });

  it('stops one that had no id yet', async () => {
    loses = 'reply';
    const { unmount } = await ask();
    await press('Stop');
    unmount();
    await back();
    expect(stops()).toEqual(['post /runs/run-1/terminate']);
  });

  it('has the text in the box only when the server took nothing', async () => {
    await ask();
    await happens({ type: 'error', message: 'It is at work already.', refused: true });
    expect(screen.getByRole('alert')).toHaveTextContent('It is at work already.');
    expect(screen.getByLabelText(PLANNER.box)).toHaveValue('Write it');
    expect(count('Write it')).toBe(0);
    await press('Generate');
    await happens({ type: 'error', content: 'No model' }, 'run-2');
    expect(screen.getByRole('alert')).toHaveTextContent('No model');
    expect(screen.getByLabelText(PLANNER.box)).toHaveValue('');
  });

  it.each([['error', 'alert', 'No model'], ['stopped', 'status', 'Planning was stopped.']])(
    'says below the open choice how the last run ended, after a reload too: %s', async (type, role, text) => {
      state = { tool_selection: CHOICE };
      saved.push(SAVED_CHOICE, { id: 'e', role: 'assistant', content: text, metadata: { type } });
      await open();
      const said = screen.getByText(text);
      expect(said).toHaveAttribute('role', role);
      const choice = screen.getByRole('button', { name: 'Generate prompt' });
      expect(choice.compareDocumentPosition(said)).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
    },
  );

  it('reads the conversation again when a run that was stopped had made its result just before', async () => {
    await ask();
    saved.push(SAVED_RESULT);
    await happens({ type: 'done' });
    expect(count('A planner of trips')).toBe(1);
  });

  it('takes a choice away that is not open any more', async () => {
    state = { tool_selection: CHOICE };
    await open();
    state = {};
    refuses = { status: 409, data: { detail: 'This choice of tools is not open any more.', code: 'choice_not_open', refused: true } };
    await press('Generate prompt');
    expect(screen.queryByText('Confirm MCP tools')).not.toBeInTheDocument();
    expect(screen.getByRole('alert')).toHaveTextContent('not open any more');
  });

  it('says when a conversation could not be loaded, and loads it on request', async () => {
    isOnline = false;
    await open();
    expect(screen.getByRole('alert')).toHaveTextContent('Network Error');
    isOnline = true;
    await press('Try again');
    expect(count('Write it')).toBe(1);
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });
});

describe('the dialog of a workflow, opened again', () => {
  const open = async () => {
    const view = render(<MemoryRouter>{WORKFLOW.page}</MemoryRouter>);
    await pass();
    return view;
  };
  const box = () => screen.getByLabelText('Message');

  it('follows the run that is at work from its first event, says what was asked, and can stop it', async () => {
    latest = { is_running: true };
    await happens({ type: 'chunk', content: 'Half', node: 'agent' });
    await open();
    expect(screen.getByText('Half')).toBeInTheDocument();
    expect(screen.getByText('Write it')).toBeInTheDocument();
    await press('Stop');
    expect(stops()).toEqual(['post /runs/run-1/terminate']);
    await happens(DONE);
    expect(screen.getByText('The memo.')).toBeInTheDocument();
    expect(posts()).toEqual([]);
  });

  it.each([
    [{ response: 'The memo.' }, 'The memo.'], [{ error: 'No model' }, 'No model'],
  ])('shows how the last run ended: %j. The next one is a new conversation', async (end, text) => {
    latest = end;
    await open();
    expect(screen.getByText(text)).toBeInTheDocument();
    expect(screen.getByText(/Your last run/)).toBeInTheDocument();
    expect(asked).toEqual([]);
    fireEvent.change(box(), { target: { value: 'Another' } });
    await press('Run');
    expect(posts()[0].body).toMatchObject({ message: 'Another' });
    expect(posts()[0].body!.thread_id).toBeUndefined();
    expect(screen.queryByText(text)).not.toBeInTheDocument();
  });

  it('has the question that the last run waits with, and it can be answered when the events are gone', async () => {
    latest = { is_waiting: true, open_question: { ...answers.my_latest_run.waiting.open_question, notification_channel: 'chat' } };
    await open();
    expect(asked).toEqual([]);
    expect(screen.getByText('Write it')).toBeInTheDocument();
    await press('Approve');
    expect(posts()[0].body).toMatchObject({ thread_id: 'thread-1', interrupt_id: 'interrupt-1' });
  });

  it('has a question for text, with a box that is ready for the answer', async () => {
    latest = { is_waiting: true, open_question: { interrupt_id: 'i2', interrupt_prompt: 'Which day?', notification_channel: 'chat' } };
    await open();
    expect(screen.getByText('Which day?')).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('Your answer'), { target: { value: 'Monday' } });
    await press('Send answer');
    expect(posts()[0].body).toMatchObject({ input: 'Monday', thread_id: 'thread-1', interrupt_id: 'i2' });
  });

  it('waits with a question of a reviewer, and shows the rest after the answer', async () => {
    latest = {
      is_waiting: true,
      open_question: { ...guardEvent({ to: 'board' }), notification_channel: 'approvals_page', resume_run_id: RUN_OF_ROW },
    };
    await open();
    expect(screen.getByText('Waiting for a reviewer')).toBeInTheDocument();
    await happens(DONE, RUN_OF_ROW);
    expect(screen.getByText('The memo.')).toBeInTheDocument();
  });

  it('says so when the last run has ended without an answer', async () => {
    latest = { response: '' };
    await open();
    expect(screen.getByText(/ended without an answer/)).toBeInTheDocument();
    expect(asked).toEqual([]);
  });

  it('leaves a run that is at work for a new one, without stopping it', async () => {
    latest = { is_running: true };
    await happens(READING);
    await open();
    await press('New run');
    expect(screen.queryByRole('button', { name: 'Stop' })).not.toBeInTheDocument();
    expect(screen.getByText(/goes on on the server/)).toBeInTheDocument();
    expect(readers.size).toBe(0);
    expect(stops()).toEqual([]);
    expect(box()).toHaveFocus();
    fireEvent.change(box(), { target: { value: 'Another' } });
    await press('Run');
    expect(posts()[0].body!.thread_id).toBeUndefined();
  });

  it('never replaces what was typed, nor the run that was started before the reply', async () => {
    let reply!: () => void;
    const late = new Promise<void>((r) => { reply = r; });
    apiClient.defaults.adapter = async (config) => {
      if (config.url!.endsWith('/my-latest-run')) await late;
      return server(config);
    };
    latest = { run_id: 'run-9', is_running: true };
    await send(WORKFLOW);
    reply();
    await pass();
    await happens(DONE, 'run-9');
    expect(screen.queryByText('The memo.')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Stop' })).toBeInTheDocument();
  });

  it('keeps the text of the person when the run that is followed asks something', async () => {
    latest = { is_running: true };
    await happens(READING);
    await open();
    fireEvent.change(box(), { target: { value: 'Mine' } });
    await happens({ type: 'interrupt', interrupt_id: 'i2', interrupt_prompt: 'Which day?', notification_channel: 'chat' });
    expect(screen.getByLabelText('Your answer')).toHaveValue('Mine');
  });

  it('works also when the last run could not be asked for', async () => {
    isOnline = false;
    await open();
    expect(screen.getByRole('alert')).toHaveTextContent(/could not be checked/);
    isOnline = true;
    latest = { response: 'The memo.' };
    await press('Try again');
    expect(screen.getByText('The memo.')).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });
});
