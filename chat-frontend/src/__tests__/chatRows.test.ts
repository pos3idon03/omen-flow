import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { MessageRecord } from '../api/history';
import type { SSEEvent } from '../types/execution';
import { useChatStore } from '../stores/chatStore';
import { AGENT_CONVERSATION, CONVERSATION, openPage } from './chatPage';
import { forget, last, records, rowAfter } from './chatServer';

vi.mock('../api/history', async () => (await import('./chatServer')).history);
vi.mock('../api/runs', async () => (await import('./chatServer')).runs);
vi.mock('../api/agents', async () => (await import('./chatServer')).agents);
vi.mock('../api/approvals', () => ({ listApprovals: async () => ({ to_give: [], to_receive: [], done: [] }) }));
vi.mock('../api/observability', () => ({ fetchWorkflowAvgDuration: async () => ({}) }));
vi.mock('../api/evaluations', () => ({ pollEvaluation: async () => null }));

interface Case {
  name: string;
  row: Pick<MessageRecord, 'message_type' | 'response' | 'metadata' | 'workflow_name'>;
  run_id: string;
  events: SSEEvent[];
  saved: Partial<MessageRecord> | null;
}

// The tests of the backend assert the same cases: what it saves is what this page reads.
const { cases } = JSON.parse(
  readFileSync(resolve(__dirname, '../../../workflow-builder-backend/tests/fixtures/chat_rows.json'), 'utf8'),
) as { cases: Case[] };

const shown = () => useChatStore.getState().conversations[0].messages.map(({ role, content, attachments, runSummary, closedReason, proposal, question }) => ({
  role, content, attachments, runSummary, closedReason, proposal, asks: question && { id: question.id, forReviewer: question.forReviewer, runId: question.runId },
}));

beforeEach(forget);

describe.each(cases)('the row of a chat: $name', ({ row, run_id, events, saved }) => {
  it('is the same on the server of these tests', () => {
    expect(rowAfter(row, run_id, events)).toEqual(saved);
  });

  it('says after a reload what the events have said', async () => {
    records.push({ ...structuredClone(row), id: 'm1', chat_id: 'c1', query: 'Do it', order_number: 1, created_at: '2026-01-01T10:00:00Z' });
    const conversation = row.metadata?.agent_id ? AGENT_CONVERSATION : CONVERSATION;
    await openPage(conversation);
    expect(last().id).toBe(run_id);
    events.forEach((event) => last().send(event));
    const { returned } = useChatStore.getState();
    const before = shown();
    await openPage(conversation);
    if (records[0].message_type !== 'withdrawn') {
      expect(before).toEqual(shown());
      return;
    }
    // What the server did not take is in the box of the page that was open. After a reload only its row has it.
    expect(before).toEqual([]);
    expect(returned?.text).toBe('Do it');
    expect(shown().map((m) => m.content)).toEqual(['Do it', `Not started: ${records[0].metadata!.error}`]);
  });
});
