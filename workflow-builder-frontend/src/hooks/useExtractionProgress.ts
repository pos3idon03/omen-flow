import { useEffect, useRef, useState, useCallback } from 'react';
import { getExtractionProgressUrl } from '../api/rag';
import { getAuthHeaders } from '../api/client';
import type {
  ExtractionProgressEvent,
  DocumentStage,
} from '../types/rag';

export type ExtractionPhase =
  | 'documents'
  | 'graph_building'
  | 'completed'
  | 'error'
  | 'cancelled'
  | null;

export interface DocumentProgress {
  index: number;
  total: number;
  name: string;
  stage: DocumentStage;
  chunkCount?: number;
  etaRemainingMs?: number;
}

export interface GraphProgress {
  batchIndex: number;
  batchTotal: number;
  tripleCount: number;
  newTriples: number;
  percent: number;
  etaMs: number;
  elapsedMs: number;
}

export interface ExtractionProgressState {
  phase: ExtractionPhase;
  documentProgress: DocumentProgress | null;
  graphProgress: GraphProgress | null;
  isConnected: boolean;
}

const TERMINAL_STAGES: ReadonlySet<string> = new Set([
  'completed',
  'error',
  'cancelled',
]);

interface Options {
  onComplete?: () => void;
}

function applyEvent(
  prev: ExtractionProgressState,
  data: ExtractionProgressEvent,
): ExtractionProgressState {
  switch (data.type) {
    case 'document_progress':
      return {
        ...prev,
        phase: 'documents',
        documentProgress: {
          index: data.document_index,
          total: data.document_total,
          name: data.document_name,
          stage: data.stage,
          chunkCount: data.chunk_count,
          etaRemainingMs: data.eta_remaining_docs_ms,
        },
      };

    case 'graph_progress':
      return {
        ...prev,
        phase: 'graph_building',
        documentProgress: null,
        graphProgress: {
          batchIndex: data.batch_index,
          batchTotal: data.batch_total,
          tripleCount: data.triple_count,
          newTriples: data.new_triples,
          percent: data.percent,
          etaMs: data.eta_ms,
          elapsedMs: data.elapsed_ms,
        },
      };

    case 'extraction_status': {
      const stage = data.stage;
      if (stage === 'started') {
        return { ...prev, phase: 'documents' };
      }
      if (stage === 'graph_building' && !prev.graphProgress) {
        return { ...prev, phase: 'graph_building' };
      }
      if (TERMINAL_STAGES.has(stage)) {
        return {
          ...prev,
          phase: stage as ExtractionPhase,
          isConnected: false,
        };
      }
      return prev;
    }

    default:
      return prev;
  }
}

/**
 * Parse SSE frames from a raw text chunk. Handles partial lines across calls
 * by returning the leftover buffer.
 */
function parseSSEChunk(
  buffer: string,
  chunk: string,
  onEvent: (data: string) => void,
): string {
  const text = buffer + chunk;
  const parts = text.split('\n');
  let leftover = parts.pop() ?? '';

  let pendingData = '';
  for (const line of parts) {
    if (line.startsWith('data: ')) {
      pendingData = line.slice(6);
    } else if (line === '' && pendingData) {
      onEvent(pendingData);
      pendingData = '';
    }
  }

  if (pendingData) {
    leftover = `data: ${pendingData}\n${leftover}`;
  }

  return leftover;
}

export function useExtractionProgress(
  storeId: string,
  storeStatus: string,
  options?: Options,
): ExtractionProgressState {
  const [state, setState] = useState<ExtractionProgressState>({
    phase: null,
    documentProgress: null,
    graphProgress: null,
    isConnected: false,
  });

  const abortRef = useRef<AbortController | null>(null);
  const onCompleteRef = useRef(options?.onComplete);
  onCompleteRef.current = options?.onComplete;

  const cleanup = useCallback(() => {
    if (abortRef.current) {
      abortRef.current.abort();
      abortRef.current = null;
    }
  }, []);

  useEffect(() => {
    if (storeStatus !== 'processing') {
      cleanup();
      setState({
        phase: null,
        documentProgress: null,
        graphProgress: null,
        isConnected: false,
      });
      return;
    }

    cleanup();

    const controller = new AbortController();
    abortRef.current = controller;

    const url = getExtractionProgressUrl(storeId);

    (async () => {
      try {
        const response = await fetch(url, {
          headers: {
            ...getAuthHeaders(),
            Accept: 'text/event-stream',
          },
          signal: controller.signal,
        });

        if (!response.ok || !response.body) {
          setState((prev) => ({ ...prev, isConnected: false }));
          return;
        }

        setState((prev) => ({ ...prev, isConnected: true }));

        const reader = response.body.getReader();
        const decoder = new TextDecoder();
        let sseBuffer = '';
        let terminated = false;

        while (!terminated) {
          const { done, value } = await reader.read();
          if (done) break;

          const text = decoder.decode(value, { stream: true });
          sseBuffer = parseSSEChunk(sseBuffer, text, (raw) => {
            let data: ExtractionProgressEvent;
            try {
              data = JSON.parse(raw);
            } catch {
              return;
            }

            setState((prev) => applyEvent(prev, data));

            if (
              data.type === 'extraction_status' &&
              TERMINAL_STAGES.has(data.stage)
            ) {
              terminated = true;
              onCompleteRef.current?.();
            }
          });
        }

        reader.cancel().catch(() => {});
      } catch (err: unknown) {
        if (err instanceof DOMException && err.name === 'AbortError') return;
        setState((prev) => ({ ...prev, isConnected: false }));
      }
    })();

    return cleanup;
  }, [storeId, storeStatus, cleanup]);

  return state;
}
