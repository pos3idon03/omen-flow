import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import gatewayClient from '../api/gatewayClient';
import { renderHook, act } from '@testing-library/react';
import { useExtractionProgress } from '../hooks/useExtractionProgress';
import { AUTH_TOKEN_KEY } from '../constants/auth';

vi.mock('../api/rag', () => ({
  getExtractionProgressUrl: (id: string) => `http://test/rag/${id}/progress`,
}));

function sseFrame(data: Record<string, unknown>): string {
  return `data: ${JSON.stringify(data)}\n\n`;
}

function createMockStream(frames: string[]) {
  const combined = frames.join('');
  const encoder = new TextEncoder();
  let position = 0;

  return new ReadableStream<Uint8Array>({
    pull(controller) {
      if (position < combined.length) {
        const chunk = combined.slice(position, position + 256);
        position += chunk.length;
        controller.enqueue(encoder.encode(chunk));
      } else {
        controller.close();
      }
    },
  });
}

let fetchMockFn: ReturnType<typeof vi.fn>;

beforeEach(() => {
  localStorage.setItem(AUTH_TOKEN_KEY, 'test-token');
  fetchMockFn = vi.fn();
  vi.stubGlobal('fetch', fetchMockFn);
});

afterEach(() => {
  vi.restoreAllMocks();
});

function mockFetchWithFrames(frames: string[], status = 200) {
  fetchMockFn.mockResolvedValue({
    ok: status >= 200 && status < 300,
    status,
    body: createMockStream(frames),
  });
}

function tick(ms = 20) {
  return act(async () => {
    await new Promise((r) => setTimeout(r, ms));
  });
}

describe('useExtractionProgress', () => {
  it('does not fetch when status is not processing', async () => {
    renderHook(() => useExtractionProgress('store-1', 'ready'));
    await tick();
    expect(fetchMockFn).not.toHaveBeenCalled();
  });

  it('fetches the SSE URL with auth headers when processing', async () => {
    mockFetchWithFrames([]);
    renderHook(() => useExtractionProgress('store-1', 'processing'));
    await tick();

    expect(fetchMockFn).toHaveBeenCalledTimes(1);
    const [url, opts] = fetchMockFn.mock.calls[0];
    expect(url).toBe('http://test/rag/store-1/progress');
    expect(opts.headers.Authorization).toBe('Bearer test-token');
    expect(opts.headers.Accept).toBe('text/event-stream');
  });

  it('sets isConnected on successful response', async () => {
    mockFetchWithFrames([
      sseFrame({ type: 'extraction_status', stage: 'started', timestamp: 1 }),
    ]);

    const { result } = renderHook(() =>
      useExtractionProgress('store-1', 'processing'),
    );

    await tick(50);
    expect(result.current.isConnected).toBe(true);
  });

  it('parses document_progress events', async () => {
    mockFetchWithFrames([
      sseFrame({
        type: 'document_progress',
        stage: 'chunking',
        document_index: 3,
        document_total: 10,
        document_name: 'report.pdf',
        timestamp: 1,
      }),
    ]);

    const { result } = renderHook(() =>
      useExtractionProgress('store-1', 'processing'),
    );

    await tick(50);

    expect(result.current.phase).toBe('documents');
    expect(result.current.documentProgress).toEqual({
      index: 3,
      total: 10,
      name: 'report.pdf',
      stage: 'chunking',
      chunkCount: undefined,
      etaRemainingMs: undefined,
    });
  });

  it('parses graph_progress events', async () => {
    mockFetchWithFrames([
      sseFrame({
        type: 'graph_progress',
        stage: 'graph_building',
        batch_index: 6,
        batch_total: 81,
        triple_count: 229,
        new_triples: 22,
        elapsed_ms: 1488100,
        eta_ms: 18600900,
        percent: 7.4,
        timestamp: 1,
      }),
    ]);

    const { result } = renderHook(() =>
      useExtractionProgress('store-1', 'processing'),
    );

    await tick(50);

    expect(result.current.phase).toBe('graph_building');
    expect(result.current.graphProgress).toEqual({
      batchIndex: 6,
      batchTotal: 81,
      tripleCount: 229,
      newTriples: 22,
      percent: 7.4,
      etaMs: 18600900,
      elapsedMs: 1488100,
    });
    expect(result.current.documentProgress).toBeNull();
  });

  it('calls onComplete and terminates on completed stage', async () => {
    const onComplete = vi.fn();

    mockFetchWithFrames([
      sseFrame({
        type: 'extraction_status',
        stage: 'completed',
        triple_count: 500,
        elapsed_ms: 60000,
        timestamp: 1,
      }),
    ]);

    renderHook(() =>
      useExtractionProgress('store-1', 'processing', { onComplete }),
    );

    await tick(50);
    expect(onComplete).toHaveBeenCalledTimes(1);
  });

  it('reports a fault of the page instead of hiding it', async () => {
    const report = vi.spyOn(console, 'error').mockImplementation(() => {});
    const fault = new Error('x is undefined');
    mockFetchWithFrames([sseFrame({ type: 'extraction_status', stage: 'completed', timestamp: 1 })]);
    renderHook(() => useExtractionProgress('store-1', 'processing', { onComplete: () => { throw fault; } }));
    await tick(50);
    expect(report).toHaveBeenCalledWith(expect.anything(), fault);
  });

  it('handles cancelled terminal stage', async () => {
    const onComplete = vi.fn();

    mockFetchWithFrames([
      sseFrame({
        type: 'extraction_status',
        stage: 'cancelled',
        elapsed_ms: 30000,
        timestamp: 1,
      }),
    ]);

    const { result } = renderHook(() =>
      useExtractionProgress('store-1', 'processing', { onComplete }),
    );

    await tick(50);

    expect(result.current.phase).toBe('cancelled');
    expect(onComplete).toHaveBeenCalledTimes(1);
  });

  it('resets state when status changes away from processing', async () => {
    mockFetchWithFrames([
      sseFrame({
        type: 'graph_progress',
        stage: 'graph_building',
        batch_index: 2,
        batch_total: 10,
        triple_count: 50,
        new_triples: 25,
        elapsed_ms: 5000,
        eta_ms: 20000,
        percent: 20,
        timestamp: 1,
      }),
    ]);

    const { result, rerender } = renderHook(
      ({ status }: { status: string }) =>
        useExtractionProgress('store-1', status),
      { initialProps: { status: 'processing' } },
    );

    await tick(50);
    expect(result.current.phase).toBe('graph_building');

    rerender({ status: 'ready' });

    expect(result.current.phase).toBeNull();
    expect(result.current.graphProgress).toBeNull();
    expect(result.current.isConnected).toBe(false);
  });

  it('goes on with a new token when the old one has run out', async () => {
    localStorage.setItem(AUTH_TOKEN_KEY, 'old');
    vi.spyOn(gatewayClient, 'get').mockResolvedValue({ data: { user: { id: 'u' }, access_token: 'new' } });
    fetchMockFn.mockResolvedValueOnce(new Response('{}', { status: 401 })).mockResolvedValue(new Response(new ReadableStream()));
    const { result } = renderHook(() => useExtractionProgress('store-1', 'processing'));
    await tick(50);
    expect(fetchMockFn.mock.calls.map(([, init]) => init.headers.Authorization)).toEqual(['Bearer old', 'Bearer new']);
    expect(result.current.isConnected).toBe(true);
    localStorage.clear();
  });

  it('sets isConnected false on non-ok response', async () => {
    fetchMockFn.mockResolvedValue(new Response('{}', { status: 404 }));

    const { result } = renderHook(() =>
      useExtractionProgress('store-1', 'processing'),
    );

    await tick(50);
    expect(result.current.isConnected).toBe(false);
  });

  it('handles extraction_status started event', async () => {
    mockFetchWithFrames([
      sseFrame({
        type: 'extraction_status',
        stage: 'started',
        document_total: 5,
        timestamp: 1,
      }),
    ]);

    const { result } = renderHook(() =>
      useExtractionProgress('store-1', 'processing'),
    );

    await tick(50);
    expect(result.current.phase).toBe('documents');
  });

  it('processes multiple frames in sequence', async () => {
    mockFetchWithFrames([
      sseFrame({
        type: 'extraction_status',
        stage: 'started',
        document_total: 2,
        timestamp: 1,
      }),
      sseFrame({
        type: 'document_progress',
        stage: 'embedding',
        document_index: 1,
        document_total: 2,
        document_name: 'a.pdf',
        timestamp: 2,
      }),
      sseFrame({
        type: 'graph_progress',
        stage: 'graph_building',
        batch_index: 1,
        batch_total: 5,
        triple_count: 30,
        new_triples: 30,
        elapsed_ms: 1000,
        eta_ms: 4000,
        percent: 20,
        timestamp: 3,
      }),
    ]);

    const { result } = renderHook(() =>
      useExtractionProgress('store-1', 'processing'),
    );

    await tick(50);

    expect(result.current.phase).toBe('graph_building');
    expect(result.current.graphProgress?.tripleCount).toBe(30);
    expect(result.current.documentProgress).toBeNull();
  });
});
