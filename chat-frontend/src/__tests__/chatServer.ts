import { vi } from 'vitest';
import type { MessageRecord } from '../api/history';
import type { SSEEvent } from '../types/execution';

// This module stands in for `api/history`, which the store imports: it must not import the store.

/** What the backend has stored, so that a test can reload the page. Same rules as `chat_history.py`. */
export const records: MessageRecord[] = [];

export const history = {
  createConversation: vi.fn(),
  listConversations: vi.fn(async () => [] as unknown[]),
  updateConversation: vi.fn(async () => ({})),
  deleteConversation: vi.fn(async () => {}),
  fetchMessages: vi.fn(async (chatId: string) => ({
    messages: structuredClone(records.filter((r) => r.chat_id === chatId)), has_more: false,
  })),
  saveMessage: vi.fn(async (chatId: string, data: Partial<MessageRecord>) => {
    const record = {
      id: `rec-${records.length + 1}`, chat_id: chatId, query: '', response: '', order_number: records.length + 1,
      workflow_name: null, message_type: 'exchange', created_at: '2026-12-01T10:00:00Z', ...JSON.parse(JSON.stringify(data)),
    } as MessageRecord;
    records.push(record);
    return record;
  }),
  updateMessage: vi.fn(async (_chatId: string, id: string, data: Partial<MessageRecord>) => {
    const sent = Object.entries(JSON.parse(JSON.stringify(data))).filter(([, value]) => value !== null);
    return Object.assign(records.find((r) => r.id === id)!, Object.fromEntries(sent));
  }),
};

export interface Stream {
  id: string;
  send: (event: SSEEvent) => void;
  fail: (err: Error) => void;
  end: () => void;
  controller: AbortController;
}

/** Each stream that was opened, in order: of a run by its id, of an agent by "agent". */
export const streams: Stream[] = [];
export const last = () => streams[streams.length - 1];

export function open(id: string, onEvent: (e: never) => void, onError: (e: Error) => void, onDone: () => void = () => {}) {
  const controller = new AbortController();
  // Like the real ones: nothing arrives once it is aborted.
  const alive = <A extends unknown[]>(act: (...args: A) => void) => (...args: A) => {
    if (!controller.signal.aborted) act(...args);
  };
  streams.push({
    id, controller, send: alive(onEvent as (e: SSEEvent) => void), fail: alive(onError), end: alive(onDone),
  });
  return controller;
}

export function forget() {
  records.length = 0;
  streams.length = 0;
  localStorage.clear();
}
