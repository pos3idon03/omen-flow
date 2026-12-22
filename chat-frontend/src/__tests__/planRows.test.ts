import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { DeepAgentMessage, DeepAgentSSEEvent } from '../api/deepAgent';
import { useDeepAgentStore } from '../stores/deepAgentStore';
import { happens, planOf, restart, rowsAfter } from './planServer';

vi.mock('../api/deepAgent', async () => (await import('./planServer')).planApi);
vi.mock('../api/approvals', () => ({ listApprovals: async () => ({ to_give: [], to_receive: [], done: [] }) }));

interface Case {
  name: string;
  kind: 'planning' | 'execution';
  events: DeepAgentSSEEvent[];
  rows: Pick<DeepAgentMessage, 'role' | 'message_type' | 'content' | 'metadata'>[];
}

// The tests of the backend assert the same cases: what it saves is what this page reads.
const { cases } = JSON.parse(
  readFileSync(resolve(__dirname, '../../../workflow-builder-backend/tests/fixtures/plan_rows.json'), 'utf8'),
) as { cases: Case[] };

const s = () => useDeepAgentStore.getState();
const parsed = (text: string) => { try { return JSON.parse(text); } catch { return text; } };
const isEnd = (m: { messageType: string }) => m.messageType === 'execution_done';
const shown = () => ({
  planStatus: s().planStatus,
  running: s().running,
  waiting: s().waiting?.threadId,
  pausedExecution: s().pausedExecution,
  currentPlan: s().currentPlan,
  messages: s().messages.filter((m) => !isEnd(m)).map(({ role, content, messageType, plan, questions, rawOutput, metadata }) =>
    ({
      role, content, messageType, plan, questions, attachments: metadata?.attachments,
      // The row of a question does not keep it.
      rawOutput: messageType === 'step_clarification' ? undefined : rawOutput,
    })),
});

beforeEach(() => {
  restart();
  useDeepAgentStore.setState(useDeepAgentStore.getInitialState(), true);
});

describe.each(cases)('the rows of a plan: $name', ({ kind, events, rows }) => {
  it('are the same on the server of these tests', () => {
    const saved = events.flatMap((_, at) => rowsAfter(kind, 'r1', events.slice(0, at + 1)));
    const read = (row: (typeof rows)[number]) => ({ ...row, content: parsed(row.content) });
    expect(saved.map(read)).toEqual(rows.map(read));
  });

  it('say after a reload what the events have said', async () => {
    await s().sendMessage('Do it');
    if (kind === 'execution') {
      await vi.waitFor(() => expect(s().runId).toBe('run-1'));
      await happens({ type: 'plan', plan: planOf('Do it') });
      await s().approvePlan();
    } else await vi.waitFor(() => expect(s().runId).toBe('run-1'));
    for (const event of events) await happens(event);
    const live = shown();
    const { error } = s();
    const end = s().messages.find(isEnd);

    useDeepAgentStore.setState(useDeepAgentStore.getInitialState(), true);
    await s().loadConversation('A');
    await vi.waitFor(() => expect(shown()).toEqual(live));
    const endAfter = s().messages.find(isEnd);
    // A failure is told beside the messages while the page is open, and is the last of them after a reload.
    if (kind === 'execution' && error) expect(endAfter?.content).toBe(`Execution failed: ${error}`);
    else expect(endAfter?.role).toBe(end?.role);
  });
});
