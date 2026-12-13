import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import EvaluationTab, {
  isErrorAnswer,
  faithfulnessStatus,
  latencyStatus,
  SummaryCard,
  ComparisonCard,
  PipelineResult,
} from '../components/rag/EvaluationTab';
import type { EvaluationResultItem, RAGStoreDetail } from '../types/rag';
import { asRole } from './asRole';

const stableAddToast = vi.fn();
vi.mock('../stores/uiStore', () => ({
  useUIStore: () => stableAddToast,
}));

vi.mock('../api/rag', () => ({
  listGroundTruth: vi.fn().mockResolvedValue([
    {
      id: 'q1',
      question: 'What is the policy?',
      expected_answer: 'The policy states that...',
      status: 'approved',
      is_synthetic: true,
      relevant_chunk_ids: [],
      created_at: '2026-01-01T00:00:00Z',
    },
  ]),
  getLatestEvaluation: vi.fn().mockResolvedValue(null),
  listEvaluationHistory: vi.fn().mockResolvedValue([]),
}));

// ---------------------------------------------------------------------------
// Helper function tests
// ---------------------------------------------------------------------------

beforeEach(() => asRole('Builder'));

describe('isErrorAnswer', () => {
  it('detects answers starting with "Error"', () => {
    expect(isErrorAnswer('Error generating answer: timeout')).toBe(true);
  });

  it('detects answers containing "Exception"', () => {
    expect(isErrorAnswer('litellm.APIConnectionException: connection refused')).toBe(true);
  });

  it('detects answers containing "Traceback"', () => {
    expect(isErrorAnswer('Traceback (most recent call last):\n  File ...')).toBe(true);
  });

  it('does not flag normal answers', () => {
    expect(isErrorAnswer('The capital of France is Paris.')).toBe(false);
  });

  it('does not flag empty strings', () => {
    expect(isErrorAnswer('')).toBe(false);
  });

  it('does not flag answers that mention "error" mid-sentence', () => {
    expect(isErrorAnswer('There was no error in this response.')).toBe(false);
  });

  it('is case-insensitive for Exception and Traceback', () => {
    expect(isErrorAnswer('some exception occurred')).toBe(true);
    expect(isErrorAnswer('TRACEBACK found')).toBe(true);
  });

  it('requires "Error" at the start of the string', () => {
    expect(isErrorAnswer('No Error here')).toBe(false);
  });
});

describe('faithfulnessStatus', () => {
  it('returns "success" for values >= 0.7', () => {
    expect(faithfulnessStatus(0.7)).toBe('success');
    expect(faithfulnessStatus(1.0)).toBe('success');
    expect(faithfulnessStatus(0.85)).toBe('success');
  });

  it('returns "neutral" for values between 0.3 and 0.7', () => {
    expect(faithfulnessStatus(0.3)).toBe('neutral');
    expect(faithfulnessStatus(0.5)).toBe('neutral');
    expect(faithfulnessStatus(0.69)).toBe('neutral');
  });

  it('returns "error" for values < 0.3', () => {
    expect(faithfulnessStatus(0.0)).toBe('error');
    expect(faithfulnessStatus(0.29)).toBe('error');
    expect(faithfulnessStatus(0.1)).toBe('error');
  });
});

describe('latencyStatus', () => {
  it('returns "success" for values <= 2s', () => {
    expect(latencyStatus(0.5)).toBe('success');
    expect(latencyStatus(2.0)).toBe('success');
  });

  it('returns "neutral" for values between 2s and 10s', () => {
    expect(latencyStatus(2.1)).toBe('neutral');
    expect(latencyStatus(5)).toBe('neutral');
    expect(latencyStatus(10)).toBe('neutral');
  });

  it('returns "warning" for values > 10s', () => {
    expect(latencyStatus(10.1)).toBe('warning');
    expect(latencyStatus(17.72)).toBe('warning');
    expect(latencyStatus(60)).toBe('warning');
  });
});

// ---------------------------------------------------------------------------
// SummaryCard rendering tests
// ---------------------------------------------------------------------------

describe('SummaryCard', () => {
  it('renders label and value', () => {
    render(<SummaryCard label="GraphRAG Faithfulness" value="85.0%" />);
    expect(screen.getByText('GraphRAG Faithfulness')).toBeInTheDocument();
    expect(screen.getByText('85.0%')).toBeInTheDocument();
  });

  it('applies success styling when status is "success"', () => {
    const { container } = render(<SummaryCard label="Faith" value="90%" status="success" />);
    const wrapper = container.firstElementChild!;
    expect(wrapper.className).toContain('bg-eval-success-bg');
    expect(wrapper.className).toContain('border-green-200');
  });

  it('applies error styling when status is "error"', () => {
    const { container } = render(<SummaryCard label="Faith" value="0.0%" status="error" />);
    const wrapper = container.firstElementChild!;
    expect(wrapper.className).toContain('bg-eval-error-bg');
    expect(wrapper.className).toContain('border-red-200');
  });

  it('applies warning styling when status is "warning"', () => {
    const { container } = render(<SummaryCard label="Latency" value="17.7s" status="warning" />);
    const wrapper = container.firstElementChild!;
    expect(wrapper.className).toContain('border-orange-200');
  });

  it('applies neutral styling by default', () => {
    const { container } = render(<SummaryCard label="MRR" value="0.500" />);
    const wrapper = container.firstElementChild!;
    expect(wrapper.className).toContain('bg-spotify-gray/30');
    expect(wrapper.className).toContain('border-transparent');
  });

  it('uses monospaced tabular font for value', () => {
    const { container } = render(<SummaryCard label="Test" value="42.0%" />);
    const valueEl = container.querySelector('.font-mono.tabular-nums');
    expect(valueEl).toBeInTheDocument();
    expect(valueEl!.textContent).toBe('42.0%');
  });
});

// ---------------------------------------------------------------------------
// PipelineResult rendering tests
// ---------------------------------------------------------------------------

function makePipelineData(overrides: Partial<EvaluationResultItem['graph_rag']> = {}): EvaluationResultItem['graph_rag'] {
  return {
    answer: 'The answer is 42.',
    faithfulness: 0.85,
    latency_s: 1.2,
    tokens: 150,
    retrieved_chunks: [],
    retrieval_metrics: null,
    ...overrides,
  };
}

describe('PipelineResult', () => {
  it('renders metric badges with correct values', () => {
    render(<PipelineResult label="GraphRAG" data={makePipelineData()} />);
    expect(screen.getByText('Faith: 85%')).toBeInTheDocument();
    expect(screen.getByText('Time: 1.2s')).toBeInTheDocument();
    expect(screen.getByText('Tokens: 150')).toBeInTheDocument();
  });

  it('renders answer as paragraph for normal answers', () => {
    const { container } = render(<PipelineResult label="GraphRAG" data={makePipelineData()} />);
    const p = container.querySelector('p.text-sm');
    expect(p).toBeInTheDocument();
    expect(p!.textContent).toBe('The answer is 42.');
    expect(container.querySelector('pre')).not.toBeInTheDocument();
  });

  it('renders answer in a code block for error answers', () => {
    const data = makePipelineData({ answer: 'Error generating answer: litellm.APIConnectionError: Connection refused' });
    const { container } = render(<PipelineResult label="GraphRAG" data={data} />);
    const pre = container.querySelector('pre');
    expect(pre).toBeInTheDocument();
    expect(pre!.className).toContain('bg-gray-900');
    const code = pre!.querySelector('code');
    expect(code).toBeInTheDocument();
    expect(code!.className).toContain('font-mono');
    expect(code!.textContent).toContain('litellm.APIConnectionError');
  });

  it('shows AlertTriangle icon for error answers', () => {
    const data = makePipelineData({ answer: 'Error generating answer: timeout' });
    const { container } = render(<PipelineResult label="GraphRAG" data={data} />);
    const svgs = container.querySelectorAll('svg');
    expect(svgs.length).toBeGreaterThan(0);
  });

  it('applies success background when faithfulness is high', () => {
    const data = makePipelineData({ faithfulness: 0.9 });
    const { container } = render(<PipelineResult label="GraphRAG" data={data} />);
    const answerP = container.querySelector('p.text-sm');
    expect(answerP!.className).toContain('bg-eval-success-bg');
  });

  it('applies default background when faithfulness is low', () => {
    const data = makePipelineData({ faithfulness: 0.1 });
    const { container } = render(<PipelineResult label="GraphRAG" data={data} />);
    const answerP = container.querySelector('p.text-sm');
    expect(answerP!.className).toContain('bg-spotify-black/30');
  });
});

// ---------------------------------------------------------------------------
// ComparisonCard rendering tests
// ---------------------------------------------------------------------------

function makeComparisonItem(overrides: Partial<EvaluationResultItem> = {}): EvaluationResultItem {
  return {
    question: 'What is the meaning of life?',
    expected_answer: 'The meaning of life is 42.',
    graph_rag: makePipelineData(),
    vector_rag: makePipelineData({ faithfulness: 0.5, latency_s: 3.5 }),
    ...overrides,
  };
}

describe('ComparisonCard', () => {
  it('renders the question header with correct zone background', () => {
    const { container } = render(<ComparisonCard item={makeComparisonItem()} index={0} />);
    const header = container.querySelector('.bg-eval-zone');
    expect(header).toBeInTheDocument();
    expect(header!.textContent).toContain('Q1: What is the meaning of life?');
  });

  it('renders the ground truth reference box with BookOpen icon label', () => {
    render(<ComparisonCard item={makeComparisonItem()} index={0} />);
    expect(screen.getByText('Reference Answer')).toBeInTheDocument();
    expect(screen.getByText('The meaning of life is 42.')).toBeInTheDocument();
  });

  it('renders ground truth box with eval-ground background', () => {
    const { container } = render(<ComparisonCard item={makeComparisonItem()} index={0} />);
    const gtBox = container.querySelector('.bg-eval-ground');
    expect(gtBox).toBeInTheDocument();
  });

  it('does not render ground truth box when expected_answer is empty', () => {
    const item = makeComparisonItem({ expected_answer: '' });
    const { container } = render(<ComparisonCard item={item} index={0} />);
    expect(container.querySelector('.bg-eval-ground')).not.toBeInTheDocument();
    expect(screen.queryByText('Reference Answer')).not.toBeInTheDocument();
  });

  it('renders distinct tinted columns for GraphRAG and VectorRAG', () => {
    const { container } = render(<ComparisonCard item={makeComparisonItem()} index={0} />);
    expect(container.querySelector('.bg-eval-graph-tint')).toBeInTheDocument();
    expect(container.querySelector('.bg-eval-vector-tint')).toBeInTheDocument();
  });

  it('renders both pipeline labels', () => {
    render(<ComparisonCard item={makeComparisonItem()} index={0} />);
    expect(screen.getByText('GraphRAG')).toBeInTheDocument();
    expect(screen.getByText('Vector RAG')).toBeInTheDocument();
  });
});

// ---------------------------------------------------------------------------
// EvaluationTab integration tests
// ---------------------------------------------------------------------------

const mockStore = {
  id: 'store-1',
  name: 'Test Store',
  description: 'A test store',
  status: 'ready',
  document_count: 0,
  triple_count: 0,
  created_at: '2026-01-01T00:00:00Z',
  updated_at: null,
  neo4j_database: null,
  error_message: null,
  config: {
    chunking: { strategy: 'fixed', chunk_size: 512, chunk_overlap: 50, semantic_threshold: 0.5 },
    ontology: { entity_types: [], relationship_types: [], custom_schema: {} },
    preprocessing: { clean_whitespace: true, remove_stop_words: false, ocr_images: false },
    llm_model: 'gpt-4o',
    embedding_model: 'text-embedding-3-small',
    retrieval: { use_keyword_search: false, use_multi_query: false, multi_query_count: 3, use_reranking: false, rrf_constant: 60 },
  },
  documents: [],
} as RAGStoreDetail;

describe('EvaluationTab UI changes', () => {
  async function renderAndWait() {
    let result: ReturnType<typeof render>;
    await act(async () => {
      result = render(<EvaluationTab store={mockStore} />);
    });
    await waitFor(() => {
      expect(screen.queryByText('Loading evaluation data...')).not.toBeInTheDocument();
    });
    return result!;
  }

  it('does not render an "Evaluate" sub-tab button', async () => {
    await renderAndWait();
    const buttons = screen.getAllByRole('button');
    const evalButton = buttons.find(
      (b) => b.textContent?.trim() === 'Evaluate',
    );
    expect(evalButton).toBeUndefined();
  });

  it('renders the "Run Evaluation" button', async () => {
    await renderAndWait();
    expect(screen.getByText('Run Evaluation')).toBeInTheDocument();
  });

  it('renders synthetic label with black text color', async () => {
    await renderAndWait();
    const badge = screen.getByText('synthetic');
    expect(badge.className).toContain('text-black');
    expect(badge.className).not.toContain('text-purple-300');
  });

  it('uses textarea elements for question and answer fields', async () => {
    const { container } = await renderAndWait();
    const textareas = container.querySelectorAll('textarea');
    expect(textareas.length).toBeGreaterThanOrEqual(2);
  });

  it('textarea fields have 3 rows and overflow-y-auto', async () => {
    const { container } = await renderAndWait();
    const textareas = container.querySelectorAll('textarea');
    for (const ta of textareas) {
      expect(ta.getAttribute('rows')).toBe('3');
      expect(ta.className).toContain('overflow-y-auto');
      expect(ta.className).toContain('resize-none');
    }
  });

  it('question and answer textareas are editable (not readOnly)', async () => {
    const { container } = await renderAndWait();
    const textareas = container.querySelectorAll('textarea');
    const questionTa = textareas[0];
    const answerTa = textareas[1];
    expect(questionTa.readOnly).toBe(false);
    expect(answerTa.readOnly).toBe(false);
  });

  it('typing in question textarea updates its value', async () => {
    const { container } = await renderAndWait();
    const textareas = container.querySelectorAll('textarea');
    const questionTa = textareas[0];
    fireEvent.change(questionTa, { target: { value: 'Edited question?' } });
    expect(questionTa.value).toBe('Edited question?');
  });

  it('typing in answer textarea updates its value', async () => {
    const { container } = await renderAndWait();
    const textareas = container.querySelectorAll('textarea');
    const answerTa = textareas[1];
    fireEvent.change(answerTa, { target: { value: 'Edited answer' } });
    expect(answerTa.value).toBe('Edited answer');
  });
});
