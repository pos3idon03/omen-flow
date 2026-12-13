import { describe, it, expect, beforeEach, afterEach, vi, type MockInstance } from 'vitest';
import { AUTH_TOKEN_KEY } from '../constants/auth';
import { followRun, subscribeRunEvents } from '../api/runs';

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
    const ctrl = subscribeRunEvents('run-1', () => {}, () => {}, () => {}, '1234-0');
    await vi.waitFor(() => expect(fetchSpy).toHaveBeenCalled());
    expect(extractHeaders(fetchSpy)['Last-Event-ID']).toBe('1234-0');
    ctrl.abort();
  });

  it('uses GET method on /runs/{id}/events', async () => {
    fetchSpy = mockFetchStream();
    const ctrl = subscribeRunEvents('run-abc', () => {}, () => {}, () => {});
    await vi.waitFor(() => expect(fetchSpy).toHaveBeenCalled());
    const [url, init] = fetchSpy.mock.calls[0] as [string, RequestInit];
    expect(url).toContain('/runs/run-abc/events');
    expect(init.method).toBe('GET');
    ctrl.abort();
  });

  it('parses SSE events and calls onEvent', async () => {
    fetchSpy = mockFetchStream([
      'data: {"type":"chunk","node":"a"}\n',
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

  it('calls onError on non-200 response', async () => {
    fetchSpy = vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response('', { status: 503 }),
    );
    const errorFn = vi.fn();
    subscribeRunEvents('run-1', () => {}, errorFn, () => {});
    await vi.waitFor(() => expect(errorFn).toHaveBeenCalled());
    expect(errorFn.mock.calls[0][0].message).toContain('503');
  });
});

describe('followRun', () => {
  const stream = (...parts: string[]) =>
    new Response(parts.join(''), { status: 200, headers: { 'Content-Type': 'text/event-stream' } });
  const seen: string[] = [];
  const onEvent = (event: { type: string }) => void seen.push(event.type);

  beforeEach(() => void seen.splice(0));
  afterEach(() => vi.restoreAllMocks());

  it('connects again after the last event when the connection ends too early', async () => {
    const spy = vi.spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(stream('id: 5-0\ndata: {"type":"chunk"}\n\n'))
      .mockRejectedValueOnce(new TypeError('network'))
      .mockResolvedValueOnce(new Response('', { status: 502 }))
      .mockResolvedValueOnce(stream('id: 6-0\ndata: {"type":"done"}\n\n'));
    const onError = vi.fn();
    const onReconnect = vi.fn();
    followRun('r1', onEvent, onError, 0, onReconnect);

    await vi.waitFor(() => expect(seen).toEqual(['chunk', 'done']));
    expect(onReconnect).toHaveBeenCalledTimes(3);
    expect((spy.mock.calls[3][1]!.headers as Record<string, string>)['Last-Event-ID']).toBe('5-0');
    await new Promise((r) => setTimeout(r, 20));
    expect(spy).toHaveBeenCalledTimes(4);
    expect(onError).not.toHaveBeenCalled();
  });

  it('gives up when the server refuses, with its reason', async () => {
    const spy = vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(JSON.stringify({ detail: 'Not allowed', code: 'no_question_waiting' }), { status: 403 }),
    );
    const onError = vi.fn();
    followRun('r1', onEvent, onError, 0);
    await vi.waitFor(() => expect(onError).toHaveBeenCalledWith(expect.objectContaining({
      message: 'Not allowed', code: 'no_question_waiting',
    })));
    expect(spy).toHaveBeenCalledTimes(1);
  });

  it('does not connect again once it is aborted', async () => {
    const spy = vi.spyOn(globalThis, 'fetch').mockResolvedValue(stream('data: {"type":"chunk"}\n\n'));
    const ctrl = followRun('r1', onEvent, vi.fn(), 200);
    await vi.waitFor(() => expect(seen).toHaveLength(1));
    ctrl.abort();
    await new Promise((r) => setTimeout(r, 250));
    expect(spy).toHaveBeenCalledTimes(1);
  });
});
