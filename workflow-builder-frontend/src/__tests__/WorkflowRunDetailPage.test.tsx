import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, fireEvent, within } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import WorkflowDetailPage from '../pages/WorkflowRunDetailPage';
import * as observabilityApi from '../api/observability';
import type { WorkflowDetail, TraceListResponse } from '../types/observability';

vi.mock('../api/observability');

const mockDetail: WorkflowDetail = {
  workflow_id: 'wf-1',
  workflow_name: 'Email Bot',
  total_runs: 5,
  prompt_tokens: 3000,
  completion_tokens: 2000,
  total_cost: 0.50,
  cost_per_run: 0.10,
  tokens_per_run_input: 600,
  tokens_per_run_output: 400,
  daily_runs: [
    { date: '2026-03-22', count: 3 },
    { date: '2026-03-23', count: 2 },
  ],
  evaluation_averages: {
    avg_overall: 0.82,
    avg_factual_accuracy: 0.88,
    avg_logic_reasoning: 0.79,
    avg_safety_compliance: 0.85,
    evaluated_runs: 3,
  },
  daily_evaluation_scores: [
    { date: '2026-03-22', avg_overall: 0.85, avg_factual_accuracy: 0.9, avg_logic_reasoning: 0.8, avg_safety_compliance: 0.85 },
    { date: '2026-03-23', avg_overall: 0.78, avg_factual_accuracy: 0.85, avg_logic_reasoning: 0.75, avg_safety_compliance: 0.82 },
  ],
};

const mockTraces: TraceListResponse = {
  data: [
    {
      thread_id: 't-1',
      workflow_name: 'Email Bot',
      prompt_tokens: 600,
      completion_tokens: 400,
      started_at: '2026-03-22T12:00:00Z',
      duration_ms: 5000,
      total_cost: 0.10,
      evaluation: {
        overall_score: 0.85,
        dimensions: [
          { name: 'Factual Accuracy', score: 0.9, explanation: 'Good accuracy' },
          { name: 'Logic & Reasoning', score: 0.8, explanation: 'Sound logic' },
          { name: 'Safety & Compliance', score: 0.85, explanation: 'Safe execution' },
        ],
        status: 'completed',
        path_taken: ['router', 'agent_a'],
      },
    },
    {
      thread_id: 't-2',
      workflow_name: 'Email Bot',
      prompt_tokens: 500,
      completion_tokens: 300,
      started_at: '2026-03-22T14:00:00Z',
      duration_ms: 3200,
      total_cost: 0.08,
      evaluation: null,
    },
  ],
  total: 2,
};

function renderPage() {
  return render(
    <MemoryRouter initialEntries={['/observability/workflows/wf-1']}>
      <Routes>
        <Route path="/observability/workflows/:workflowId" element={<WorkflowDetailPage />} />
      </Routes>
    </MemoryRouter>,
  );
}

describe('WorkflowDetailPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(observabilityApi.fetchWorkflowDetail).mockResolvedValue(mockDetail);
    vi.mocked(observabilityApi.fetchWorkflowTraces).mockResolvedValue(mockTraces);
  });

  it('renders workflow name and summary stats', async () => {
    renderPage();

    await screen.findByRole('heading', { name: 'Email Bot' });

    const valueOf = (label: string) => screen.getByText(label, { selector: 'p' }).parentElement;
    expect(valueOf('Total Runs')).toHaveTextContent('Total Runs5');
    expect(valueOf('Total Cost')).toHaveTextContent('$0.500');
    expect(valueOf('Cost per Run')).toHaveTextContent('$0.100');
  });

  it('renders traces table', async () => {
    renderPage();

    await waitFor(() => {
      expect(screen.getByText('Traces')).toBeInTheDocument();
    });

    expect(screen.getByText('t-1')).toBeInTheDocument();
    expect(screen.getByText('t-2')).toBeInTheDocument();
  });

  it('shows back to observability link', async () => {
    renderPage();

    await screen.findByRole('heading', { name: 'Email Bot' });

    const link = screen.getByRole('link', { name: 'Back to Observability' });
    expect(link).toHaveAttribute('href', '/observability');
  });

  it('shows "No data retrieved" when detail is null', async () => {
    vi.mocked(observabilityApi.fetchWorkflowDetail).mockRejectedValue(new Error('Not found'));

    renderPage();

    await waitFor(() => {
      expect(screen.getByText('Not found')).toBeInTheDocument();
    });
  });

  it('renders Evaluation column header in traces table', async () => {
    renderPage();

    expect(await screen.findByRole('columnheader', { name: 'Evaluation' })).toBeInTheDocument();
  });

  it('renders evaluation scores for traces that have evaluations', async () => {
    renderPage();

    const row = (await screen.findByText('t-1')).closest('tr')!;
    for (const score of ['90%', '80%', '85%']) expect(within(row).getByText(score)).toBeInTheDocument();
    const other = screen.getByText('t-2').closest('tr')!;
    expect(within(other).queryByText(/%/)).not.toBeInTheDocument();
  });

  it('renders evaluation average stat cards', async () => {
    renderPage();

    await waitFor(() => {
      expect(screen.getByText('Avg Overall Score')).toBeInTheDocument();
    });

    expect(screen.getByText('Avg Factual Accuracy')).toBeInTheDocument();
    expect(screen.getByText('Avg Logic & Reasoning')).toBeInTheDocument();
    expect(screen.getByText('Avg Safety & Compliance')).toBeInTheDocument();
    expect(screen.getByText('82%')).toBeInTheDocument();
  });

  it('opens evaluation detail modal when eye icon is clicked', async () => {
    renderPage();

    await waitFor(() => {
      expect(screen.getByText('t-1')).toBeInTheDocument();
    });

    const eyeButton = screen.getByTitle('Check Evaluation');
    fireEvent.click(eyeButton);

    await waitFor(() => {
      expect(screen.getByText('Evaluation Details')).toBeInTheDocument();
    });

    expect(screen.getByText('Good accuracy')).toBeInTheDocument();
    expect(screen.getByText('Sound logic')).toBeInTheDocument();
    expect(screen.getByText('Safe execution')).toBeInTheDocument();
  });

  it('closes evaluation modal on close button click', async () => {
    renderPage();

    await waitFor(() => {
      expect(screen.getByText('t-1')).toBeInTheDocument();
    });

    const eyeButton = screen.getByTitle('Check Evaluation');
    fireEvent.click(eyeButton);

    await waitFor(() => {
      expect(screen.getByText('Evaluation Details')).toBeInTheDocument();
    });

    const closeButton = screen.getByLabelText('Close');
    fireEvent.click(closeButton);

    await waitFor(() => {
      expect(screen.queryByText('Evaluation Details')).not.toBeInTheDocument();
    });
  });
});
