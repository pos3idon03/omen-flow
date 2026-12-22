import { act } from '@testing-library/react';
import { vi } from 'vitest';
import type * as api from '../api/deepAgent';
import type { DeepAgentMessage, DeepAgentPlan, DeepAgentSSEEvent } from '../api/deepAgent';
import type { Connection } from '../api/sse';
import { keep } from './chatServer';

/**
 * The server of the plans: it keeps what is said, and what comes of it, as plan_conversation.py of the backend does.
 * Use it with `vi.mock('../api/deepAgent', async () => (await import('./planServer')).planApi)`.
 */
interface Run {
  id: string;
  kind: 'planning' | 'execution';
  origin?: string;
  events: DeepAgentSSEEvent[];
  status: string;
}
interface Follower {
  runId: string;
  onEvent: (event: DeepAgentSSEEvent) => void;
  onError: (err: Error) => void;
  onConnection: (connection: Connection) => void;
  controller: AbortController;
}

export const stored: { rows: DeepAgentMessage[]; status: string } = { rows: [], status: 'planning' };
export const runs = new Map<string, Run>();
export const followers: Follower[] = [];

export const planOf = (text: string): DeepAgentPlan => ({
  reasoning: text, steps: [{ step_number: 1, agent_id: 'a1', agent_name: 'Writer', description: text, expected_input: '' }],
});
export const refused = (status: number, message: string, code?: string) => Object.assign(new Error(message), { status, code, refused: true });

export function put(role: string, content: string, message_type = 'message', metadata?: Record<string, unknown>): DeepAgentMessage {
  const row = {
    id: `m${stored.rows.length}`, conversation_id: 'A', role, content, message_type, metadata, created_at: new Date().toISOString(),
  };
  stored.rows.push(row);
  return row;
}

function begin(kind: Run['kind'], origin?: string): string {
  const id = `run-${runs.size + 1}`;
  runs.set(id, { id, kind, origin, events: [], status: 'running' });
  return id;
}

const lastOf = (type: string) => [...stored.rows].reverse().find((m) => m.message_type === type);
const isAtWork = (run: Run) => run.status === 'running' && run.events[run.events.length - 1]?.type !== 'execution_paused';

type Row = Pick<DeepAgentMessage, 'role' | 'content' | 'message_type' | 'metadata'>;

/** What the server saves of the last of these events, before it tells it. It is held to plan_rows.json, as the backend is. */
export function rowsAfter(kind: Run['kind'], run_id: string, events: DeepAgentSSEEvent[], origin?: string): Row[] {
  const event = events[events.length - 1];
  const { type, step, message, questions, raw_output, attachments } = event;
  const agent_name = events.filter((e) => e.step === step && e.agent_name).pop()?.agent_name;
  const row = (role: string, content: unknown, message_type: string, metadata: object): Row[] =>
    [JSON.parse(JSON.stringify({ role, content: typeof content === 'string' ? content : JSON.stringify(content), message_type, metadata }))];
  if (type === 'plan') return row('assistant', event.plan, 'plan', { saves_approval: true, run_id, origin });
  if (type === 'clarification') return row('assistant', { message, questions }, 'message', { run_id });
  if (type === 'step_clarification') {
    return event.waits_for_reviewer ? [] : row('assistant', { message, questions, step }, 'message', { step, agent_name, run_id, attachments });
  }
  if (type === 'step_done') return row('assistant', event.result, 'step_result', { step, agent_name, raw_output, attachments });
  if (type === 'step_error') return row('system', `Step ${step} error: ${event.content}`, 'step_result', { step, error: true, attachments });
  if (kind === 'planning') {
    if (type === 'error') return row('system', event.content, 'message', { type: 'plan_error', run_id });
    if (type === 'terminated') return row('system', message, 'message', { type: 'plan_stopped', run_id });
    return [];
  }
  const { step_count, completed_count } = event;
  if (type === 'done') return row('assistant', event.summary, 'execution_done', { run_id, step_count, completed_count });
  if (type === 'terminated') return row('system', 'Run was cancelled by user.', 'execution_done', { run_id });
  if (type === 'error') return row('system', `Execution failed: ${event.content!.slice(0, 500)}`, 'execution_done', { run_id, error: true });
  return [];
}

/** Something happens on the server, whoever is connected. */
export async function happens(event: DeepAgentSSEEvent, runId = `run-${runs.size}`): Promise<void> {
  const run = runs.get(runId)!;
  run.events.push(event);
  rowsAfter(run.kind, run.id, run.events, run.origin).forEach((row) => put(row.role, row.content, row.message_type, row.metadata));
  if (['done', 'error', 'terminated'].includes(event.type)) run.status = event.type;
  await act(async () => followers.forEach((f) => f.runId === runId && !f.controller.signal.aborted && f.onEvent(event)));
}

/** The connection of each page that follows something. */
export const connect = (connection: Connection) =>
  act(async () => followers.forEach((f) => !f.controller.signal.aborted && f.onConnection(connection)));

const take = (row?: DeepAgentMessage) => {
  if (!row || row.metadata?.taken_by) throw refused(409, 'This plan does not wait any more.', 'plan_not_waiting');
  row.metadata = { ...row.metadata, taken_by: `run-${runs.size + 1}` };
};
const note = (run_id: string) => put('system', run_id, 'message', { type: 'run_id', run_id });

const SERVER: Partial<typeof api> = {
  createDeepAgentConversation: async () => ({ id: 'A', title: 'A', status: 'planning', messages: [] }),
  getDeepAgentConversation: async (id) => ({
    id, title: id, status: stored.status, messages: JSON.parse(JSON.stringify(stored.rows)),
    running_run_id: [...runs.values()].reverse().find(isAtWork)?.id ?? null,
  }),
  listRunningPlans: async () => {
    const run = [...runs.values()].reverse().find(isAtWork);
    return new Map(run ? [['A', run.id]] : []);
  },
  startPlanning: async (id, text, _request, options = {}) => {
    const run_id = begin('planning', options.origin);
    put('user', text, options.isFeedback ? 'plan_feedback' : 'message', {
      run_id, ...(options.attachments?.length ? { query_attachments: options.attachments } : {}),
    });
    const row = options.chatConversationId && keep(options.chatConversationId, {
      query: text, message_type: 'message', metadata: { query_attachments: options.attachments ?? [], plan_id: id },
    });
    return { run_id, status: 'queued', message_id: row ? row.id : null };
  },
  startDeepAgentRun: async () => {
    const plan = lastOf('plan');
    if (plan && stored.rows.slice(stored.rows.indexOf(plan)).some((m) => m.role === 'user')) take();
    take(plan);
    const run_id = begin('execution');
    put('system', 'Plan approved.', 'message', { type: 'plan_approved' });
    note(run_id);
    return { run_id, status: 'queued' };
  },
  resumeDeepAgentRun: async (_plan, _id, _intent, step, answer, _context, _origin, _request, askedBy) => {
    const question = [...stored.rows].reverse().find((m) => m.metadata?.step === step && m.message_type === 'message');
    take(askedBy && question?.metadata?.run_id !== askedBy ? undefined : question);
    const run_id = begin('execution');
    put('user', answer);
    note(run_id);
    return { run_id, status: 'queued' };
  },
  subscribeDeepAgentRunEvents: (runId, onEvent, onError, onConnection) => {
    const controller = new AbortController();
    followers.push({ runId, onEvent, onError, onConnection, controller });
    onConnection('open');
    // As the real one: from the first event on, and not before this function has returned.
    void Promise.resolve().then(() => runs.get(runId)?.events.forEach((event) => !controller.signal.aborted && onEvent(event)));
    return controller;
  },
  getDeepAgentRunStatus: async (run_id) => {
    const run = runs.get(run_id);
    return { run_id, status: run?.status ?? 'pending', last_event_id: '1-0', last_event: run?.events[run.events.length - 1] };
  },
  terminateDeepAgentRun: async (run_id) => ({ terminated: true, run_id, outcome: 'stopping', message: 'Stopping.' }),
  dismissDeepAgentPlan: async () => void put('system', 'Plan dismissed.', 'message', { type: 'plan_dismissed' }),
};

export const planApi = Object.fromEntries(Object.keys(SERVER).map((name) => [name, vi.fn()])) as unknown as {
  [Name in keyof typeof SERVER]-?: ReturnType<typeof vi.fn>;
};

/** A new server, in `beforeEach`: it does what is above again, whatever a test has changed. */
export function restart(): void {
  Object.assign(stored, { rows: [], status: 'planning' });
  runs.clear();
  followers.length = 0;
  Object.entries(SERVER).forEach(([name, does]) => planApi[name as keyof typeof SERVER].mockReset().mockImplementation(does as never));
}
