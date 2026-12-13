import { afterEach, describe, expect, it, vi } from 'vitest';
import { streamLLMCompare } from '../api/llmCompare';
import { streamNodeTest } from '../api/nodes';
import { startSuiteRun } from '../api/simulator';
import { startAccuracyRun } from '../api/workflowAccuracy';
import { useSimulatorStore } from '../stores/simulatorStore';
import { useSimulatorV2Store } from '../stores/simulatorV2Store';

const COMPARE = { configId: 'c', message: 'm', systemPrompt: null, promptId: null, attachments: [], toolIds: [] };
type Handler = (event: unknown) => void;

/** Each way to ask for a stream, as a promise. */
const streams: [string, (onEvent: Handler) => Promise<void>][] = [
  ['compare', (onEvent) => new Promise((done, fail) => void streamLLMCompare(COMPARE, onEvent, fail, done))],
  ['node test', (onEvent) => new Promise((done, fail) => void streamNodeTest('w', 'n', 'm', [], onEvent, fail, done))],
  ['suite run', (onEvent) => startSuiteRun('s', onEvent)],
  ['accuracy run', (onEvent) => startAccuracyRun('w', onEvent)],
];
const replies = (body: string, status = 200) =>
  vi.spyOn(globalThis, 'fetch').mockImplementation(async () => new Response(body, { status }));

afterEach(() => vi.restoreAllMocks());

describe.each(streams)('%s', (_name, open) => {
  it('gives each event, and skips what is none', async () => {
    replies(': keepalive\n\ndata: {"type":"a"}\n\ndata: nonsense\n\ndata: {"type":"b"}\n\n');
    const seen: unknown[] = [];
    await open((event) => void seen.push(event));
    expect(seen).toEqual([{ type: 'a' }, { type: 'b' }]);
  });

  it('reports a fault of the page instead of hiding it', async () => {
    replies('data: {"type":"a"}\n\n');
    await expect(open(() => { throw new Error('x is undefined'); })).rejects.toThrow('x is undefined');
  });

  it('gives the reason of a refusal', async () => {
    replies(JSON.stringify({ detail: 'You need the Builder role.' }), 403);
    await expect(open(() => {})).rejects.toMatchObject({ message: 'You need the Builder role.', status: 403 });
  });
});

describe('a test run whose stream ends without a last event', () => {
  const NOT_KNOWN = /The connection ended before the server said how this ended/;

  it('is not shown as running for ever: suite', async () => {
    replies('data: {"type":"run_started","total":2}\n\n');
    useSimulatorV2Store.setState({ currentSuite: { id: 's' } as never });
    await useSimulatorV2Store.getState().startRun();
    expect(useSimulatorV2Store.getState()).toMatchObject({ running: false, runProgress: null, error: expect.stringMatching(NOT_KNOWN) });
  });

  it('is not shown as running for ever: accuracy', async () => {
    replies('data: {"type":"run_started","total":2}\n\n');
    await useSimulatorStore.getState().startRun('w');
    expect(useSimulatorStore.getState()).toMatchObject({ running: false, runProgress: null, error: expect.stringMatching(NOT_KNOWN) });
  });
});
