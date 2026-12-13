import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import LiveViewTable, { formatElapsed } from '../components/observability/LiveViewTable';
import type { LiveRunItem } from '../types/observability';

const NOW = new Date('2026-04-06T12:00:00Z');

function makeRun(overrides: Partial<LiveRunItem> = {}): LiveRunItem {
  return {
    thread_id: 'thread-1',
    workflow_id: 'wf-1',
    workflow_name: 'Email Bot',
    started_at: '2026-04-06T11:55:00Z',
    current_step: 'agent_a',
    status: 'running',
    ...overrides,
  };
}

describe('LiveViewTable', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.setSystemTime(NOW);
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it('renders column headers including Actions', () => {
    render(<LiveViewTable runs={[makeRun()]} loading={false} onForceStop={vi.fn()} />);

    expect(screen.getByText('Workflow Name')).toBeInTheDocument();
    expect(screen.getByText('DateTime Started')).toBeInTheDocument();
    expect(screen.getByText('Running For')).toBeInTheDocument();
    expect(screen.getByText('Current Step')).toBeInTheDocument();
    expect(screen.getByText('Status')).toBeInTheDocument();
    expect(screen.getByText('Actions')).toBeInTheDocument();
  });

  it('renders workflow name and current step', () => {
    render(<LiveViewTable runs={[makeRun()]} loading={false} />);

    expect(screen.getByText('Email Bot')).toBeInTheDocument();
    expect(screen.getByText('agent_a')).toBeInTheDocument();
  });

  it('renders status badges with correct labels', () => {
    const runs = [
      makeRun({ thread_id: 't1', status: 'running' }),
      makeRun({ thread_id: 't2', status: 'to_be_approved' }),
      makeRun({ thread_id: 't3', status: 'interrupted' }),
      makeRun({ thread_id: 't4', status: 'error' }),
    ];
    render(<LiveViewTable runs={runs} loading={false} />);

    expect(screen.getByText('Running')).toBeInTheDocument();
    expect(screen.getByText('To be approved')).toBeInTheDocument();
    expect(screen.getByText('Interrupted')).toBeInTheDocument();
    expect(screen.getByText('Error')).toBeInTheDocument();
  });

  it('says when a run stopped at its step limit', () => {
    render(<LiveViewTable runs={[makeRun({ status: 'error', reason: 'step_limit' })]} loading={false} />);
    expect(screen.getByText('Error')).toBeInTheDocument();
    expect(screen.getByText('Stopped at its step limit')).toBeInTheDocument();
  });

  it('gives no reason that it does not know', () => {
    render(<LiveViewTable runs={[makeRun({ status: 'error', reason: '' })]} loading={false} />);
    expect(screen.queryByText('Stopped at its step limit')).not.toBeInTheDocument();
  });

  it('shows empty state when no runs', () => {
    render(<LiveViewTable runs={[]} loading={false} />);
    expect(screen.getByText('No workflows currently running')).toBeInTheDocument();
  });

  it('shows loader when loading with no data', () => {
    render(<LiveViewTable runs={[]} loading={true} />);
    expect(screen.queryByText('No workflows currently running')).not.toBeInTheDocument();
  });

  it('shows active count badge', () => {
    render(<LiveViewTable runs={[makeRun(), makeRun({ thread_id: 't2' })]} loading={false} />);
    expect(screen.getByText('2 active')).toBeInTheDocument();
  });

  it('renders a Stop button for each run', () => {
    const runs = [
      makeRun({ thread_id: 't1' }),
      makeRun({ thread_id: 't2' }),
    ];
    render(<LiveViewTable runs={runs} loading={false} onForceStop={vi.fn()} />);
    const stopButtons = screen.getAllByRole('button', { name: /^stop/i });
    expect(stopButtons).toHaveLength(2);
  });

  it('calls onForceStop with the correct thread_id when Stop is clicked', () => {
    const onForceStop = vi.fn();
    render(
      <LiveViewTable
        runs={[makeRun({ thread_id: 'abc-123' })]}
        loading={false}
        onForceStop={onForceStop}
      />,
    );
    fireEvent.click(screen.getByRole('button', { name: /^stop/i }));
    expect(onForceStop).toHaveBeenCalledWith('abc-123');
  });

  it('disables the Stop button and shows Stopping text for in-progress stops', () => {
    const stoppingIds = new Set(['thread-1']);
    render(
      <LiveViewTable
        runs={[makeRun()]}
        loading={false}
        stoppingIds={stoppingIds}
        onForceStop={vi.fn()}
      />,
    );
    const btn = screen.getByRole('button', { name: /^stop/i });
    expect(btn).toBeDisabled();
    expect(screen.getByText('Stopping…')).toBeInTheDocument();
  });
});

describe('formatElapsed', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.setSystemTime(NOW);
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it('returns dash for null', () => {
    expect(formatElapsed(null)).toBe('—');
  });

  it('formats seconds', () => {
    const thirtySecsAgo = new Date(NOW.getTime() - 30_000).toISOString();
    expect(formatElapsed(thirtySecsAgo)).toBe('30s');
  });

  it('formats minutes and seconds', () => {
    const fiveMinAgo = new Date(NOW.getTime() - 5 * 60_000 - 12_000).toISOString();
    expect(formatElapsed(fiveMinAgo)).toBe('5m 12s');
  });

  it('formats hours and minutes', () => {
    const twoHoursAgo = new Date(NOW.getTime() - 2 * 3_600_000 - 15 * 60_000).toISOString();
    expect(formatElapsed(twoHoursAgo)).toBe('2h 15m');
  });
});
