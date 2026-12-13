import { beforeEach, expect, it } from 'vitest';
import type { StoreApi } from 'zustand';
import { persistActiveRun } from '../stores/activeRun';
import { useAuthStore } from '../stores/authStore';
import { useChatStore } from '../stores/chatStore';

const OF_ANN = 'of-ann';
/** Of the page, not of the person. */
const OF_THE_PAGE = new Set(['useUIStore']);

const stores = Object.values(import.meta.glob<Record<string, StoreApi<object>>>('../stores/*.ts', { eager: true }))
  .flatMap((module) => Object.entries(module))
  .filter(([name, store]) => /^use\w+Store$/.test(name) && typeof store.getState === 'function' && !OF_THE_PAGE.has(name));

/** Something of the person in each place of this kind. */
function filled(value: unknown): unknown {
  if (Array.isArray(value)) return [{ id: OF_ANN }];
  if (value === null || typeof value === 'string') return OF_ANN;
  if (typeof value === 'object' && Object.getPrototypeOf(value) === Object.prototype) return { [OF_ANN]: OF_ANN };
  return value;
}

beforeEach(() => {
  localStorage.clear();
  sessionStorage.clear();
});

it('leaves nothing of the person in any store, so that the next one sees none of it', () => {
  expect(stores.length).toBeGreaterThan(4);
  for (const [, store] of stores) {
    const data = Object.entries(store.getInitialState()).filter(([key, v]) => typeof v !== 'function' && key !== 'controller');
    store.setState(Object.fromEntries(data.map(([key, value]) => [key, filled(value)])));
  }
  useAuthStore.getState().clearSession();
  const left = stores.filter(([, store]) => JSON.stringify(store.getState()).includes(OF_ANN)).map(([name, store]) =>
    [name, Object.entries(store.getState()).filter(([, v]) => JSON.stringify(v)?.includes(OF_ANN)).map(([key]) => key)]);
  expect(left).toEqual([]);
});

it('leaves nothing in the browser either: no token, no run, no proposal', () => {
  useAuthStore.getState().setSession('token', { id: OF_ANN } as never);
  persistActiveRun({ conversationId: 'c1', runId: 'r1', message: OF_ANN });
  useChatStore.setState({ pendingRouteMatch: { conversationId: 'c1', userMessage: OF_ANN, alternatives: [] } as never });
  useChatStore.getState().rejectWorkflow('Not this one');
  expect(localStorage).toHaveLength(3);
  useAuthStore.getState().clearSession();
  expect(localStorage).toHaveLength(0);
  expect(sessionStorage).toHaveLength(0);
});
