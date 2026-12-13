import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import apiClient from '../api/client';
import gatewayClient from '../api/gatewayClient';
import { followEvents, streamPost } from '../api/sse';
import { AUTH_TOKEN_KEY } from '../constants/auth';
import { useAuthStore } from '../stores/authStore';

const replace = vi.fn();
const refusedWith = (status: number) => () =>
  Promise.reject(Object.assign(new Error('Refused'), { response: { status, data: {} } }));

/** Each way in which a page asks the server, when the server answers with this status. */
const WAYS: [string, (status: number) => void][] = [
  ['a request', (status) => { apiClient.get('/agents', { adapter: refusedWith(status) }).catch(() => {}); }],
  ['a request to the gateway', (status) => { gatewayClient.get('/admin/users', { adapter: refusedWith(status) }).catch(() => {}); }],
  ['a message to an agent', (status) => {
    vi.mocked(fetch).mockResolvedValue(new Response('{}', { status }));
    streamPost('/agents/a/chat', {}, vi.fn(), vi.fn(), vi.fn());
  }],
  ['the events of a run', (status) => {
    vi.mocked(fetch).mockResolvedValue(new Response('{}', { status }));
    followEvents('/runs/r/events', { onEvent: vi.fn(), onError: vi.fn(), onDone: vi.fn(), isLast: () => false });
  }],
];

describe('a sign-in that has expired', () => {
  beforeEach(() => {
    replace.mockClear();
    vi.spyOn(globalThis, 'fetch');
    vi.stubGlobal('location', { replace, href: 'http://localhost/', origin: 'http://localhost' });
    useAuthStore.getState().setSession('old-token', { id: 'u1', username: 'ann' } as never);
  });
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
    localStorage.clear();
  });

  it.each(WAYS)('leads to the sign-in page, and the old token is gone, when it is %s', async (_what, ask) => {
    ask(401);
    await vi.waitFor(() => expect(replace).toHaveBeenCalledWith('/signin'));
    expect(localStorage.getItem(AUTH_TOKEN_KEY)).toBeNull();
    expect(useAuthStore.getState().user).toBeNull();
  });

  it.each(WAYS)('is not meant when somebody may not do a thing: %s', async (_what, ask) => {
    ask(403);
    await new Promise((resolve) => { setTimeout(resolve, 0); });
    expect(replace).not.toHaveBeenCalled();
    expect(localStorage.getItem(AUTH_TOKEN_KEY)).toBe('old-token');
  });
});
