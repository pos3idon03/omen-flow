import { AxiosError, type AxiosAdapter, type InternalAxiosRequestConfig } from 'axios';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import apiClient from '../api/client';
import * as authApi from '../api/auth';
import gatewayClient from '../api/gatewayClient';
import { followEvents, streamPost } from '../api/sse';
import { AUTH_TOKEN_KEY } from '../constants/auth';
import { useAuthStore } from '../stores/authStore';
import { endedAt } from '../utils/signInEnd';

const ANN = { id: 'u1', username: 'ann' } as never;
const replace = vi.fn();
/** Each request that arrives: its address and token. */
let arrived: string[];
/** Tokens that count. */
let valid: Set<string>;
/** How the gateway answers the question for a new token. */
let renewal: () => Promise<object>;
/** The status for a token that counts. */
let status: number;

const token = () => localStorage.getItem(AUTH_TOKEN_KEY);
const asked = (url: string) => arrived.filter((line) => line.startsWith(`${url} `));
const statusFor = (url: string, header: unknown) => {
  const sent = String(header).replace('Bearer ', '');
  arrived.push(`${url} ${sent}`);
  return valid.has(sent) ? status : 401;
};
const adapter: AxiosAdapter = async (config: InternalAxiosRequestConfig) => {
  const found = statusFor(config.url!, config.headers.Authorization);
  const response = { status: found, data: {}, statusText: '', headers: {}, config };
  if (config.url === '/auth/me') return { ...response, status: 200, data: await renewal() };
  if (found === 200) return response;
  throw new AxiosError('Refused', undefined, config, null, response);
};
const refuse = (code: number) => () => Promise.reject(Object.assign(new Error('No'), { response: { status: code, data: {} }, config: { url: '/auth/me' } }));

/** Each way in which a page asks the server. The promise ends with the answer. */
const WAYS: [string, string, () => Promise<unknown>][] = [
  ['a request', '/agents', () => apiClient.get('/agents')],
  ['a request to the gateway', '/admin/users', () => gatewayClient.get('/admin/users')],
  ['a message to an agent', '/agents/a/chat', () => new Promise<void>((done, fail) => {
    streamPost('/agents/a/chat', {}, vi.fn(), fail, done);
  })],
  ['the events of a run', '/runs/r/events', () => new Promise<void>((done, fail) => {
    followEvents('/runs/r/events', { onEvent: () => done(), onError: fail, onDone: done, isLast: () => true });
  })],
];

beforeEach(() => {
  arrived = [];
  valid = new Set(['new']);
  status = 200;
  renewal = async () => ({ user: ANN, access_token: 'new' });
  replace.mockClear();
  apiClient.defaults.adapter = adapter;
  gatewayClient.defaults.adapter = adapter;
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (url, init) => {
    const path = new URL(String(url), 'http://localhost').pathname.replace(/^\/api/, '');
    const found = statusFor(path, (init!.headers as Record<string, string>).Authorization);
    return new Response(found === 200 ? 'data: {"type":"done"}\n' : '{}', { status: found });
  });
  vi.stubGlobal('location', { replace, href: 'http://localhost/threads/7', origin: 'http://localhost', pathname: '/threads/7' });
  useAuthStore.getState().setSession('old', ANN);
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  localStorage.clear();
  sessionStorage.clear();
});

describe('a token that has run out', () => {
  it.each(WAYS)('is renewed, and nobody notices: %s', async (_what, url, ask) => {
    await ask();
    expect(asked(url)).toEqual([`${url} old`, `${url} new`]);
    expect(token()).toBe('new');
    expect(useAuthStore.getState().accessToken).toBe('new');
    expect(replace).not.toHaveBeenCalled();
  });

  it('is renewed once for all that find it out at the same time', async () => {
    await Promise.all(WAYS.map(([, , ask]) => ask()));
    expect(asked('/auth/me')).toHaveLength(1);
  });

  it('is not renewed when another tab has done it', async () => {
    const asking = apiClient.get('/agents');
    localStorage.setItem(AUTH_TOKEN_KEY, 'new');
    await asking;
    expect(asked('/auth/me')).toHaveLength(0);
  });

  it('is sent with the same file again', async () => {
    const bodies: unknown[] = [];
    apiClient.defaults.adapter = (config) => {
      bodies.push(config.data);
      return adapter(config);
    };
    const form = new FormData();
    form.append('file', new File(['x'], 'a.pdf'));
    await apiClient.post('/attachments/upload', form, { headers: { 'Content-Type': 'multipart/form-data' } });
    expect(bodies).toEqual([form, form]);
    expect(bodies[1]).toBeInstanceOf(FormData);
  });

  it('does not ask for ever when the new one is refused too', async () => {
    valid.clear();
    await expect(apiClient.get('/agents')).rejects.toMatchObject({ status: 401 });
    expect(arrived).toEqual(['/agents old', '/auth/me old', '/agents new']);
  });

  it.each([['away', () => Promise.reject(new Error('Network Error'))], ['broken', refuse(500)]])(
    'signs nobody out while the gateway is %s', async (_how, answer) => {
      renewal = answer;
      await expect(apiClient.get('/agents')).rejects.toThrow();
      await new Promise((resolve) => { setTimeout(resolve, 150); });
      expect(token()).toBe('old');
      expect(replace).not.toHaveBeenCalled();
    },
  );

  it('does not come back after somebody has signed out meanwhile', async () => {
    renewal = async () => {
      useAuthStore.getState().clearSession();
      return { user: ANN, access_token: 'new' };
    };
    await expect(apiClient.get('/agents')).rejects.toThrow();
    expect(token()).toBeNull();
    expect(useAuthStore.getState().user).toBeNull();
  });
});

describe('a sign-in that has ended', () => {
  beforeEach(() => { renewal = refuse(401); });

  it.each(WAYS)('leads to the sign-in page, and the old token is gone: %s', async (_what, _url, ask) => {
    await expect(ask()).rejects.toMatchObject({ status: 401 });
    await vi.waitFor(() => expect(replace).toHaveBeenCalledWith('/signin'));
    expect(token()).toBeNull();
    expect(useAuthStore.getState().user).toBeNull();
    expect(endedAt()).toBe('/threads/7');
  });

  it('leads there once, however many requests find out', async () => {
    await Promise.allSettled([...WAYS, ...WAYS].map(([, , ask]) => ask()));
    await new Promise((resolve) => { setTimeout(resolve, 250); });
    expect(replace).toHaveBeenCalledTimes(1);
  });

  it.each(WAYS)('is not meant when somebody may not do a thing: %s', async (_what, _url, ask) => {
    valid.add('old');
    status = 403;
    await expect(ask()).rejects.toMatchObject({ status: 403 });
    expect(asked('/auth/me')).toHaveLength(0);
    expect(token()).toBe('old');
  });

  it('is not meant by a wrong password on the sign-in page', async () => {
    await expect(authApi.login('a@x.com', 'wrong')).rejects.toMatchObject({ status: 401 });
    expect(asked('/auth/me')).toHaveLength(0);
  });

  it('goes on here after the person has changed what ends the others', async () => {
    gatewayClient.defaults.adapter = async (config) => (
      { status: 200, data: { detail: 'ok', access_token: `after ${config.url}` }, statusText: '', headers: {}, config });
    for (const [change, url] of [
      [() => authApi.changePassword('a', 'b'), '/auth/change-password'],
      [() => authApi.verifySetup2FA('1'), '/auth/2fa/verify-setup'],
      [() => authApi.disable2FA('a'), '/auth/2fa'],
    ] as const) {
      await change();
      expect(token()).toBe(`after ${url}`);
    }
  });
});
