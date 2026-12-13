import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { followEvents, readEvents, streamPost } from '../api/sse';
import { isConversationGone, isTurnedAway } from '../utils/failedRequest';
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
const follow = (isLast = (e: Event) => e.type === 'done') => {
  const [onEvent, onError, onDone] = [vi.fn(), vi.fn(), vi.fn()];
  const controller = followEvents<Event>('/runs/r/events', { onEvent, onError, onDone, isLast });
  return { onEvent, onError, onDone, controller, types: () => onEvent.mock.calls.map(([e]) => e.type) };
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

  it('asks five times more after the connection was lost, then counts anew after an event', async () => {
    const lost = () => Promise.reject(new TypeError('Failed to fetch'));
    const request = vi.spyOn(globalThis, 'fetch').mockImplementation(lost);
    for (let i = 0; i < 5; i++) request.mockImplementationOnce(lost);
    request.mockImplementationOnce(async () => inPieces('id: 1-0\ndata: {"type":"chunk"}\n\n'));
    const { onError } = follow();
    await vi.advanceTimersByTimeAsync(600_000);
    expect(fetch).toHaveBeenCalledTimes(6 + 5);
    expect(onError).toHaveBeenCalledTimes(1);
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
    expect(isTurnedAway(err)).toBe(false);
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
    expect(isTurnedAway(err)).toBe(true);
    expect(isTurnedAway({ type: 'error', code })).toBe(true);
  });

  it('a code that is not known here, or is no text, changes nothing', () => {
    for (const code of ['new_code', 'constructor', 7, null, undefined]) {
      expect(formatApiErrorMessage({ detail: 'Said by the server.', code })).toBe('Said by the server.');
    }
  });
});
