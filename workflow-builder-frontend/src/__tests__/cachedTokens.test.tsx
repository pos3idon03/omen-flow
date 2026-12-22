import { afterEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import SummaryCards from '../components/analytics/SummaryCards';
import TokenUsageChart from '../components/analytics/TokenUsageChart';

const COSTS = { prompt_tokens_cost: 0, completion_tokens_cost: 0, total_cost: 0 };
const SUMMARY = { ...COSTS, total_tokens: 1200, total_runs: 1, avg_tokens_per_run: 1200, top_model: 'gpt-4o', period_days: 7 };

describe('the cached share of the input', () => {
  it.each([
    [1000, 690, '69% of input cached'],
    [1000, 1000, '100% of input cached'],
    [1000, 1, '<1% of input cached'],
  ])('of %i input tokens with %i cached is "%s"', (prompt, cached, text) => {
    render(<SummaryCards summary={{ ...SUMMARY, prompt_tokens: prompt, cached_prompt_tokens: cached }} />);
    expect(screen.getByText(text)).toBeInTheDocument();
    expect(screen.getAllByText('1.2K')).toHaveLength(2);
  });

  it.each([
    ['nothing is cached', { prompt_tokens: 1000, cached_prompt_tokens: 0 }],
    ['there is no input', { prompt_tokens: 0, cached_prompt_tokens: 0 }],
    ['the server does not send it', {}],
  ])('is hidden when %s', (_when, tokens) => {
    render(<SummaryCards summary={{ ...SUMMARY, ...tokens }} />);
    expect(screen.queryByText(/cached/)).not.toBeInTheDocument();
  });
});

describe('the tooltip of the token usage chart', () => {
  // A chart draws nothing until the browser has measured it.
  class Measured {
    constructor(private told: ResizeObserverCallback) {}
    observe() {
      this.told([{ contentRect: { width: 600, height: 300 } } as ResizeObserverEntry], this as never);
    }
    unobserve() {}
    disconnect() {}
  }
  afterEach(() => vi.unstubAllGlobals());

  it.each([
    [800, '1.0K (800 of these cached)'],
    [0, '1.0K'],
    [undefined, '1.0K'],
  ])('with %s cached tokens says "%s" for the prompt', async (cached, text) => {
    vi.stubGlobal('ResizeObserver', Measured);
    const { container } = render(
      <TokenUsageChart data={[{ ...COSTS, date: '2026-12-10', prompt_tokens: 1000, cached_prompt_tokens: cached, completion_tokens: 200, total_tokens: 1200 }]} />,
    );
    fireEvent.focus(container.querySelector('svg[role="application"]')!);
    expect(await screen.findByText(text)).toBeInTheDocument();
    expect(container.querySelectorAll('.recharts-tooltip-item')).toHaveLength(2);
  });
});
