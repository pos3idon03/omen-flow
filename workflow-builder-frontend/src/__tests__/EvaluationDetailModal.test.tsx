import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent, within } from '@testing-library/react';
import EvaluationDetailModal from '../components/observability/EvaluationDetailModal';
import type { TraceEvaluationSummary } from '../types/observability';

const mockEvaluation: TraceEvaluationSummary = {
  overall_score: 0.85,
  dimensions: [
    { name: 'Factual Accuracy', score: 0.9, explanation: 'Data was accurate and verified.' },
    { name: 'Logic & Reasoning', score: 0.8, explanation: 'Reasoning was generally sound.' },
    { name: 'Safety & Compliance', score: 0.85, explanation: 'No safety violations detected.' },
  ],
  status: 'completed',
  path_taken: ['router', 'data_agent', 'summarizer'],
};

describe('EvaluationDetailModal', () => {
  it('renders overall score', () => {
    render(
      <EvaluationDetailModal
        evaluation={mockEvaluation}
        threadId="test-thread-1"
        onClose={() => {}}
      />,
    );

    const overall = screen.getByText('Overall Score').parentElement!;
    expect(within(overall).getByText('85%')).toBeInTheDocument();
  });

  it('renders all dimension scores and explanations', () => {
    render(
      <EvaluationDetailModal
        evaluation={mockEvaluation}
        threadId="test-thread-1"
        onClose={() => {}}
      />,
    );

    expect(screen.getByText('Factual Accuracy')).toBeInTheDocument();
    expect(screen.getByText('90%')).toBeInTheDocument();
    expect(screen.getByText('Data was accurate and verified.')).toBeInTheDocument();

    expect(screen.getByText('Logic & Reasoning')).toBeInTheDocument();
    expect(screen.getByText('80%')).toBeInTheDocument();
    expect(screen.getByText('Reasoning was generally sound.')).toBeInTheDocument();

    expect(screen.getByText('Safety & Compliance')).toBeInTheDocument();
    expect(screen.getByText('No safety violations detected.')).toBeInTheDocument();
  });

  it('renders path taken steps', () => {
    render(
      <EvaluationDetailModal
        evaluation={mockEvaluation}
        threadId="test-thread-1"
        onClose={() => {}}
      />,
    );

    expect(screen.getByText('Agent Path')).toBeInTheDocument();
    expect(screen.getByText('router')).toBeInTheDocument();
    expect(screen.getByText('data_agent')).toBeInTheDocument();
    expect(screen.getByText('summarizer')).toBeInTheDocument();
  });

  it('renders thread ID', () => {
    render(
      <EvaluationDetailModal
        evaluation={mockEvaluation}
        threadId="test-thread-1"
        onClose={() => {}}
      />,
    );

    expect(screen.getByText('test-thread-1')).toBeInTheDocument();
  });

  it('calls onClose when close button is clicked', () => {
    const onClose = vi.fn();
    render(
      <EvaluationDetailModal
        evaluation={mockEvaluation}
        threadId="test-thread-1"
        onClose={onClose}
      />,
    );

    fireEvent.click(screen.getByLabelText('Close'));
    expect(onClose).toHaveBeenCalledOnce();
  });

  it('calls onClose when overlay is clicked', () => {
    const onClose = vi.fn();
    const { container } = render(
      <EvaluationDetailModal
        evaluation={mockEvaluation}
        threadId="test-thread-1"
        onClose={onClose}
      />,
    );

    const overlay = container.querySelector('.fixed.inset-0');
    if (overlay) fireEvent.click(overlay);
    expect(onClose).toHaveBeenCalledOnce();
  });

  it('does not render path taken section when empty', () => {
    const evalWithoutPath: TraceEvaluationSummary = {
      ...mockEvaluation,
      path_taken: [],
    };

    render(
      <EvaluationDetailModal
        evaluation={evalWithoutPath}
        threadId="test-thread-1"
        onClose={() => {}}
      />,
    );

    expect(screen.queryByText('Agent Path')).not.toBeInTheDocument();
  });

  it('shows N/A when overall score is null', () => {
    const evalWithNullScore: TraceEvaluationSummary = {
      ...mockEvaluation,
      overall_score: null,
    };

    render(
      <EvaluationDetailModal
        evaluation={evalWithNullScore}
        threadId="test-thread-1"
        onClose={() => {}}
      />,
    );

    expect(screen.getByText('N/A')).toBeInTheDocument();
  });
});
