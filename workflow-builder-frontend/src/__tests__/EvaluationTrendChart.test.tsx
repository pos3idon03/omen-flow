import { afterEach, describe, it, expect, vi } from 'vitest';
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

  describe('once it has a size', () => {
    // A chart draws nothing until the browser has measured it.
    class Measured {
      constructor(private told: ResizeObserverCallback) {}
      observe() {
        this.told([{ contentRect: { width: 600, height: 250 } } as ResizeObserverEntry], this as never);
      }
      unobserve() {}
      disconnect() {}
    }
    const zone = process.env.TZ;
    afterEach(() => {
      vi.unstubAllGlobals();
      if (zone === undefined) delete process.env.TZ;
      else process.env.TZ = zone;
    });

    it('names its four lines', () => {
      vi.stubGlobal('ResizeObserver', Measured);
      render(<EvaluationTrendChart data={mockData} />);
      for (const name of ['Overall', 'Factual Accuracy', 'Logic & Reasoning', 'Safety & Compliance']) {
        expect(screen.getByText(name)).toBeInTheDocument();
      }
    });

    it.each(['America/Los_Angeles', 'Pacific/Auckland'])('shows the days that the server has counted, also in %s', (tz) => {
      process.env.TZ = tz;
      vi.stubGlobal('ResizeObserver', Measured);
      render(<EvaluationTrendChart data={mockData} />);
      expect(screen.getByText('Apr 1')).toBeInTheDocument();
      expect(screen.getByText('Apr 2')).toBeInTheDocument();
    });
  });
});
