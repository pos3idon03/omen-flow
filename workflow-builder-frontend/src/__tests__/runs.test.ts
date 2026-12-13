import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { AUTH_TOKEN_KEY } from '../constants/auth';
import { followRun } from '../api/runs';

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

  it('asks for the events of the run, as the person who is signed in', async () => {
    localStorage.setItem(AUTH_TOKEN_KEY, 'test-token');
    const spy = vi.spyOn(globalThis, 'fetch').mockResolvedValue(stream('data: {"type":"done"}\n\n'));
    followRun('run-xyz', onEvent, vi.fn());
    const [url, init] = spy.mock.calls[0] as [string, RequestInit];
    expect(url).toContain('/runs/run-xyz/events');
    expect(init.method).toBe('GET');
    expect((init.headers as Record<string, string>).Authorization).toBe('Bearer test-token');
    localStorage.clear();
  });

  it('reports a fault of the page in an event instead of hiding it', async () => {
    const spy = vi.spyOn(globalThis, 'fetch').mockImplementation(async () => stream('id: 1-0\ndata: {"type":"chunk"}\n\n'));
    const onError = vi.fn();
    followRun('r1', () => { throw new Error('x is undefined'); }, onError, 0);
    await vi.waitFor(() => expect(onError).toHaveBeenCalledWith(expect.objectContaining({ message: 'x is undefined' })));
    await new Promise((r) => setTimeout(r, 20));
    expect(spy).toHaveBeenCalledTimes(1);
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
