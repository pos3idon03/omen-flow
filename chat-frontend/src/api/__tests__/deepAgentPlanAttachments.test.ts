import { beforeEach, describe, expect, it, vi } from 'vitest';
import apiClient from '../client';
import { resumeDeepAgentRun, startPlanning } from '../deepAgent';

vi.mock('../client', () => ({ default: { post: vi.fn() } }));

const FILE = { file_url: 'u', file_type: 'pdf' as const, mime_type: 'application/pdf', original_name: 'doc.pdf', storage_path: 'p' };
const body = () => vi.mocked(apiClient.post).mock.calls[0][1];

beforeEach(() => vi.mocked(apiClient.post).mockReset().mockResolvedValue({ data: {} }));

describe('startPlanning', () => {
  it('sends the files of the message, and what may be used', async () => {
    await startPlanning('c1', 'Sum it up', 'request-1', { agentIds: ['a1'], origin: 'free_planning', attachments: [FILE] });
    expect(body()).toEqual({
      intent: 'Sum it up', conversation_id: 'c1', request_id: 'request-1', origin: 'free_planning', agent_ids: ['a1'], attachments: [FILE],
    });
  });

  it('leaves out what there is none of, and says when it is about the plan', async () => {
    await startPlanning('c1', 'Shorter', 'request-1', { isFeedback: true, attachments: [] });
    expect(body()).toEqual({
      intent: 'Shorter', conversation_id: 'c1', request_id: 'request-1', origin: 'deep_agent', message_type: 'plan_feedback',
    });
  });

  it('names the chat that the plan is for', async () => {
    await startPlanning('c1', 'Sum it up', 'request-1', { chatConversationId: 'chat-1' });
    expect(body()).toMatchObject({ conversation_id: 'c1', chat_conversation_id: 'chat-1' });
  });
});

it('an answer to a paused plan names the run that has asked', async () => {
  await resumeDeepAgentRun({ reasoning: '', steps: [] }, 'c1', 'Plan it', 2, 'Athens', 'So far', undefined, 'request-1', 'run-1');
  expect(body()).toMatchObject({ resume_from_step: 2, user_answer: 'Athens', request_id: 'request-1', asked_by: 'run-1' });
});
