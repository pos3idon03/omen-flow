import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act } from '@testing-library/react';
import { terminateRun } from '../api/runs';
import { useChatStore } from '../stores/chatStore';
import { guardEvent, RUN_OF_ROW } from './approvalRow';
import { AGENT_CONVERSATION, contents, openPage } from './chatPage';
import { forget, history, last, write } from './chatServer';
import type { Attachment, SSEEvent } from '../types/execution';

vi.mock('../api/history', async () => (await import('./chatServer')).history);
vi.mock('../api/runs', async () => (await import('./chatServer')).runs);
vi.mock('../api/agents', async () => (await import('./chatServer')).agents);
vi.mock('../api/approvals', () => ({ listApprovals: async () => ({ to_give: [], to_receive: [], done: [] }) }));
vi.mock('../api/chat', () => ({ uploadAttachment: vi.fn(), terminateThread: vi.fn(), startRoute: vi.fn(), generateChatTitle: vi.fn().mockResolvedValue('Title') }));
vi.mock('../api/observability', () => ({ fetchWorkflowAvgDuration: async () => ({}) }));
vi.mock('../api/evaluations', () => ({ pollEvaluation: async () => null }));

const cv: Attachment = {
  file_url: '/api/storage/v1/object/sign/attachments/agent-outputs/t1/cv.docx?token=old', storage_path: 'agent-outputs/t1/cv.docx',
  file_type: 'document', mime_type: 'application/msword', original_name: 'cv.docx',
};
const ENDS: [string, SSEEvent, string][] = [
  ['failed', { type: 'error', message: 'No.', attachments: [cv] }, 'system: Error: No.'],
  ['was stopped', { type: 'terminated', message: 'Stopped.', attachments: [cv] }, 'system: Stopped.'],
];
const WAITS: SSEEvent = {
  type: 'interrupt', ...guardEvent({ to: 'board' }), notification_channel: 'approvals_page', resume_run_id: RUN_OF_ROW,
};
const files = () => useChatStore.getState().conversations[0].messages.map((m) => m.attachments).filter((f) => f?.length);
const send = (event: SSEEvent) => act(async () => last().send(event));

describe('the files of a run that ended without an answer', () => {
  beforeEach(async () => {
    vi.clearAllMocks();
    forget();
    await openPage(AGENT_CONVERSATION);
    await act(async () => { await useChatStore.getState().sendMessage('Write it'); });
  });

  it.each(ENDS)('are there at once and once, also after a reload, when it %s', async (_how, event, text) => {
    await send(event);
    expect(contents()).toEqual(['user: Write it', text]);
    expect(files()).toEqual([[cv]]);
    await act(async () => { await useChatStore.getState().switchConversation('c1'); });
    expect(files()).toEqual([[cv]]);
    await act(() => openPage(AGENT_CONVERSATION));
    expect(contents()).toEqual(['user: Write it', text]);
    expect(files()).toEqual([[cv]]);
  });

  it.each(ENDS)('are there when it went on after a reviewer and then %s', async (_how, event, text) => {
    await send(WAITS);
    expect(last().id).toBe(RUN_OF_ROW);
    await send({ type: 'chunk', node: 'Writer' });
    await send(event);
    expect(contents()).toEqual(['user: Write it', text]);
    expect(files()).toEqual([[cv]]);
  });

  it('are there when it was stopped while it waited: the row says it, not an event', async () => {
    await send(WAITS);
    vi.mocked(terminateRun).mockImplementation(async () => {
      write(RUN_OF_ROW, { type: 'terminated', message: 'Stopped.', attachments: [cv] });
      return { terminated: true, outcome: 'ended', message: '', thread_id: 't' } as never;
    });
    // The row asks nothing any more.
    history.closeQuestion.mockRejectedValueOnce(Object.assign(new Error('This message does not wait for an answer.'), { status: 409 }));
    await act(async () => { await useChatStore.getState().stopExecution(); });
    await vi.waitFor(() => expect(contents()).toEqual(['user: Write it', 'system: Stopped.']));
    expect(files()).toEqual([[cv]]);
  });
});
