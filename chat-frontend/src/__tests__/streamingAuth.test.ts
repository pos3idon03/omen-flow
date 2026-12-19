import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { AUTH_TOKEN_KEY } from '../constants/auth';
import apiClient, { getAuthHeaders } from '../api/client';
import { resumeAgentRun, startAgentRun } from '../api/agents';
import { streamPost } from '../api/sse';

describe('getAuthHeaders', () => {
  beforeEach(() => localStorage.clear());

  it('includes Content-Type but no Authorization when no token stored', () => {
    const h = getAuthHeaders();
    expect(h).toEqual({ 'Content-Type': 'application/json' });
    expect(h).not.toHaveProperty('Authorization');
  });

  it('includes Authorization when token exists', () => {
    localStorage.setItem(AUTH_TOKEN_KEY, 'my-jwt');
    const h = getAuthHeaders();
    expect(h).toEqual({
      'Content-Type': 'application/json',
      Authorization: 'Bearer my-jwt',
    });
  });
});

describe('what an agent is asked to do', () => {
  const adapter = apiClient.defaults.adapter;
  const sent = vi.fn();

  beforeEach(() => {
    sent.mockReset();
    localStorage.setItem(AUTH_TOKEN_KEY, 'test-token');
    apiClient.defaults.adapter = async (config) => {
      sent(config.url, JSON.parse(config.data), config.headers.Authorization);
      return { data: { run_id: 'r' }, status: 200, statusText: 'OK', headers: {}, config };
    };
  });
  afterEach(() => { apiClient.defaults.adapter = adapter; });

  it('is a run, with the row it is kept in and no question with a new request', async () => {
    expect(await startAgentRun('a1', 'hi', 't1', undefined, undefined, { conversation_id: 'c1' })).toEqual({ run_id: 'r' });
    expect(sent).toHaveBeenCalledWith(
      '/agents/a1/chat/start', { message: 'hi', thread_id: 't1', attachments: [], conversation_id: 'c1' }, 'Bearer test-token',
    );
  });

  it('names the question that an answer is for', async () => {
    await resumeAgentRun('a1', 't1', 'rejected', 'shorter', 'i1', { conversation_id: 'c1' });
    expect(sent).toHaveBeenCalledWith(
      '/agents/a1/chat/t1/resume', { decision: 'rejected', feedback: 'shorter', interrupt_id: 'i1', conversation_id: 'c1' }, 'Bearer test-token',
    );
  });
});

it('a refused stream gives the sentence, the code and the question', async () => {
  const body = { detail: 'Read it first.', code: 'question_not_shown', question: { interrupt_id: 'i2' } };
  const spy = vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response(JSON.stringify(body), { status: 409 }));
  const failed = vi.fn();
  streamPost('/x', {}, () => {}, failed, () => {});
  await vi.waitFor(() => expect(failed).toHaveBeenCalled());
  expect(failed.mock.calls[0][0]).toMatchObject({
    message: 'Read it first.', status: 409, code: 'question_not_shown', question: { interrupt_id: 'i2' },
  });
  spy.mockRestore();
});
