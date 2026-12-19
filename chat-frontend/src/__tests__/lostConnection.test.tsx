import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen } from '@testing-library/react';
import { AxiosError, type AxiosAdapter } from 'axios';
import { MemoryRouter } from 'react-router-dom';
import ChatView from '../components/chat/ChatView';
import UnsentStops from '../components/shared/UnsentStops';
import apiClient from '../api/client';
import { useChatStore } from '../stores/chatStore';
import { approvalRow, guardEvent } from './approvalRow';
import { AGENT_CONVERSATION, contents, CONVERSATION, emptyPage, openPage } from './chatPage';
import { answers } from './runAnswers';
import { forget, history, records, take, write } from './chatServer';
import type { SSEEvent } from '../types/execution';

// The real requests and streams of the app, against a server that keeps the runs, and a network that can go.

vi.mock('../api/observability', () => ({ fetchWorkflowAvgDuration: async () => ({}) }));
vi.mock('../api/evaluations', () => ({ pollEvaluation: async () => null }));

const s = () => useChatStore.getState();
const box = () => screen.getByRole('textbox', { name: 'Message' });
const OFFLINE = 'You are offline. The agent keeps working on the server.';
const RECONNECTING = 'Reconnecting… The agent keeps working on the server.';
const CHECKING = /Checking whether your message has arrived/;
const READING: SSEEvent = { type: 'status', label: 'Reading web pages' };
const DONE: SSEEvent = { type: 'done', response: 'The memo.', run_summary: '2 tools · 0:05' };
const ASKS: SSEEvent = { type: 'interrupt', interrupt_prompt: 'Which year?', interrupt_type: 'input', interrupt_id: 'i1' };

/** The events of each run, by its id. Deleted when the server has let them go. */
const events = new Map<string, string[]>();
const readers = new Set<{ runId: string; controller: ReadableStreamDefaultController<Uint8Array> }>();
/** Each request that arrived. */
const arrived: { what: string; body?: Record<string, unknown> }[] = [];
/** Each time the events were asked for, also without a network: after which event. */
const asked: (string | undefined)[] = [];
let isOnline: boolean;
/** The next request is lost on its way there, or its reply on the way back. */
let loses: 'request' | 'reply' | null;
/** What came of each request, by its id. Null when it was withdrawn before it came. */
const requests = new Map<string, object | null>();

const posts = () => arrived.filter(({ what }) => /(start|resume)$/.test(what));
const push = (reader: { controller: ReadableStreamDefaultController<Uint8Array> }, line: string) =>
  reader.controller.enqueue(new TextEncoder().encode(line));

/** Something happens on the server, whoever is connected. */
async function happens(event: SSEEvent, runId = 'run-1') {
  write(runId, event);
  const list = events.get(runId)!;
  list.push(`id: ${list.length + 1}-0\ndata: ${JSON.stringify(event)}\n\n`);
  await act(async () => {
    readers.forEach((reader) => reader.runId === runId && push(reader, list[list.length - 1]));
    await vi.advanceTimersByTimeAsync(0);
  });
}

const pass = (ms = 0) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });

/** The connection breaks. The browser may not know that it is offline. */
function drop(knows = true) {
  isOnline = false;
  vi.spyOn(navigator, 'onLine', 'get').mockReturnValue(!knows);
  readers.forEach(({ controller }) => controller.error(new TypeError('network')));
  readers.clear();
}

const cut = (knows?: boolean) => act(async () => {
  drop(knows);
  await vi.advanceTimersByTimeAsync(0);
});

const back = (tells: 'online' | 'visible' | 'nothing' = 'online') => act(async () => {
  isOnline = true;
  vi.spyOn(navigator, 'onLine', 'get').mockReturnValue(true);
  if (tells === 'online') window.dispatchEvent(new Event('online'));
  if (tells === 'visible') document.dispatchEvent(new Event('visibilitychange'));
  await vi.advanceTimersByTimeAsync(0);
});

const server: AxiosAdapter = async (config) => {
  const lost = () => new AxiosError('Network Error', 'ERR_NETWORK', config);
  const reply = (data: unknown) => ({ data, status: 200, statusText: 'OK', headers: {}, config });
  const path = config.url!;
  const body = config.data ? JSON.parse(config.data) : undefined;
  if (!isOnline) throw lost();
  const isRequest = /\/(start|resume)$/.test(path);
  const loss = isRequest ? loses : null;
  if (isRequest) loses = null;
  if (loss) drop();
  if (loss === 'request') throw lost();
  arrived.push({ what: `${config.method} ${path}`, body });
  if (isRequest && requests.has(body.request_id)) return reply(requests.get(body.request_id));
  if (isRequest) {
    const runId = `run-${events.size + 1}`;
    events.set(runId, []);
    const agent_id = path.match(/^\/agents\/(\w+)/)?.[1];
    const message_id = take(runId, {
      query: body.message ?? body.input ?? body.decision, savedIn: body, attachments: body.attachments,
      by: agent_id ? { agent_id } : { workflow_id: body.workflow_id },
    });
    const answer = { ...answers.start.in_a_conversation, run_id: runId, message_id };
    requests.set(body.request_id, answer);
    if (loss) throw lost();
    return reply(answer);
  }
  const withdrawn = path.match(/^\/runs\/requests\/([\w-]+)\/withdraw$/)?.[1];
  if (withdrawn) {
    if (!requests.has(withdrawn)) requests.set(withdrawn, null);
    return reply(requests.get(withdrawn) ?? answers.withdraw.nothing_began);
  }
  const chatId = path.match(/^\/chat\/conversations\/(\w+)\/messages$/)?.[1];
  if (chatId && config.method === 'get') return reply(await history.fetchMessages(chatId));
  if (path === '/approvals') return reply({ to_give: [], to_receive: [approvalRow()], done: [] });
  if (path.endsWith('/terminate')) return reply({ terminated: true, outcome: 'stopping', message: 'Stopping.' });
  return reply(path === '/chat/conversations' ? [] : {});
};

const adapter = apiClient.defaults.adapter;

beforeEach(() => {
  vi.useFakeTimers();
  forget();
  events.clear();
  requests.clear();
  readers.clear();
  arrived.length = 0;
  asked.length = 0;
  isOnline = true;
  loses = null;
  Element.prototype.scrollIntoView = vi.fn();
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
  act(() => emptyPage());
  apiClient.defaults.adapter = adapter;
  vi.restoreAllMocks();
  vi.useRealTimers();
});

/** The page is opened on this conversation. */
async function page(conversation = AGENT_CONVERSATION) {
  await act(() => openPage(conversation));
  render(<MemoryRouter><ChatView /></MemoryRouter>);
  await pass();
}

const send = async (text = 'Write it') => {
  await act(async () => { void s().sendMessage(text); });
  await pass();
};

/** An agent is at work, and the page shows it. */
async function atWork(conversation = AGENT_CONVERSATION) {
  await page(conversation);
  await send();
  await happens(READING);
  expect(s().activeStatus).toBe('Reading web pages');
}

describe('a connection that is lost while a run is at work', () => {
  it.each([['an agent', AGENT_CONVERSATION], ['a workflow', CONVERSATION]])(
    'is one quiet line, and goes on after the last event: %s', async (_what, conversation) => {
      await atWork(conversation);
      await happens({ type: 'tool_call', name: 'search' });
      await cut();
      expect(screen.getByText(OFFLINE).closest('[role="status"]')).toHaveAttribute('aria-live', 'polite');
      expect(screen.queryByRole('alert')).not.toBeInTheDocument();
      expect(contents()).toEqual(['user: Write it']);
      expect(s().activeStatus).toBe('Reading web pages');

      await happens({ type: 'tool_call', name: 'read' });
      await back();
      expect(screen.queryByText(OFFLINE)).not.toBeInTheDocument();
      expect(asked).toEqual([undefined, '2-0']);
      await happens(DONE);
      expect(contents()).toEqual(['user: Write it', 'assistant: The memo.']);
      expect(screen.getByText(/2 tools/)).toBeInTheDocument();
    },
  );

  it('and Stop is pressed then: it says that the work may go on, and the stop is sent when the server is back', async () => {
    render(<UnsentStops />);
    await atWork();
    await cut();
    fireEvent.click(screen.getByRole('button', { name: 'Stop' }));
    await pass(2_000);
    expect(screen.getByText(/has not confirmed your stop yet, so the work may still go on/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Stopping...' })).toBeDisabled();
    await back();
    expect(arrived.filter(({ what }) => what.endsWith('/terminate'))).toHaveLength(1);
    expect(screen.queryByText(/has not confirmed your stop/)).not.toBeInTheDocument();
  });

  it('says that it connects again when the browser does not know that it is offline', async () => {
    await atWork();
    await cut(false);
    expect(screen.getByText(RECONNECTING)).toBeInTheDocument();
  });

  it('is tried for hours, with a pause that stays short', async () => {
    await atWork();
    await cut();
    await pass(3 * 3_600_000);
    expect(contents()).toEqual(['user: Write it']);
    expect(screen.getByText(OFFLINE)).toBeInTheDocument();
    await happens(DONE);
    await back('nothing');
    await pass(30_000);
    expect(contents()).toEqual(['user: Write it', 'assistant: The memo.']);
  });

  it.each(['online', 'visible'] as const)('is opened at once when the page is %s again', async (tells) => {
    await atWork();
    await cut();
    await pass(600_000);
    const before = asked.length;
    await back(tells);
    expect(asked).toHaveLength(before + 1);
    expect(screen.queryByText(OFFLINE)).not.toBeInTheDocument();
  });

  it('shows the result from the conversation when the events are gone', async () => {
    await atWork();
    await cut();
    await happens(DONE);
    events.set('run-1', []);
    await back();
    expect(contents()).toEqual(['user: Write it', 'assistant: The memo.']);
    expect(s().running).toBe(false);
    expect(box()).toBeEnabled();
  });

  it('can be stopped when it is back', async () => {
    await atWork();
    await cut();
    await back();
    await act(() => s().stopExecution());
    expect(arrived.at(-1)!.what).toBe('post /runs/run-1/terminate');
    await happens({ type: 'terminated', message: 'Stopped.' });
    expect(contents()).toEqual(['user: Write it', 'system: Stopped.']);
  });

  it('does not lose a question, nor what comes after its answer', async () => {
    await atWork(CONVERSATION);
    await cut();
    await happens(ASKS);
    await back();
    expect(contents()).toEqual(['user: Write it', 'interrupt: Which year?']);
    await send('2026');
    expect(posts().at(-1)).toMatchObject({ what: 'post /runs/resume', body: { input: '2026', interrupt_id: 'i1', conversation_id: 'c1' } });
    await cut();
    await happens(DONE, 'run-2');
    await back();
    expect(contents()).toEqual(['user: Write it', 'interrupt: Which year?', 'user: 2026', 'assistant: The memo.']);
    expect(posts()).toHaveLength(2);
  });
});

it('a run that has said nothing for 3 seconds waits for a free place, but not while the connection is lost', async () => {
  const WAITING = 'Waiting for a free place…';
  await page();
  await send();
  await pass(2_900);
  expect(screen.queryByText(WAITING)).not.toBeInTheDocument();
  await pass(200);
  await pass(); // the line changes after the render
  expect(screen.getByText(WAITING)).toBeInTheDocument();
  await cut();
  await pass(1_000); // each line stays for a second
  expect(screen.queryByText(WAITING)).not.toBeInTheDocument();
  await back();
  await happens(READING);
  await pass(10_000);
  expect(screen.queryByText(WAITING)).not.toBeInTheDocument();
});

describe('the page is left', () => {
  it('and opened again: the run is shown from its first event', async () => {
    await atWork();
    await act(async () => emptyPage());
    expect(readers.size).toBe(0);
    await happens({ type: 'tool_call', name: 'search' });
    await act(() => openPage(AGENT_CONVERSATION));
    await pass();
    expect(asked).toEqual([undefined, undefined]);
    expect(s().activeStatus).toBe('Reading web pages');
    await happens(DONE);
    expect(contents()).toEqual(['user: Write it', 'assistant: The memo.']);
    expect(arrived.some(({ what }) => what.includes('terminate'))).toBe(false);
  });

  it('for another device, which knows nothing but the conversation', async () => {
    await atWork();
    await act(async () => emptyPage());
    localStorage.clear();
    sessionStorage.clear();
    await act(() => openPage(AGENT_CONVERSATION));
    await pass();
    expect(screen.getByTestId('running-dialog')).toBeInTheDocument();
    expect(posts()).toHaveLength(1);
  });
});

describe('a request that is lost on its way', () => {
  it.each([['an agent', AGENT_CONVERSATION], ['a workflow', CONVERSATION]])(
    'is followed when the server has it: %s', async (_what, conversation) => {
      loses = 'reply';
      await page(conversation);
      await send();
      expect(screen.getByText(CHECKING)).toBeInTheDocument();
      expect(screen.queryByRole('alert')).not.toBeInTheDocument();
      await back();
      await happens(DONE);
      expect(contents()).toEqual(['user: Write it', 'assistant: The memo.']);
      expect(posts()).toHaveLength(1);
      expect(records).toHaveLength(1);
    },
  );

  it('shows what came of it when it has ended meanwhile', async () => {
    loses = 'reply';
    await page();
    await send();
    await happens(DONE);
    await back();
    expect(contents()).toEqual(['user: Write it', 'assistant: The memo.']);
    expect(s().running).toBe(false);
  });

  it('is back in the box when the server does not have it, and is not sent again', async () => {
    loses = 'request';
    await page();
    await send();
    await pass(600_000);
    expect(posts()).toEqual([]);
    expect(screen.getByText(CHECKING)).toBeInTheDocument();
    await back();
    expect(box()).toHaveValue('Write it');
    expect(screen.getByRole('alert')).toHaveTextContent(/nothing was started/);
    expect(contents()).toEqual([]);
    await pass(600_000);
    expect(posts()).toEqual([]);
  });

  it('shows the result when the run and its events are long gone', async () => {
    loses = 'reply';
    await page();
    await send();
    await happens(DONE);
    events.set('run-1', []);
    await back();
    expect(contents()).toEqual(['user: Write it', 'assistant: The memo.']);
    expect(s().running).toBe(false);
  });

  it('has an id of its own with each press, which the server can give up on', async () => {
    loses = 'request';
    await page();
    await send();
    await back();
    const [given] = requests.keys();
    expect(given).toMatch(/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/);
    await send();
    expect(posts()).toHaveLength(1);
    expect(posts()[0].body!.request_id).not.toBe(given);
  });

  it('shows how it was refused while nobody was connected, with the text back in the box', async () => {
    await atWork();
    await cut();
    Object.assign(records[0], { message_type: 'withdrawn', metadata: { error: 'You may not use this agent.' } });
    await back();
    expect(box()).toHaveValue('Write it');
    expect(screen.getByRole('alert')).toHaveTextContent('You may not use this agent.');
    expect(contents()).toEqual([]);
  });

  it.each([
    ['is followed', 'reply' as const, ['user: Write it', 'interrupt: Which year?', 'user: 2026']],
    ['is back in the box, and the question is still open', 'request' as const, ['user: Write it', 'interrupt: Which year?']],
  ])('and answers a question %s', async (_what, loss, shown) => {
    await atWork(CONVERSATION);
    await happens(ASKS);
    loses = loss;
    await send('2026');
    await back();
    expect(contents()).toEqual(shown);
    expect(box()).toHaveValue(loss === 'request' ? '2026' : '');
    expect(posts()).toHaveLength(loss === 'request' ? 1 : 2);
  });

  it('with the press of a button leaves the question open', async () => {
    await atWork();
    await happens({ ...guardEvent({ to: 'board' }), type: 'guard_pending' } as SSEEvent);
    loses = 'request';
    await act(async () => { void s().decideInterrupt('approved'); });
    await back();
    expect(screen.getByRole('button', { name: 'Approve' })).toBeEnabled();
    expect(box()).toHaveValue('');
    expect(posts()).toHaveLength(1);
  });
});

it('nothing of a run is written or remembered by the browser', async () => {
  await atWork();
  await cut();
  await back();
  await happens(DONE);
  expect(arrived.filter(({ what }) => /^(post|patch) .*\/messages/.test(what))).toEqual([]);
  expect(localStorage).toHaveLength(0);
  expect(sessionStorage).toHaveLength(0);
});
