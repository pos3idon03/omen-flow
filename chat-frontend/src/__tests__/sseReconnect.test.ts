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
  return new Response(stream, { status: 200 });
}

describe('subscribeRunEvents reconnection', () => {
  let fetchSpy: MockInstance;

  beforeEach(() => {
    vi.useFakeTimers();
    localStorage.clear();
    localStorage.setItem(AUTH_TOKEN_KEY, 'test-token');
  });

  afterEach(() => {
    fetchSpy?.mockRestore();
    vi.useRealTimers();
  });

  it('tracks SSE id lines and updates cursor for reconnection', async () => {
    vi.useRealTimers();
    fetchSpy = vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      mockFetchStream([
        'id: 100-0\ndata: {"type":"chunk","node":"a"}\n',
        'id: 200-0\ndata: {"type":"done","response":"ok"}\n',
      ]),
    );

    const events: any[] = [];
    const doneFn = vi.fn();
    subscribeRunEvents('run-1', (e) => events.push(e), () => {}, doneFn);

    await vi.waitFor(() => expect(doneFn).toHaveBeenCalled());
    expect(events).toHaveLength(2);
    expect(events[0].type).toBe('chunk');
    expect(events[1].type).toBe('done');
  });

  it('retries on network failure with exponential backoff', async () => {
    let callCount = 0;
    fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async () => {
      callCount++;
      if (callCount <= 2) {
        throw new Error('Network error');
      }
      return mockFetchStream([
        'id: 1-0\ndata: {"type":"done","response":"recovered"}\n',
      ]);
    });

    const events: any[] = [];
    const errorFn = vi.fn();
    const doneFn = vi.fn();
    subscribeRunEvents('run-1', (e) => events.push(e), errorFn, doneFn, '0');

    await vi.advanceTimersByTimeAsync(2_000);
    await vi.advanceTimersByTimeAsync(4_000);
    await vi.advanceTimersByTimeAsync(100);

    expect(callCount).toBe(3);
    expect(errorFn).not.toHaveBeenCalled();
  });

  it('calls onError after exhausting all reconnection attempts', async () => {
    fetchSpy = vi
      .spyOn(globalThis, 'fetch')
      .mockRejectedValue(new Error('Network error'));

    const errorFn = vi.fn();
    subscribeRunEvents('run-1', () => {}, errorFn, () => {}, '0');

    for (let i = 0; i < 6; i++) {
      await vi.advanceTimersByTimeAsync(120_000);
    }

    await vi.waitFor(() => expect(errorFn).toHaveBeenCalled(), { timeout: 500 });
    expect(errorFn.mock.calls[0][0].message).toContain('could not be re-established');
  });

  it('does not retry when there is no cursor (first connection failure)', async () => {
    fetchSpy = vi
      .spyOn(globalThis, 'fetch')
      .mockRejectedValue(new Error('Network error'));

    const errorFn = vi.fn();
    subscribeRunEvents('run-1', () => {}, errorFn, () => {});

    await vi.advanceTimersByTimeAsync(100);

    expect(errorFn).toHaveBeenCalled();
    expect(errorFn.mock.calls[0][0].message).toContain('Network error');
    expect(fetchSpy).toHaveBeenCalledTimes(1);
  });

  it('does not reconnect after abort', async () => {
    let callCount = 0;
    fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (_, init) => {
      callCount++;
      if ((init as RequestInit)?.signal?.aborted) {
        throw new DOMException('Aborted', 'AbortError');
      }
      throw new Error('Network error');
    });

    const errorFn = vi.fn();
    const ctrl = subscribeRunEvents('run-1', () => {}, errorFn, () => {}, '0');
    await vi.advanceTimersByTimeAsync(100);

    ctrl.abort();
    await vi.advanceTimersByTimeAsync(60_000);

    expect(callCount).toBe(1);
  });

  it('sends Last-Event-ID with tracked cursor on reconnect', async () => {
    let callCount = 0;
    fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async () => {
      callCount++;
      if (callCount === 1) {
        let sent = false;
        const stream = new ReadableStream({
          // An error drops what was not read yet, so it comes only with the next read.
          pull(controller) {
            if (sent) controller.error(new Error('Connection reset'));
            else controller.enqueue(new TextEncoder().encode('id: 42-0\ndata: {"type":"chunk","node":"a"}\n'));
            sent = true;
          },
        }, { highWaterMark: 0 });
        return new Response(stream, { status: 200 });
      }
      return mockFetchStream(['id: 43-0\ndata: {"type":"done","response":"ok"}\n']);
    });

    const events: any[] = [];
    const doneFn = vi.fn();
    subscribeRunEvents('run-1', (e) => events.push(e), () => {}, doneFn, '0');

    await vi.advanceTimersByTimeAsync(3_000);

    expect(callCount).toBe(2);
    const [, init] = fetchSpy.mock.calls[1] as [string, RequestInit];
    const headers = init.headers as Record<string, string>;
    expect(headers['Last-Event-ID']).toBe('42-0');
  });

  it('does not ask again after a refusal, and gives its sentence', async () => {
    fetchSpy = vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(JSON.stringify({ detail: 'Not your run.' }), { status: 403 }),
    );
    const errorFn = vi.fn();
    subscribeRunEvents('run-1', () => {}, errorFn, () => {}, '0');
    await vi.advanceTimersByTimeAsync(60_000);
    expect(errorFn.mock.calls.map(([err]) => err.message)).toEqual(['Not your run.']);
    expect(fetchSpy).toHaveBeenCalledTimes(1);
  });
});
 