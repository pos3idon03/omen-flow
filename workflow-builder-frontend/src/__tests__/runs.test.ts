import { describe, it, expect, beforeEach, afterEach, vi, type MockInstance } from 'vitest';
import { AUTH_TOKEN_KEY } from '../constants/auth';
import { subscribeRunEvents } from '../api/runs';

function mockFetchStream(events: string[] = ['data: {"type":"done"}\n']) {
  const stream = new ReadableStream({
    start(controller) {
      for (const e of events) {
        controller.enqueue(new TextEncoder().encode(e));
      }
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

describe('subscribeRunEvents', () => {
  let fetchSpy: MockInstance;

  beforeEach(() => {
    localStorage.clear();
    localStorage.setItem(AUTH_TOKEN_KEY, 'test-token');
  });

  afterEach(() => {
    fetchSpy?.mockRestore();
  });

  it('sends Authorization header', async () => {
    fetchSpy = mockFetchStream();
    const ctrl = subscribeRunEvents('run-1', () => {}, () => {}, () => {});
    await vi.waitFor(() => expect(fetchSpy).toHaveBeenCalled());
    expect(extractHeaders(fetchSpy)['Authorization']).toBe('Bearer test-token');
    ctrl.abort();
  });

  it('sends Last-Event-ID header when provided', async () => {
    fetchSpy = mockFetchStream();
    const ctrl = subscribeRunEvents('run-1', () => {}, () => {}, () => {}, '5678-0');
    await vi.waitFor(() => expect(fetchSpy).toHaveBeenCalled());
    expect(extractHeaders(fetchSpy)['Last-Event-ID']).toBe('5678-0');
    ctrl.abort();
  });

  it('uses GET on /runs/{id}/events', async () => {
    fetchSpy = mockFetchStream();
    const ctrl = subscribeRunEvents('run-xyz', () => {}, () => {}, () => {});
    await vi.waitFor(() => expect(fetchSpy).toHaveBeenCalled());
    const [url, init] = fetchSpy.mock.calls[0] as [string, RequestInit];
    expect(url).toContain('/runs/run-xyz/events');
    expect(init.method).toBe('GET');
    ctrl.abort();
  });

  it('parses SSE events and calls onEvent', async () => {
    fetchSpy = mockFetchStream([
      'data: {"type":"chunk","node":"x"}\n',
      'data: {"type":"done","response":"ok"}\n',
    ]);
    const events: any[] = [];
    const ctrl = subscribeRunEvents(
      'run-1',
      (e) => events.push(e),
      () => {},
      () => {},
    );
    await vi.waitFor(() => expect(events.length).toBeGreaterThanOrEqual(2));
    expect(events[0].type).toBe('chunk');
    expect(events[1].type).toBe('done');
    ctrl.abort();
  });

  it('calls onDone when stream ends', async () => {
    fetchSpy = mockFetchStream();
    const doneFn = vi.fn();
    subscribeRunEvents('run-1', () => {}, () => {}, doneFn);
    await vi.waitFor(() => expect(doneFn).toHaveBeenCalled());
  });
});
