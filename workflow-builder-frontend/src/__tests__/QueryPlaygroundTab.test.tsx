import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor, act } from '@testing-library/react';
import QueryPlaygroundTab from '../components/rag/QueryPlaygroundTab';
import type { RAGStoreDetail, RAGQueryResult } from '../types/rag';
import * as ragApi from '../api/rag';

vi.mock('../stores/uiStore', () => ({
  useUIStore: () => vi.fn(),
}));

vi.mock('../api/rag', () => ({
  queryRAG: vi.fn(),
}));

vi.mock('../components/shared/ChatMarkdown', () => ({
  default: ({ content }: { content: string }) => (
    <div data-testid="chat-markdown">{content}</div>
  ),
}));

const mockedQueryRAG = vi.mocked(ragApi.queryRAG);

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

const mockResult: RAGQueryResult = {
  answer: 'The capital of France is Paris.',
  graph_context: [{ entity: 'France', relation: 'capital', target: 'Paris' }],
  vector_context: [{ chunk: 'France is a country...', score: 0.92 }],
  metadata: { latency_ms: 320, tokens: 150 },
};

beforeEach(() => {
  vi.clearAllMocks();
  mockedQueryRAG.mockResolvedValue(mockResult);
});

describe('QueryPlaygroundTab', () => {
  it('renders input and send button', () => {
    render(<QueryPlaygroundTab store={makeStore()} />);

    expect(screen.getByPlaceholderText('Ask a question about your knowledge base...')).toBeTruthy();
    expect(screen.getByRole('button', { name: '' })).toBeTruthy();
  });

  it('shows empty state message', () => {
    render(<QueryPlaygroundTab store={makeStore()} />);

    expect(screen.getByText('Ask a question to test your knowledge base.')).toBeTruthy();
  });

  it('disables input when store status is not ready', () => {
    render(<QueryPlaygroundTab store={makeStore({ status: 'processing' })} />);

    const textarea = screen.getByPlaceholderText('Store is not ready for queries');
    expect(textarea).toHaveProperty('disabled', true);
  });

  it('shows store status warning when not ready', () => {
    render(<QueryPlaygroundTab store={makeStore({ status: 'processing' })} />);

    expect(screen.getByText(/Store must be in "ready" status to query/)).toBeTruthy();
  });

  it('sends query on submit and displays answer', async () => {
    render(<QueryPlaygroundTab store={makeStore()} />);

    const textarea = screen.getByPlaceholderText('Ask a question about your knowledge base...');
    fireEvent.change(textarea, { target: { value: 'What is the capital of France?' } });

    const buttons = screen.getAllByRole('button');
    const sendButton = buttons.find((b) => !b.textContent?.includes('Clear'));
    await act(async () => {
      fireEvent.click(sendButton!);
    });

    expect(mockedQueryRAG).toHaveBeenCalledWith('store-1', {
      query: 'What is the capital of France?',
      top_k: 5,
      use_graph: true,
      use_vector: true,
    });

    await waitFor(() => {
      expect(screen.getByText('What is the capital of France?')).toBeTruthy();
      expect(screen.getByText('The capital of France is Paris.')).toBeTruthy();
    });
  });

  it('sends query on Enter key press', async () => {
    render(<QueryPlaygroundTab store={makeStore()} />);

    const textarea = screen.getByPlaceholderText('Ask a question about your knowledge base...');
    fireEvent.change(textarea, { target: { value: 'Test query' } });

    await act(async () => {
      fireEvent.keyDown(textarea, { key: 'Enter', shiftKey: false });
    });

    expect(mockedQueryRAG).toHaveBeenCalledTimes(1);
  });

  it('does not send on Shift+Enter (allows newline)', async () => {
    render(<QueryPlaygroundTab store={makeStore()} />);

    const textarea = screen.getByPlaceholderText('Ask a question about your knowledge base...');
    fireEvent.change(textarea, { target: { value: 'Test query' } });
    fireEvent.keyDown(textarea, { key: 'Enter', shiftKey: true });

    expect(mockedQueryRAG).not.toHaveBeenCalled();
  });

  it('respects use_graph toggle', async () => {
    render(<QueryPlaygroundTab store={makeStore()} />);

    const graphCheckbox = screen.getByLabelText(/Graph/);
    fireEvent.click(graphCheckbox);

    const textarea = screen.getByPlaceholderText('Ask a question about your knowledge base...');
    fireEvent.change(textarea, { target: { value: 'Test' } });

    const buttons = screen.getAllByRole('button');
    const sendButton = buttons.find((b) => !b.textContent?.includes('Clear'));
    await act(async () => {
      fireEvent.click(sendButton!);
    });

    expect(mockedQueryRAG).toHaveBeenCalledWith('store-1', expect.objectContaining({
      use_graph: false,
      use_vector: true,
    }));
  });

  it('respects use_vector toggle', async () => {
    render(<QueryPlaygroundTab store={makeStore()} />);

    const vectorCheckbox = screen.getByLabelText(/Vector/);
    fireEvent.click(vectorCheckbox);

    const textarea = screen.getByPlaceholderText('Ask a question about your knowledge base...');
    fireEvent.change(textarea, { target: { value: 'Test' } });

    const buttons = screen.getAllByRole('button');
    const sendButton = buttons.find((b) => !b.textContent?.includes('Clear'));
    await act(async () => {
      fireEvent.click(sendButton!);
    });

    expect(mockedQueryRAG).toHaveBeenCalledWith('store-1', expect.objectContaining({
      use_graph: true,
      use_vector: false,
    }));
  });

  it('shows context inspector when expanded', async () => {
    render(<QueryPlaygroundTab store={makeStore()} />);

    const textarea = screen.getByPlaceholderText('Ask a question about your knowledge base...');
    fireEvent.change(textarea, { target: { value: 'Test query' } });

    const buttons = screen.getAllByRole('button');
    const sendButton = buttons.find((b) => !b.textContent?.includes('Clear'));
    await act(async () => {
      fireEvent.click(sendButton!);
    });

    await waitFor(() => {
      expect(screen.getByText('The capital of France is Paris.')).toBeTruthy();
    });

    const contextToggle = screen.getByText(/Context & Metadata/);
    fireEvent.click(contextToggle);

    expect(screen.getByText('Metadata')).toBeTruthy();
    expect(screen.getByText(/Graph Context/)).toBeTruthy();
    expect(screen.getByText(/Vector Context/)).toBeTruthy();
  });

  it('clears conversation when clear button is clicked', async () => {
    render(<QueryPlaygroundTab store={makeStore()} />);

    const textarea = screen.getByPlaceholderText('Ask a question about your knowledge base...');
    fireEvent.change(textarea, { target: { value: 'Test query' } });

    const buttons = screen.getAllByRole('button');
    const sendButton = buttons.find((b) => !b.textContent?.includes('Clear'));
    await act(async () => {
      fireEvent.click(sendButton!);
    });

    await waitFor(() => {
      expect(screen.getByText('The capital of France is Paris.')).toBeTruthy();
    });

    const clearButton = screen.getByText('Clear');
    fireEvent.click(clearButton);

    expect(screen.queryByText('The capital of France is Paris.')).toBeNull();
    expect(screen.getByText('Ask a question to test your knowledge base.')).toBeTruthy();
  });

  it('shows error message on API failure', async () => {
    mockedQueryRAG.mockRejectedValueOnce(new Error('Network error'));

    render(<QueryPlaygroundTab store={makeStore()} />);

    const textarea = screen.getByPlaceholderText('Ask a question about your knowledge base...');
    fireEvent.change(textarea, { target: { value: 'Test query' } });

    const buttons = screen.getAllByRole('button');
    const sendButton = buttons.find((b) => !b.textContent?.includes('Clear'));
    await act(async () => {
      fireEvent.click(sendButton!);
    });

    await waitFor(() => {
      expect(screen.getByText('Failed to get a response. Please try again.')).toBeTruthy();
    });
  });

  it('does not send empty queries', () => {
    render(<QueryPlaygroundTab store={makeStore()} />);

    const textarea = screen.getByPlaceholderText('Ask a question about your knowledge base...');
    fireEvent.change(textarea, { target: { value: '   ' } });

    const buttons = screen.getAllByRole('button');
    const sendButton = buttons.find((b) => !b.textContent?.includes('Clear'));
    fireEvent.click(sendButton!);

    expect(mockedQueryRAG).not.toHaveBeenCalled();
  });
});
