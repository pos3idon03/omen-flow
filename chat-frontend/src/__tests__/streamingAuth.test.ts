import { describe, it, expect, beforeEach, afterEach, vi, type MockInstance } from 'vitest';
import { AUTH_TOKEN_KEY } from '../constants/auth';
import { getAuthHeaders } from '../api/client';
import { resumeAgentChat, streamAgentChat } from '../api/agents';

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

function mockFetchStream() {
  const stream = new ReadableStream({
    start(controller) {
      controller.enqueue(new TextEncoder().encode('data: {"type":"done"}\n'));
      controller.close();
    },
  });
  return vi.spyOn(globalThis, 'fetch').mockResolvedValue(
    new Response(stream, { status: 200 }),
  );
}

function extractHeaders(spy: MockInstance): Record<string, string> {
  const [, init] = spy.mock.calls[0] as [string, RequestInit];
  return init.headers as Record<string, string>;
}

describe('streaming functions send Authorization header', () => {
  let fetchSpy: MockInstance;

  beforeEach(() => {
    localStorage.clear();
    localStorage.setItem(AUTH_TOKEN_KEY, 'test-token');
    fetchSpy = mockFetchStream();
  });

  afterEach(() => {
    fetchSpy.mockRestore();
  });

  const ignore = () => {};
  const bodyOf = () => JSON.parse((fetchSpy.mock.calls[0][1] as RequestInit).body as string);

  it('streamAgentChat sends the Bearer token, and no question with a new request', async () => {
    const ctrl = streamAgentChat('a1', 'hi', ignore, ignore, ignore, 't1');
    expect(fetchSpy.mock.calls[0][0]).toContain('/agents/a1/chat/stream');
    expect(extractHeaders(fetchSpy)['Authorization']).toBe('Bearer test-token');
    expect(bodyOf()).toEqual({ message: 'hi', thread_id: 't1', attachments: [] });
    ctrl.abort();
  });

  it('resumeAgentChat names the question that it answers', async () => {
    const ctrl = resumeAgentChat('a1', 't1', 'rejected', 'shorter', ignore, ignore, ignore, 'i1');
    expect(fetchSpy.mock.calls[0][0]).toContain('/agents/a1/chat/t1/resume');
    expect(extractHeaders(fetchSpy)['Authorization']).toBe('Bearer test-token');
    expect(bodyOf()).toEqual({ decision: 'rejected', feedback: 'shorter', interrupt_id: 'i1' });
    ctrl.abort();
  });

  it('gives the sentence, the code and the question of a refusal', async () => {
    const body = { detail: 'Read it first.', code: 'question_not_shown', question: { interrupt_id: 'i2' } };
    fetchSpy.mockResolvedValue(new Response(JSON.stringify(body), { status: 409 }));
    const failed = vi.fn();
    streamAgentChat('a1', 'yes', ignore, failed, ignore, 't1');
    await vi.waitFor(() => expect(failed).toHaveBeenCalled());
    expect(failed.mock.calls[0][0]).toMatchObject({
      message: 'Read it first.', status: 409, code: 'question_not_shown', question: { interrupt_id: 'i2' },
    });
  });
});
