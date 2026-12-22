import { vi } from 'vitest';
import type { MessageRecord } from '../api/history';
import type { SavedIn, StartRunResponse } from '../api/runs';
import type { Connection } from '../api/sse';
import type { Attachment, SSEEvent } from '../types/execution';

// This module stands in for `api/history`, `api/runs` and `api/agents`, which the store imports: it must not import the store.

/** What the backend has stored, so that a test can reload the page. Same rules as the backend. */
export const records: MessageRecord[] = [];

/** The server writes a row into a conversation. */
export function keep(chatId: string, data: Partial<MessageRecord>): MessageRecord {
  const record = {
    id: `rec-${records.length + 1}`, chat_id: chatId, query: '', response: '', order_number: records.length + 1,
    workflow_name: null, message_type: 'exchange', created_at: '2026-12-01T10:00:00Z', ...JSON.parse(JSON.stringify(data)),
  } as MessageRecord;
  records.push(record);
  return record;
}

export const history = {
  createConversation: vi.fn(),
  listConversations: vi.fn(async () => [] as unknown[]),
  updateConversation: vi.fn(async () => ({})),
  deleteConversation: vi.fn(async () => {}),
  fetchMessages: vi.fn(async (chatId: string) => ({
    messages: structuredClone(records.filter((r) => r.chat_id === chatId)), has_more: false,
  })),
  closeQuestion: vi.fn(async (_chatId: string, id: string, reason: string) => {
    const row = records.find((r) => r.id === id)!;
    row.metadata = { ...row.metadata, closed_reason: reason };
  }),
  updateMessage: vi.fn(async (_chatId: string, id: string, data: Partial<MessageRecord>) => {
    if (records.find((r) => r.id === id)!.message_type === 'pending') {
      throw Object.assign(new Error('This is at work.'), { status: 409, refused: true });
    }
    const sent = Object.entries(JSON.parse(JSON.stringify(data))).filter(([, value]) => value !== null);
    return Object.assign(records.find((r) => r.id === id)!, Object.fromEntries(sent));
  }),
};

export interface Stream {
  id: string;
  /** The server writes it into the row first, and does so also when nobody reads. */
  send: (event: SSEEvent) => void;
  fail: (err: Error) => void;
  connection: (connection: Connection) => void;
  controller: AbortController;
}

/** Each stream that was opened, in order, by the id of its run. */
export const streams: Stream[] = [];
export const last = () => streams[streams.length - 1];

/** What each run has sent so far. */
const reports = new Map<string, SSEEvent[]>();

const clean = (value: object) => JSON.parse(JSON.stringify(value));
const STOPPED = 'This was stopped before it ended. An action that was at work may already be partly done.';
const KEPT = [
  'query_attachments', 'request_id', 'started_at', 'agent_id', 'workflow_id', 'job_position_id', 'llm_config_id', 'resume_run_id',
];
const ASKED = [
  'interrupt_node', 'interrupt_content', 'interrupt_type', 'notification_channel', 'interrupt_id', 'resume_run_id', 'thread_id',
];
const only = (keys: string[], from: object) => Object.fromEntries(Object.entries(from).filter(([key, value]) => keys.includes(key) && value != null));

/** The columns of a row that change with the last of these events: `row_after` of the backend. Both are held to chat_rows.json. */
export function rowAfter(row: Pick<MessageRecord, 'message_type' | 'metadata'>, runId: string, events: SSEEvent[]): Partial<MessageRecord> | null {
  const event = events[events.length - 1];
  const saved = row.metadata!;
  const turn: Record<string, unknown> = { ...only(KEPT, saved), run_id: runId };
  if (turn.resume_run_id === runId) delete turn.resume_run_id;
  const said = event.message || 'An unexpected error occurred';
  const files = event.attachments?.length ? { response_attachments: event.attachments } : {};
  switch (event.type) {
    case 'done': {
      const results = events.filter((e) => e.type === 'chunk' && e.content && e.node !== '__system__').map((e) => e.content);
      let response = event.response ?? '';
      if (event.partial_results) {
        response = results.length
          ? [...results, response].join('\n\n')
          : response.replace(' Partial results from completed agents are included above.', '');
      }
      return {
        message_type: (event as { message_type?: string }).message_type ?? 'exchange', response,
        metadata: clean({ ...turn, response_attachments: event.attachments ?? [], run_summary: event.run_summary }),
      };
    }
    case 'terminated':
      return { message_type: 'terminated', response: event.message || STOPPED, metadata: { ...turn, ...files } };
    case 'route_proposal':
      return {
        message_type: 'route_proposal', response: '',
        metadata: { ...turn, matched_workflow: event.matched_workflow, alternatives: event.alternatives ?? [] },
      };
    case 'error': {
      const isReviewed = saved.resume_run_id === runId;
      if (isReviewed && event.code === 'no_question_waiting') return { metadata: { ...saved, closed_reason: said } };
      if (event.refused) return isReviewed ? null : { message_type: 'withdrawn', response: '', metadata: { ...turn, error: said } };
      return { message_type: 'error', response: `Error: ${said}`, metadata: { ...turn, error: said, ...files } };
    }
    default:
      return {
        message_type: 'clarifier', response: event.interrupt_prompt || 'Human input required',
        metadata: { ...turn, ...only(ASKED, event) },
      };
  }
}

const LAST = ['done', 'terminated', 'route_proposal', 'error', 'interrupt', 'interrupted', 'guard_pending'];

/** The server at the end of a run: the result is in the row before the last event is sent. */
export function write(runId: string, event: SSEEvent) {
  const events = [...(reports.get(runId) ?? []), event];
  reports.set(runId, events);
  const row = records.find(({ message_type: type, metadata: m }) =>
    ((type === 'pending' || event.type === 'interrupt') && m?.run_id === runId) || (type === 'clarifier' && m?.resume_run_id === runId));
  if (!row || !LAST.includes(event.type)) return;
  Object.assign(row, rowAfter(row, runId, events), event.workflow_name ? { workflow_name: event.workflow_name } : {});
}

export function open(
  id: string, onEvent: (e: never) => void, onError: (e: Error) => void, onConnection: (connection: Connection) => void = () => {},
) {
  const controller = new AbortController();
  // Like the real ones: nothing arrives once it is aborted.
  const alive = <A extends unknown[]>(act: (...args: A) => void) => (...args: A) => {
    if (!controller.signal.aborted) act(...args);
  };
  const show = alive(onEvent as (e: SSEEvent) => void);
  streams.push({
    id, controller, fail: alive(onError), connection: alive(onConnection),
    send: (event) => {
      write(id, event);
      show(event);
    },
  });
  return controller;
}

type Started = Omit<StartRunResponse, 'message_id'>;
interface Asked { query: string; savedIn?: SavedIn; attachments?: Attachment[]; by: object }

/** The server takes a turn: it is in the conversation with its run before the reply is sent. */
export function take(runId: string, { query, savedIn, attachments, by }: Asked): string | undefined {
  if (!savedIn?.conversation_id) return undefined;
  const taken = {
    message_type: 'pending', metadata: clean({ query_attachments: attachments ?? [], run_id: runId, started_at: new Date(), request_id: savedIn.request_id, ...by }),
  };
  const known = records.find((r) => r.id === savedIn.message_id);
  if (known) return Object.assign(known, taken).id;
  const id = `rec-${records.length + 1}`;
  records.push({
    id, chat_id: savedIn.conversation_id, query, response: '', order_number: records.length + 1, workflow_name: null,
    created_at: '2026-12-01T10:00:00Z', ...taken,
  });
  return id;
}

/** A request for a run. The test says how it is answered; an answer that is no refusal means that the server has taken it. */
function starts<A extends unknown[]>(asked: (...args: A) => Asked, reply?: (...args: A) => Promise<Started>) {
  const spy = vi.fn(reply as (...args: A) => Promise<StartRunResponse>);
  return new Proxy(spy, {
    apply: async (_spy, _this, args) => {
      const run = await spy(...(args as A));
      return run && { ...run, message_id: take(run.run_id, asked(...(args as A))) };
    },
  });
}

type Files = Attachment[] | undefined;
const ofAgent = async (_agent: string, _text: string, thread?: string) => ({ run_id: 'agent', thread_id: thread ?? 'thread-agent', status: 'queued' });

export const runs = {
  startRun: starts((workflow_id: string, query: string, _thread?: string, attachments?: Files, savedIn?: SavedIn) =>
    ({ query, attachments, savedIn, by: { workflow_id } })),
  resumeRun: starts((workflow_id: string, _thread: string, query: string, attachments?: Files, _question?: string, savedIn?: SavedIn) =>
    ({ query, attachments, savedIn, by: { workflow_id } })),
  withdrawRequest: vi.fn(),
  getRunStatus: vi.fn(),
  terminateRun: vi.fn(),
  followRun: vi.fn((id: string, onEvent: (e: never) => void, onError: (e: Error) => void, _ms?: number, _again?: () => void,
    onConnection?: (connection: Connection) => void) => open(id, onEvent, onError, onConnection)),
};

/** The search for a workflow, which the test leads. */
export const route = {
  startRoute: starts((query: string, attachments: Files, savedIn: SavedIn, options: object = {}) => {
    const { routing_context: _context, ...by } = options as Record<string, unknown>;
    return { query, attachments, savedIn, by };
  }, async () => ({ run_id: 'route', thread_id: 'thread-1', status: 'queued' })),
};

export const agents = {
  startAgentRun: starts((agent_id: string, query: string, _thread?: string, attachments?: Files, _question?: string, savedIn?: SavedIn) =>
    ({ query, attachments, savedIn, by: { agent_id } }), ofAgent),
  resumeAgentRun: starts((agent_id: string, _thread: string, decision: string, feedback?: string, _question?: string, savedIn?: SavedIn) =>
    ({ query: feedback ? `${decision}: ${feedback}` : decision, savedIn, by: { agent_id } }),
  async (_agent, thread_id) => ({ run_id: 'agent', thread_id, status: 'queued' })),
};

export function forget() {
  records.length = 0;
  streams.length = 0;
  reports.clear();
  localStorage.clear();
}
