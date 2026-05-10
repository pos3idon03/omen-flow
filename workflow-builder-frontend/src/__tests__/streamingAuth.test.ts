import { describe, it, expect, beforeEach, afterEach, vi, type MockInstance } from 'vitest';
import { AUTH_TOKEN_KEY } from '../constants/auth';
import { getAuthHeaders } from '../api/client';
import { streamAgentChat, streamAgentPlanner } from '../api/agents';
import { streamExecution } from '../api/execution';
import { streamNodeTest } from '../api/nodes';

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

  it('streamAgentChat sends Bearer token', async () => {
    const ctrl = streamAgentChat('a1', 'hi', null, [], () => {}, () => {}, () => {});
    await vi.waitFor(() => expect(fetchSpy).toHaveBeenCalled());
    expect(extractHeaders(fetchSpy)['Authorization']).toBe('Bearer test-token');
    ctrl.abort();
  });

  it('streamExecution sends Bearer token', async () => {
    const ctrl = streamExecution('w1', { message: 'go' }, () => {}, () => {}, () => {});
    await vi.waitFor(() => expect(fetchSpy).toHaveBeenCalled());
    expect(extractHeaders(fetchSpy)['Authorization']).toBe('Bearer test-token');
    ctrl.abort();
  });

  it('streamNodeTest sends Bearer token', async () => {
    const ctrl = streamNodeTest('w1', 'n1', 'test', [], () => {}, () => {}, () => {});
    await vi.waitFor(() => expect(fetchSpy).toHaveBeenCalled());
    expect(extractHeaders(fetchSpy)['Authorization']).toBe('Bearer test-token');
    ctrl.abort();
  });

  it('streamAgentPlanner sends Bearer token', async () => {
    const ctrl = streamAgentPlanner(
      { intent: 'plan an agent', conversation_history: [] },
      () => {},
      () => {},
      () => {},
    );
    await vi.waitFor(() => expect(fetchSpy).toHaveBeenCalled());
    expect(extractHeaders(fetchSpy)['Authorization']).toBe('Bearer test-token');
    ctrl.abort();
  });
});
