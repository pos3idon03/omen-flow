import { describe, it, expect, beforeEach, afterEach, vi, type MockInstance } from 'vitest';
import { AUTH_TOKEN_KEY } from '../constants/auth';
import { subscribeDeepAgentRunEvents } from '../api/deepAgent';
import { followRun } from '../api/runs';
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

describe('the connection to a run', () => {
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
    followRun('run-1', (e) => events.push(e), () => {}, 2_000);

    await vi.waitFor(() => expect(events.at(-1)?.type).toBe('done'));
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
    followRun('run-1', (e) => events.push(e), errorFn, 2_000);

    await vi.advanceTimersByTimeAsync(2_000);
    await vi.advanceTimersByTimeAsync(4_000);
    await vi.advanceTimersByTimeAsync(100);

    expect(callCount).toBe(3);
    expect(errorFn).not.toHaveBeenCalled();
  });

  it('never gives up, with a pause that does not grow for ever', async () => {
    fetchSpy = vi.spyOn(globalThis, 'fetch').mockRejectedValue(new Error('Network error'));
    const errorFn = vi.fn();
    const ctrl = followRun('run-1', () => {}, errorFn, 2_000);
    await vi.advanceTimersByTimeAsync(60 * 60_000);
    const tries = fetchSpy.mock.calls.length;
    await vi.advanceTimersByTimeAsync(60_000);
    expect(fetchSpy.mock.calls.length).toBe(tries + 2);
    expect(errorFn).not.toHaveBeenCalled();
    ctrl.abort();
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
    const ctrl = followRun('run-1', () => {}, errorFn, 2_000);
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
    followRun('run-1', (e) => events.push(e), () => {}, 2_000);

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
    followRun('run-1', () => {}, errorFn, 2_000);
    await vi.advanceTimersByTimeAsync(60_000);
    expect(errorFn.mock.calls.map(([err]) => err.message)).toEqual(['Not your run.']);
    expect(fetchSpy).toHaveBeenCalledTimes(1);
  });
});

type Follows = (id: string, onEvent: (event: any) => void, onError: (err: Error) => void) => AbortController;

describe.each([
  ['a run', ((id, event, failed) => followRun(id, event as never, failed, 2_000)) as Follows],
  ['a plan', ((id, event, failed) => subscribeDeepAgentRunEvents(id, event, failed, () => {})) as Follows],
])('the stream of %s', (_what, subscribe) => {
  const [event, failed] = [vi.fn(), vi.fn()];
  const types = () => event.mock.calls.map(([e]) => e.type);
  const cursors = () => vi.mocked(fetch).mock.calls.map(([, init]) => (init!.headers as Record<string, string>)['Last-Event-ID']);

  beforeEach(() => {
    vi.useFakeTimers();
    [event, failed].forEach((f) => f.mockReset());
  });
  afterEach(() => {
    vi.restoreAllMocks();
    vi.useRealTimers();
  });

  it('goes on where it was when a quiet one was closed without a last event', async () => {
    vi.spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(mockFetchStream(['id: 5-0\ndata: {"type":"chunk"}\n\n']))
      .mockResolvedValueOnce(mockFetchStream(['id: 6-0\ndata: {"type":"done"}\n\n']));
    subscribe('r', event, failed);
    await vi.advanceTimersByTimeAsync(2_100);
    expect(types()).toEqual(['chunk', 'done']);
    expect(cursors()).toEqual([undefined, '5-0']);
    expect(failed).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(300_000);
    expect(fetch).toHaveBeenCalledTimes(2);
  });

  it('goes on when it was dropped before its first event', async () => {
    vi.spyOn(globalThis, 'fetch')
      .mockRejectedValueOnce(new TypeError('Failed to fetch'))
      .mockResolvedValueOnce(mockFetchStream(['id: 1-0\ndata: {"type":"done"}\n\n']));
    subscribe('r', event, failed);
    await vi.advanceTimersByTimeAsync(2_100);
    expect(types()).toEqual(['done']);
    expect(failed).not.toHaveBeenCalled();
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
    subscribe('r', event, failed);
    await vi.advanceTimersByTimeAsync(600_000);
    expect(fetch).toHaveBeenCalledTimes(1);
    expect(failed).not.toHaveBeenCalled();
  });

  it('reports a fault of the page instead of hiding it', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async () => mockFetchStream(['id: 1-0\ndata: {"type":"chunk"}\n\ndata: {"type":"done"}\n\n']));
    event.mockImplementation(() => { throw new Error('x is undefined'); });
    subscribe('r', event, failed);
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
