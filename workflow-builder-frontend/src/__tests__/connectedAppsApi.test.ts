import { beforeEach, expect, it, vi } from 'vitest';
import apiClient from '../api/client';
import { getAppOffer, getAppScopes, listAvailableApps, saveAppScopes, turnOnApp } from '../api/connectedApps';

vi.mock('../api/client', () => ({ default: { get: vi.fn(), put: vi.fn() } }));

beforeEach(() => vi.clearAllMocks());

it('asks the addresses of the server for adding an app', async () => {
  const { signal } = new AbortController();
  vi.mocked(apiClient.get).mockResolvedValue({ data: { apps: ['app'], scopes: ['read'] } });
  expect(await listAvailableApps('no', signal)).toEqual(['app']);
  expect(await getAppScopes('notion', signal)).toEqual(['read']);
  await getAppOffer('notion', signal);
  expect(vi.mocked(apiClient.get).mock.calls).toEqual([
    ['/connected-apps/available', { params: { search: 'no' }, signal }],
    ['/connected-apps/notion/scopes', { signal }],
    ['/connected-apps/notion/actions', { signal }],
  ]);
  await saveAppScopes('notion', ['read']);
  await turnOnApp('notion', ['A'], ['read']);
  expect(vi.mocked(apiClient.put).mock.calls).toEqual([
    ['/connected-apps/notion/scopes', { scopes: ['read'] }],
    ['/connected-apps/notion', { actions: ['A'], scopes: ['read'] }],
  ]);
});
