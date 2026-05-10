import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import type { RAGStoreDetail, RAGStoreConfig } from '../types/rag';

vi.mock('../stores/uiStore', () => ({
  useUIStore: () => vi.fn(),
}));

vi.mock('../stores/ragStore', () => ({
  useRAGStore: vi.fn(),
}));

const stableFetchConfigs = vi.fn();
const mockLLMState = {
  configs: [] as unknown[],
  fetchConfigs: stableFetchConfigs,
};
vi.mock('../stores/llmStore', () => ({
  useLLMStore: vi.fn((selector: (s: typeof mockLLMState) => unknown) => selector(mockLLMState)),
}));

vi.mock('../api/rag', () => ({
  queryRAG: vi.fn(),
  getRAGStatus: vi.fn(),
  triggerExtraction: vi.fn(),
  cancelExtraction: vi.fn(),
}));

vi.mock('../components/shared/ChatMarkdown', () => ({
  default: ({ content }: { content: string }) => (
    <div data-testid="chat-markdown">{content}</div>
  ),
}));

const DEFAULT_CONFIG: RAGStoreConfig = {
  chunking: { strategy: 'fixed', chunk_size: 512, chunk_overlap: 50, semantic_threshold: 0.5 },
  ontology: { entity_types: ['Person'], relationship_types: ['KNOWS'], custom_schema: {} },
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
};

function makeStore(overrides: Partial<RAGStoreDetail> = {}): RAGStoreDetail {
  return {
    id: 'store-1',
    name: 'Test Store',
    description: '',
    mode: 'graph',
    status: 'ready',
    document_count: 5,
    triple_count: 100,
    created_at: null,
    updated_at: null,
    config: { ...DEFAULT_CONFIG },
    neo4j_database: 'neo4j',
    error_message: null,
    documents: [],
    ...overrides,
  };
}

beforeEach(() => {
  vi.clearAllMocks();
});

describe('RAGStoreMode - QueryPlaygroundTab', () => {
  it('shows graph toggle for graph-mode stores', async () => {
    const QueryPlaygroundTab = (await import('../components/rag/QueryPlaygroundTab')).default;
    render(<QueryPlaygroundTab store={makeStore({ mode: 'graph' })} />);

    expect(screen.getByText('Graph')).toBeTruthy();
    expect(screen.getByText('Vector')).toBeTruthy();
  });

  it('hides graph toggle for vector-mode stores', async () => {
    const QueryPlaygroundTab = (await import('../components/rag/QueryPlaygroundTab')).default;
    render(<QueryPlaygroundTab store={makeStore({ mode: 'vector' })} />);

    expect(screen.queryByText('Graph')).toBeNull();
    expect(screen.getByText('Vector')).toBeTruthy();
  });
});

describe('RAGStoreMode - ExtractionConfigTab', () => {
  it('shows ontology section for graph-mode stores', async () => {
    const ExtractionConfigTab = (await import('../components/rag/ExtractionConfigTab')).default;
    render(
      <ExtractionConfigTab
        store={makeStore({ mode: 'graph' })}
        mode="graph"
        onSave={vi.fn()}
        onExtract={vi.fn()}
        onCancel={vi.fn()}
        saving={false}
      />,
    );

    expect(screen.getByText('Entity Extraction Schema')).toBeTruthy();
  });

  it('hides ontology section for vector-mode stores', async () => {
    const ExtractionConfigTab = (await import('../components/rag/ExtractionConfigTab')).default;
    render(
      <ExtractionConfigTab
        store={makeStore({ mode: 'vector' })}
        mode="vector"
        onSave={vi.fn()}
        onExtract={vi.fn()}
        onCancel={vi.fn()}
        saving={false}
      />,
    );

    expect(screen.queryByText('Entity Extraction Schema')).toBeNull();
  });

  it('shows section-aware chunking strategy option', async () => {
    const ExtractionConfigTab = (await import('../components/rag/ExtractionConfigTab')).default;
    const { container } = render(
      <ExtractionConfigTab
        store={makeStore()}
        mode="graph"
        onSave={vi.fn()}
        onExtract={vi.fn()}
        onCancel={vi.fn()}
        saving={false}
      />,
    );

    const strategySelect = container.querySelector('select');
    expect(strategySelect).toBeTruthy();

    const options = Array.from(strategySelect!.querySelectorAll('option'));
    const optionValues = options.map((o) => o.value);
    expect(optionValues).toContain('section');
    expect(optionValues).toContain('semantic');
    expect(optionValues).toContain('fixed');
  });

  it('hides extraction model for vector-mode stores', async () => {
    const ExtractionConfigTab = (await import('../components/rag/ExtractionConfigTab')).default;
    render(
      <ExtractionConfigTab
        store={makeStore({ mode: 'vector' })}
        mode="vector"
        onSave={vi.fn()}
        onExtract={vi.fn()}
        onCancel={vi.fn()}
        saving={false}
      />,
    );

    expect(screen.queryByText('Extraction Model')).toBeNull();
    expect(screen.getByText('Embedding Model')).toBeTruthy();
  });

  it('shows extraction model for graph-mode stores', async () => {
    const ExtractionConfigTab = (await import('../components/rag/ExtractionConfigTab')).default;
    render(
      <ExtractionConfigTab
        store={makeStore({ mode: 'graph' })}
        mode="graph"
        onSave={vi.fn()}
        onExtract={vi.fn()}
        onCancel={vi.fn()}
        saving={false}
      />,
    );

    expect(screen.getByText('Extraction Model')).toBeTruthy();
    expect(screen.getByText('Embedding Model')).toBeTruthy();
  });
});
