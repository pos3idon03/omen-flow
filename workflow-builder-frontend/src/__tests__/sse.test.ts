import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { followEvents, readEvents, streamPost } from '../api/sse';
import { isConversationGone } from '../utils/failedRequest';
import { formatApiErrorMessage } from '../utils/formatApiErrorMessage';

type Event = { type: string; [key: string]: unknown };
const bytes = (text: string) => new TextEncoder().encode(text);

/** A response that arrives in these pieces, whatever the events in it are. */
const inPieces = (...pieces: (string | Uint8Array)[]) => new Response(new ReadableStream({
  start(controller) {
    for (const piece of pieces) controller.enqueue(typeof piece === 'string' ? bytes(piece) : piece);
    controller.close();
  },
}));

async function read(...pieces: (string | Uint8Array)[]) {
  const seen: [Event, string | undefined][] = [];
  await readEvents<Event>(inPieces(...pieces), (event, id) => seen.push([event, id]));
  return seen;
}
const follow = (isLast = (e: Event) => e.type === 'done', more = {}) => {
  const [onEvent, onError, onDone, onConnection] = [vi.fn(), vi.fn(), vi.fn(), vi.fn()];
  const controller = followEvents<Event>('/runs/r/events', { onEvent, onError, onDone, onConnection, isLast, ...more });
  return { onEvent, onError, onDone, onConnection, controller, types: () => onEvent.mock.calls.map(([e]) => e.type) };
};

afterEach(() => {
  vi.restoreAllMocks();
  vi.useRealTimers();
});

describe('events that arrive in pieces', () => {
  it('are whole again, wherever they were cut, also inside a letter', async () => {
    const all = bytes('id: 1-0\ndata: {"type":"chunk","content":"Καλημέρα 👋"}\n\nid: 2-0\ndata: {"type":"done"}\n\n');
    const oneByOne = [...all].map((byte) => new Uint8Array([byte]));
    expect(await read(...oneByOne)).toEqual([[{ type: 'chunk', content: 'Καλημέρα 👋' }, '1-0'], [{ type: 'done' }, '2-0']]);
  });

  it('are read with the line ends of Windows', async () => {
    expect(await read('id: 1-0\r\ndata: {"type":"done"}\r\n\r\n')).toEqual([[{ type: 'done' }, '1-0']]);
  });

  it('leave out signs of life, broken lines and half an event at the end', async () => {
    expect(await read(': keepalive\n\n', 'data: {"type":\n', 'data: [DONE]\n', 'data: {"type":"chunk"}\n\n', 'data: {"type":"do'))
      .toEqual([[{ type: 'chunk' }, undefined]]);
  });

  it('are none in an empty answer', async () => {
    expect(await read()).toEqual([]);
  });
});

describe('a followed stream', () => {
  beforeEach(() => { vi.useFakeTimers(); });

  it('ends with its last event: what comes after it is not shown, and nothing is connected again', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async () => inPieces(
      'data: {"type":"error"}\n\ndata: {"type":"done"}\n\ndata: {"type":"chunk"}\n\n',
    ));
    const { types, onDone, onError } = follow((e) => e.type === 'error' || e.type === 'done');
    await vi.advanceTimersByTimeAsync(600_000);
    expect(types()).toEqual(['error']);
    expect(onDone).toHaveBeenCalledTimes(1);
    expect(onError).not.toHaveBeenCalled();
    expect(fetch).toHaveBeenCalledTimes(1);
  });

  it('says nothing to a page that was left while its answer was on the way', async () => {
    let answer!: (response: Response) => void;
    vi.spyOn(globalThis, 'fetch').mockReturnValue(new Promise((resolve) => { answer = resolve; }));
    const { controller, onEvent, onError, onDone } = follow();
    controller.abort();
    answer(inPieces('data: {"type":"done"}\n\n'));
    await vi.advanceTimersByTimeAsync(600_000);
    for (const told of [onEvent, onError, onDone]) expect(told).not.toHaveBeenCalled();
    expect(fetch).toHaveBeenCalledTimes(1);
  });

  const lost = () => Promise.reject(new TypeError('Failed to fetch'));
  const cursors = () => vi.mocked(fetch).mock.calls.map(([, init]) => (init!.headers as Record<string, string>)['Last-Event-ID']);
  /** A connection that brings this and then nothing more, until it is cut. */
  const quiet = (text = '') => async (_url: unknown, init?: RequestInit) => new Response(new ReadableStream({
    start(controller) {
      controller.enqueue(bytes(text));
      init!.signal!.addEventListener('abort', () => controller.error(new DOMException('cut', 'AbortError')));
    },
  }));
  const hidden = (is: boolean) => {
    vi.spyOn(document, 'hidden', 'get').mockReturnValue(is);
    document.dispatchEvent(new Event('visibilitychange'));
  };

  it('is asked for as long as it takes after the connection was lost, at most every 30 seconds', async () => {
    const request = vi.spyOn(globalThis, 'fetch').mockImplementation(lost);
    const { controller, onError, onDone, types } = follow();
    await vi.advanceTimersByTimeAsync(3 * 3_600_000);
    const asked = request.mock.calls.length;
    expect(asked).toBeGreaterThan(300);
    expect(asked).toBeLessThan(400);
    for (const told of [onError, onDone]) expect(told).not.toHaveBeenCalled();
    request.mockImplementation(async () => inPieces('data: {"type":"done"}\n\n'));
    await vi.advanceTimersByTimeAsync(30_000);
    expect(types()).toEqual(['done']);
    expect(onDone).toHaveBeenCalledTimes(1);
    controller.abort();
  });

  it.each([
    ['the connection is back', () => window.dispatchEvent(new Event('online'))],
    ['the page is seen again', () => hidden(false)],
  ])('is asked for at once when %s, after the last event', async (_what, back) => {
    const request = vi.spyOn(globalThis, 'fetch')
      .mockImplementationOnce(async () => inPieces('id: 5-0\ndata: {"type":"chunk"}\n\n')).mockImplementation(lost);
    const { types, onConnection } = follow();
    await vi.advanceTimersByTimeAsync(60_000);
    expect(onConnection).toHaveBeenLastCalledWith('reconnecting');
    const before = request.mock.calls.length;
    request.mockImplementation(async () => inPieces('id: 6-0\ndata: {"type":"done"}\n\n'));
    back();
    await vi.advanceTimersByTimeAsync(0);
    expect(request).toHaveBeenCalledTimes(before + 1);
    expect(cursors().at(-1)).toBe('5-0');
    expect(types()).toEqual(['chunk', 'done']);
    expect(onConnection).toHaveBeenLastCalledWith('open');
  });

  it('says at once that the person is offline, also when the open connection only falls silent', async () => {
    vi.spyOn(navigator, 'onLine', 'get').mockReturnValue(false);
    const request = vi.spyOn(globalThis, 'fetch').mockImplementationOnce(async (_url, init) => new Response(new ReadableStream({
      start(stream) {
        stream.enqueue(bytes('id: 5-0\ndata: {"type":"chunk"}\n\n'));
        init!.signal!.addEventListener('abort', () => stream.error(new DOMException('', 'AbortError')));
      },
    }))).mockImplementation(lost);
    const { controller, types, onConnection } = follow();
    await vi.advanceTimersByTimeAsync(0);
    expect(onConnection).toHaveBeenLastCalledWith('open');
    window.dispatchEvent(new Event('offline'));
    await vi.advanceTimersByTimeAsync(0);
    expect(onConnection).toHaveBeenLastCalledWith('offline');
    request.mockImplementation(async () => inPieces('id: 6-0\ndata: {"type":"done"}\n\n'));
    window.dispatchEvent(new Event('online'));
    await vi.advanceTimersByTimeAsync(0);
    expect(cursors().at(-1)).toBe('5-0');
    expect(types()).toEqual(['chunk', 'done']);
    controller.abort();
  });

  it('does not wake up when the page is hidden', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(lost);
    const { controller } = follow();
    await vi.advanceTimersByTimeAsync(0);
    hidden(true);
    await vi.advanceTimersByTimeAsync(0);
    expect(fetch).toHaveBeenCalledTimes(1);
    controller.abort();
  });

  it.each([
    ['the connection is back', () => window.dispatchEvent(new Event('online')), 0],
    ['the server gives no sign of life', () => {}, 45_000],
  ])('that only looks open is opened anew when %s', async (_what, back, ms) => {
    vi.spyOn(globalThis, 'fetch').mockImplementationOnce(quiet('id: 5-0\ndata: {"type":"chunk"}\n\n'))
      .mockImplementationOnce(async () => inPieces('id: 6-0\ndata: {"type":"done"}\n\n'));
    const { types } = follow();
    await vi.advanceTimersByTimeAsync(0);
    back();
    await vi.advanceTimersByTimeAsync(ms);
    expect(types()).toEqual(['chunk', 'done']);
    expect(cursors()).toEqual([undefined, '5-0']);
  });

  it('says that the person is offline, and nothing about a quiet one that the server has closed', async () => {
    const online = vi.spyOn(navigator, 'onLine', 'get').mockReturnValue(false);
    vi.spyOn(globalThis, 'fetch').mockImplementationOnce(async () => inPieces(': keepalive\n\n')).mockImplementation(lost);
    const { controller, onConnection } = follow();
    await vi.advanceTimersByTimeAsync(1_000);
    expect(onConnection.mock.calls).toEqual([['open']]);
    await vi.advanceTimersByTimeAsync(2_000);
    expect(onConnection).toHaveBeenLastCalledWith('offline');
    online.mockReturnValue(true);
    await vi.advanceTimersByTimeAsync(10_000);
    expect(onConnection).toHaveBeenLastCalledWith('reconnecting');
    controller.abort();
  });
});

describe('a refusal is known by its code, not by its sentence', () => {
  const fail = async (response: Response) => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(response);
    return new Promise<Error>((resolve) => { streamPost('/x', {}, resolve as never, resolve, () => {}); });
  };
  const refused = (status: number, body: object) => fail(new Response(JSON.stringify(body), { status }));

  it.each(['Conversation not found', 'Keine Unterhaltung'])('when the server calls it "%s"', async (detail) => {
    const err = await refused(404, { detail, code: 'conversation_not_found' });
    expect(isConversationGone(err)).toBe(true);
    expect(err.message).toMatch(/cannot be continued/);
  });

  it('so another thing that is not found does not end the conversation', async () => {
    const err = await refused(404, { detail: 'Conversation not found' });
    expect(isConversationGone(err)).toBe(false);
    expect(err.message).toBe('Conversation not found');
  });

  it.each([
    ['agent_not_allowed', /Ask an administrator/], ['run_not_found', /does not know this run as yours/],
  ])('%s gets a sentence that says what to do, also in an event', async (code, sentence) => {
    expect(formatApiErrorMessage({ detail: 'x', code })).toMatch(sentence);
    // The plans put their sentence in `content`, the chats in `message`.
    const event = await fail(inPieces(`data: {"type":"error","content":"x","code":"${code}"}\n\n`));
    expect(event).toMatchObject({ message: expect.stringMatching(sentence), content: expect.stringMatching(sentence) });
  });

  it.each(['conversation_owner_unknown', 'rights_not_checked'])('%s keeps the sentence of the server', async (code) => {
    const detail = 'Please try again in a moment.';
    const err = await refused(503, { detail, code });
    expect(err.message).toBe(detail);
  });

  it('a code that is not known here, or is no text, changes nothing', () => {
    for (const code of ['new_code', 'constructor', 7, null, undefined]) {
      expect(formatApiErrorMessage({ detail: 'Said by the server.', code })).toBe('Said by the server.');
    }
  });
});
