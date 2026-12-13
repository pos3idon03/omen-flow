import { describe, it, expect, beforeEach, afterEach, vi, type MockInstance } from 'vitest';
import { AUTH_TOKEN_KEY } from '../constants/auth';
import { subscribeDeepAgentRunEvents } from '../api/deepAgent';
import { subscribeRunEvents } from '../api/runs';
import { streamPost } from '../api/sse';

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
    expect(errorFn.mock.calls[0][0].message).toContain('may still be at work');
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

describe.each([
  ['a run', subscribeRunEvents as typeof subscribeDeepAgentRunEvents],
  ['a plan', subscribeDeepAgentRunEvents],
])('the stream of %s', (_what, subscribe) => {
  const [event, failed, done] = [vi.fn(), vi.fn(), vi.fn()];
  const types = () => event.mock.calls.map(([e]) => e.type);
  const cursors = () => vi.mocked(fetch).mock.calls.map(([, init]) => (init!.headers as Record<string, string>)['Last-Event-ID']);

  beforeEach(() => {
    vi.useFakeTimers();
    [event, failed, done].forEach((f) => f.mockReset());
  });
  afterEach(() => {
    vi.restoreAllMocks();
    vi.useRealTimers();
  });

  it('goes on where it was when a quiet one was closed without a last event', async () => {
    vi.spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(mockFetchStream(['id: 5-0\ndata: {"type":"chunk"}\n\n']))
      .mockResolvedValueOnce(mockFetchStream(['id: 6-0\ndata: {"type":"done"}\n\n']));
    subscribe('r', event, failed, done);
    await vi.advanceTimersByTimeAsync(2_100);
    expect(types()).toEqual(['chunk', 'done']);
    expect(cursors()).toEqual([undefined, '5-0']);
    expect(done).toHaveBeenCalledTimes(1);
    expect(failed).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(300_000);
    expect(fetch).toHaveBeenCalledTimes(2);
  });

  it('goes on when it was dropped before its first event', async () => {
    vi.spyOn(globalThis, 'fetch')
      .mockRejectedValueOnce(new TypeError('Failed to fetch'))
      .mockResolvedValueOnce(mockFetchStream(['id: 1-0\ndata: {"type":"done"}\n\n']));
    subscribe('r', event, failed, done);
    await vi.advanceTimersByTimeAsync(2_100);
    expect(types()).toEqual(['done']);
    expect(failed).not.toHaveBeenCalled();
  });

  it('is given up after a few empty ones, without a claim how it ended', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async () => mockFetchStream([': keepalive\n\n']));
    subscribe('r', event, failed, done);
    await vi.advanceTimersByTimeAsync(600_000);
    expect(fetch).toHaveBeenCalledTimes(6);
    expect(done).toHaveBeenCalledTimes(1);
    expect(failed).not.toHaveBeenCalled();
  });

  it('is given up after a few lost ones', async () => {
    vi.spyOn(globalThis, 'fetch').mockRejectedValue(new TypeError('Failed to fetch'));
    subscribe('r', event, failed, done);
    await vi.advanceTimersByTimeAsync(600_000);
    expect(fetch).toHaveBeenCalledTimes(6);
    expect(failed.mock.calls.map(([err]) => err.message)).toEqual([expect.stringMatching(/may still be at work/)]);
  });

  it('is over with its last event, also when the connection drops after it', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async () => {
      let sent = false;
      return new Response(new ReadableStream({
        pull(controller) {
          if (sent) controller.error(new TypeError('reset'));
          else controller.enqueue(new TextEncoder().encode('id: 1-0\ndata: {"type":"done"}\n\n'));
          sent = true;
        },
      }, { highWaterMark: 0 }));
    });
    subscribe('r', event, failed, done);
    await vi.advanceTimersByTimeAsync(600_000);
    expect(fetch).toHaveBeenCalledTimes(1);
    expect(done).toHaveBeenCalledTimes(1);
    expect(failed).not.toHaveBeenCalled();
  });

  it('reports a fault of the page instead of hiding it', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async () => mockFetchStream(['id: 1-0\ndata: {"type":"chunk"}\n\ndata: {"type":"done"}\n\n']));
    event.mockImplementation(() => { throw new Error('x is undefined'); });
    subscribe('r', event, failed, done);
    await vi.advanceTimersByTimeAsync(600_000);
    expect(failed.mock.calls.map(([err]) => err.message)).toEqual(['x is undefined']);
    expect(event).toHaveBeenCalledTimes(1);
    expect(fetch).toHaveBeenCalledTimes(1);
  });
});

it('a fault of the page in the events of a request is reported, and bad lines are passed over', async () => {
  vi.spyOn(globalThis, 'fetch').mockResolvedValue(mockFetchStream(['data: no json\n', 'data: {"type":"chunk"}\n']));
  const [failed, done] = [vi.fn(), vi.fn()];
  streamPost('/x', {}, () => { throw new Error('x is undefined'); }, failed, done);
  await vi.waitFor(() => expect(failed).toHaveBeenCalledWith(expect.objectContaining({ message: 'x is undefined' })));
  expect(done).not.toHaveBeenCalled();
  vi.restoreAllMocks();
});
