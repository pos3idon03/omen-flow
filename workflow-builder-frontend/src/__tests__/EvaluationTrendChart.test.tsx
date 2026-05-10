import { describe, it, expect } from 'vitest';
import { render, screen } from '@testing-library/react';
import EvaluationTrendChart from '../components/observability/EvaluationTrendChart';
import type { DailyEvaluationScore } from '../types/observability';

const mockData: DailyEvaluationScore[] = [
  {
    date: '2026-04-01',
    avg_overall: 0.85,
    avg_factual_accuracy: 0.9,
    avg_logic_reasoning: 0.8,
    avg_safety_compliance: 0.85,
  },
  {
    date: '2026-04-02',
    avg_overall: 0.78,
    avg_factual_accuracy: 0.82,
    avg_logic_reasoning: 0.75,
    avg_safety_compliance: 0.8,
  },
];

describe('EvaluationTrendChart', () => {
  it('renders chart title', () => {
    render(<EvaluationTrendChart data={mockData} />);
    expect(screen.getByText('Evaluation Scores Trend')).toBeInTheDocument();
  });

  it('renders nothing when data is empty', () => {
    const { container } = render(<EvaluationTrendChart data={[]} />);
    expect(container.innerHTML).toBe('');
  });

  it('renders legend labels', () => {
    render(<EvaluationTrendChart data={mockData} />);
    expect(screen.getByText('Overall')).toBeInTheDocument();
    expect(screen.getByText('Factual Accuracy')).toBeInTheDocument();
    expect(screen.getByText('Logic & Reasoning')).toBeInTheDocument();
    expect(screen.getByText('Safety & Compliance')).toBeInTheDocument();
  });
});
