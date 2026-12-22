import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { Global } from 'recharts';
import { MemoryRouter } from 'react-router-dom';
import * as observabilityApi from '../api/observability';
import SummaryCards from '../components/analytics/SummaryCards';
import TokenUsageChart from '../components/analytics/TokenUsageChart';
import AgentListTable from '../components/observability/AgentListTable';
import WorkflowListTable from '../components/observability/WorkflowListTable';
import AgentDetailPage from '../pages/AgentDetailPage';
import WorkflowRunDetailPage from '../pages/WorkflowRunDetailPage';

vi.mock('../api/observability');

const COSTS = { prompt_tokens_cost: 0, completion_tokens_cost: 0, total_cost: 0 };
const SUMMARY = { ...COSTS, total_tokens: 1200, total_runs: 1, avg_tokens_per_run: 1200, top_model: 'gpt-4o', period_days: 7 };
const ITEM = { total_runs: 1, prompt_tokens: 1_800_000, completion_tokens: 200_000, total_tokens: 2_000_000, total_cost: 0 };
type Row = [string, { cached_prompt_tokens?: number }];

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

describe('the token usage chart', () => {
  // A chart draws nothing until the browser has measured it.
  class Measured {
    constructor(private told: ResizeObserverCallback) {}
    observe() {
      this.told([{ contentRect: { width: 600, height: 300 } } as ResizeObserverEntry], this as never);
    }
    unobserve() {}
    disconnect() {}
  }
  // The bars grow from nothing in a browser; here they have their full height at once.
  beforeEach(() => { Global.isSsr = true; });
  afterEach(() => {
    Global.isSsr = false;
    vi.unstubAllGlobals();
  });

  function draw(...cached: (number | undefined)[]) {
    vi.stubGlobal('ResizeObserver', Measured);
    const data = cached.map((cached_prompt_tokens, i) => ({
      ...COSTS, date: `2026-12-1${i}`, prompt_tokens: 1000, cached_prompt_tokens, completion_tokens: 200, total_tokens: 1200,
    }));
    const { container } = render(<TokenUsageChart data={data} />);
    return {
      legend: () => screen.getAllByRole('listitem').map((li) => li.textContent),
      heights: () => [...container.querySelectorAll('.recharts-bar-rectangle path')].map((p) => Number(p.getAttribute('height'))),
      tooltip: async () => {
        fireEvent.focus(container.querySelector('svg[role="application"]')!);
        await screen.findByText('Total');
        return [...container.querySelectorAll('dt')].map((dt) => `${dt.textContent}: ${dt.nextSibling!.textContent}`);
      },
    };
  }

  it('splits the prompt in two parts and keeps the height of the bar', async () => {
    const whole = draw(0);
    await waitFor(() => expect(whole.heights()).toHaveLength(2));
    const [prompt, completion] = whole.heights();
    cleanup();

    const split = draw(800);
    await waitFor(() => expect(split.heights()).toHaveLength(3));
    const [cached, fresh, sameCompletion] = split.heights();
    expect(prompt).toBeGreaterThan(0);
    expect(cached + fresh).toBeCloseTo(prompt);
    expect(cached).toBeCloseTo(prompt * 0.8);
    expect(sameCompletion).toBeCloseTo(completion);
  });

  it('names the three parts, and counts the cached tokens once', async () => {
    const chart = draw(800);
    expect(chart.legend()).toEqual(['Cached prompt', 'New prompt', 'Completion']);
    expect(await chart.tooltip()).toEqual([
      'Cached prompt: 800 (80% of prompt)', 'New prompt: 200', 'Completion: 200', 'Total: 1.2K',
    ]);
  });

  it.each([0, undefined])('does not speak of a cache when the period has %s cached tokens', async (cached) => {
    const chart = draw(cached);
    expect(chart.legend()).toEqual(['Prompt', 'Completion']);
    expect(await chart.tooltip()).toEqual(['Prompt: 1.0K', 'Completion: 200', 'Total: 1.2K']);
  });

  it('does not call the prompt of a day new when only other days have cached tokens', async () => {
    const chart = draw(undefined, 800);
    expect(chart.legend()).toContain('Cached prompt');
    expect(await chart.tooltip()).toContain('Prompt: 1.0K');
  });

  it('never draws a new part below zero', async () => {
    expect(await draw(1500).tooltip()).toContain('New prompt: 0');
  });
});

describe.each([
  ['agents', (rows: Row[]) => <AgentListTable total={3} loading={false} agents={rows.map(([agent_name, t]) => ({ ...ITEM, ...t, agent_name, node_type: 'llm' }))} />],
  ['workflows', (rows: Row[]) => <WorkflowListTable total={3} loading={false} workflows={rows.map(([name, t]) => ({ ...ITEM, ...t, workflow_id: name, workflow_name: name }))} />],
])('the Cached column of the %s table', (_name, table) => {
  const rows: Row[] = [
    ['Some', { cached_prompt_tokens: 1_224_000 }],
    ['Missing', {}],
    ['Few', { cached_prompt_tokens: 500 }],
  ];
  const cells = () => screen.getAllByRole('row').slice(1).map((r) => [r.children[0].textContent, r.children[3].textContent]);

  it('shows the number and its share, and sorts a missing number as 0', () => {
    render(<MemoryRouter>{table(rows)}</MemoryRouter>);
    expect(screen.getAllByRole('columnheader')[3]).toHaveTextContent('Cached');
    fireEvent.click(screen.getByText('Cached'));
    expect(cells()).toEqual([['Missing', '–'], ['Few', '500 (<1%)'], ['Some', '1.2M (68%)']]);
    fireEvent.click(screen.getByText('Cached'));
    expect(cells().map(([name]) => name)).toEqual(['Some', 'Few', 'Missing']);
  });
});

describe.each([
  ['agent', <AgentDetailPage />],
  ['workflow', <WorkflowRunDetailPage />],
])('the details of one %s', (_name, page) => {
  it.each([
    [1_224_000, 'In: 1.8M, of which 1.2M (68%) cached / Out: 200.0K'],
    [undefined, 'In: 1.8M / Out: 200.0K'],
  ])('with %s cached tokens says "%s"', async (cached_prompt_tokens, text) => {
    const detail = { ...ITEM, cached_prompt_tokens, cost_per_run: 0, tokens_per_run_input: 0, tokens_per_run_output: 0, daily_runs: [] };
    vi.mocked(observabilityApi.fetchAgentDetail).mockResolvedValue({ ...detail, agent_name: 'A', node_type: 'llm' });
    vi.mocked(observabilityApi.fetchWorkflowDetail).mockResolvedValue({ ...detail, workflow_id: 'w', workflow_name: 'W' });
    vi.mocked(observabilityApi.fetchAgentTraces).mockResolvedValue({ data: [], total: 0 });
    vi.mocked(observabilityApi.fetchWorkflowTraces).mockResolvedValue({ data: [], total: 0 });
    render(<MemoryRouter>{page}</MemoryRouter>);
    expect(await screen.findByText(text)).toBeInTheDocument();
    // The total is input and output, without the cached part on top.
    expect(screen.getByText('2.0M')).toBeInTheDocument();
  });
});
