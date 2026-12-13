import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen } from '@testing-library/react';
import GraphVisualizationTab from '../components/rag/GraphVisualizationTab';
import type { RAGStoreDetail } from '../types/rag';
import { useExtractionProgress } from '../hooks/useExtractionProgress';
import type { ExtractionProgressState } from '../hooks/useExtractionProgress';
import { asRole } from './asRole';

vi.mock('../hooks/useExtractionProgress', () => ({
  useExtractionProgress: vi.fn(),
}));

vi.mock('../stores/uiStore', () => ({
  useUIStore: () => vi.fn(),
}));

vi.mock('../api/rag', () => ({
  getGraphSample: vi.fn().mockResolvedValue({ nodes: [], links: [] }),
  cancelExtraction: vi.fn().mockResolvedValue({ status: 'cancel_requested' }),
  getExtractionProgressUrl: (id: string) => `http://test/rag/${id}/progress`,
}));

const mockedUseExtractionProgress = vi.mocked(useExtractionProgress);

const defaultProgress: ExtractionProgressState = {
  phase: null,
  documentProgress: null,
  graphProgress: null,
  isConnected: false,
};

function makeStore(overrides: Partial<RAGStoreDetail> = {}): RAGStoreDetail {
  return {
    id: 'store-1',
    name: 'Test Store',
    description: '',
    status: 'ready',
    document_count: 5,
    triple_count: 100,
    created_at: null,
    updated_at: null,
    config: {
      chunking: { strategy: 'fixed', chunk_size: 512, chunk_overlap: 50, semantic_threshold: 0.5 },
      ontology: { entity_types: [], relationship_types: [], custom_schema: {} },
      preprocessing: { clean_whitespace: true, remove_stop_words: false, ocr_images: false },
      extraction_llm_model: 'gpt-4',
      embedding_model: 'text-embedding-3-small',
      retrieval: {
        use_keyword_search: false,
        use_multi_query: false,
        multi_query_count: 3,
        use_reranking: false,
        rrf_constant: 60,
      },
    },
    neo4j_database: 'neo4j',
    error_message: null,
    documents: [],
    ...overrides,
  };
}

function setMockProgress(state: Partial<ExtractionProgressState>) {
  mockedUseExtractionProgress.mockReturnValue({
    ...defaultProgress,
    ...state,
  });
}

beforeEach(() => {
  setMockProgress({});
});

beforeEach(() => asRole('Builder'));

describe('GraphVisualizationTab', () => {
  it('shows triple count and document count from store when not processing', () => {
    render(<GraphVisualizationTab store={makeStore()} />);

    expect(screen.getByText('100')).toBeTruthy();
    expect(screen.getByText('triples')).toBeTruthy();
    expect(screen.getByText('5')).toBeTruthy();
    expect(screen.getByText('documents')).toBeTruthy();
  });

  it('shows live triple count from SSE during graph building', () => {
    setMockProgress({
      phase: 'graph_building',
      isConnected: true,
      graphProgress: {
        batchIndex: 6,
        batchTotal: 81,
        tripleCount: 229,
        newTriples: 22,
        percent: 7.4,
        etaMs: 18600900,
        elapsedMs: 1488100,
      },
    });

    render(<GraphVisualizationTab store={makeStore({ status: 'processing', triple_count: 0 })} />);

    expect(screen.getByText('229')).toBeTruthy();
  });

  it('shows graph building status line with batch info and ETA', () => {
    setMockProgress({
      phase: 'graph_building',
      isConnected: true,
      graphProgress: {
        batchIndex: 6,
        batchTotal: 81,
        tripleCount: 229,
        newTriples: 22,
        percent: 7.4,
        etaMs: 18600900,
        elapsedMs: 1488100,
      },
    });

    render(<GraphVisualizationTab store={makeStore({ status: 'processing' })} />);

    const statusText = screen.getByText(/batch 6\/81/);
    expect(statusText).toBeTruthy();
    expect(statusText.textContent).toContain('229 triples');
    expect(statusText.textContent).toContain('ETA');
  });

  it('shows document processing status line', () => {
    setMockProgress({
      phase: 'documents',
      isConnected: true,
      documentProgress: {
        index: 3,
        total: 10,
        name: 'report.pdf',
        stage: 'chunking',
      },
    });

    render(<GraphVisualizationTab store={makeStore({ status: 'processing' })} />);

    const statusText = screen.getByText(/Document 3\/10/);
    expect(statusText).toBeTruthy();
    expect(statusText.textContent).toContain('report.pdf');
    expect(statusText.textContent).toContain('chunking');
  });

  it('shows real progress percentage during graph building', () => {
    setMockProgress({
      phase: 'graph_building',
      isConnected: true,
      graphProgress: {
        batchIndex: 40,
        batchTotal: 80,
        tripleCount: 500,
        newTriples: 10,
        percent: 50,
        etaMs: 60000,
        elapsedMs: 60000,
      },
    });

    render(<GraphVisualizationTab store={makeStore({ status: 'processing' })} />);

    expect(screen.getByText('50.0%')).toBeTruthy();
    expect(screen.getByText('Building graph')).toBeTruthy();
  });

  it('shows document phase percentage in progress bar', () => {
    setMockProgress({
      phase: 'documents',
      isConnected: true,
      documentProgress: {
        index: 5,
        total: 10,
        name: 'doc.pdf',
        stage: 'embedding',
      },
    });

    render(<GraphVisualizationTab store={makeStore({ status: 'processing' })} />);

    expect(screen.getByText('50.0%')).toBeTruthy();
    expect(screen.getByText('Processing documents')).toBeTruthy();
  });

  it('shows Stop button during processing', () => {
    setMockProgress({ phase: 'documents', isConnected: true });

    render(<GraphVisualizationTab store={makeStore({ status: 'processing' })} />);

    expect(screen.getByText('Stop')).toBeTruthy();
  });

  it('does not show progress bar when not processing', () => {
    render(<GraphVisualizationTab store={makeStore({ status: 'ready' })} />);

    expect(screen.queryByText('Building graph')).toBeNull();
    expect(screen.queryByText('Processing documents')).toBeNull();
    expect(screen.queryByText('Starting...')).toBeNull();
  });

  it('shows Starting... phase label before SSE events arrive', () => {
    setMockProgress({ phase: null, isConnected: false });

    render(<GraphVisualizationTab store={makeStore({ status: 'processing' })} />);

    expect(screen.getByText('Starting...')).toBeTruthy();
  });

  it('shows document ETA when available', () => {
    setMockProgress({
      phase: 'documents',
      isConnected: true,
      documentProgress: {
        index: 2,
        total: 5,
        name: 'file.pdf',
        stage: 'embedding',
        etaRemainingMs: 120000,
      },
    });

    render(<GraphVisualizationTab store={makeStore({ status: 'processing' })} />);

    const statusText = screen.getByText(/file\.pdf/);
    expect(statusText.textContent).toContain('ETA ~2m');
  });
});
