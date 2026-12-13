import React from 'react';
import { render, screen } from '@testing-library/react';
import '@testing-library/jest-dom';
import { describe, expect, it } from 'vitest';
import AgentStepList from '../AgentStepList';
import type { TrajectoryStep } from '../../../types/evaluation';

describe('AgentStepList', () => {
  it('renders nothing when trajectory is empty', () => {
    const { container } = render(
      <AgentStepList trajectory={[]} activeNode={null} />,
    );
    expect(container.firstChild).toBeNull();
  });

  it('renders completed steps with check indicators', () => {
    const steps: TrajectoryStep[] = [
      { node: 'orchestrator', status: 'completed', tools: [] },
      { node: 'page_user', status: 'completed', tools: ['searxng_search'] },
    ];
    render(<AgentStepList trajectory={steps} activeNode={null} />);

    const labels = screen.getAllByText(/Processing with/);
    expect(labels).toHaveLength(2);
  });

  it('highlights the active step differently from completed steps', () => {
    const steps: TrajectoryStep[] = [
      { node: 'orchestrator', status: 'completed', tools: [] },
      { node: 'crawler', status: 'active', tools: [] },
    ];
    render(<AgentStepList trajectory={steps} activeNode="crawler" />);

    const activeLabel = screen.getByText(/Processing with Crawler/);
    expect(activeLabel).toHaveClass('text-spotify-green');

    const completedLabel = screen.getByText(/Processing with Orchestrator/);
    expect(completedLabel).toHaveClass('text-spotify-silver');
  });

  it('does not render tool badges even when step has tools', () => {
    const steps: TrajectoryStep[] = [
      {
        node: 'page_user',
        status: 'completed',
        tools: ['searxng_search', 'searxng_news_search'],
      },
      {
        node: 'crawler',
        status: 'active',
        tools: ['excel_read_sheet'],
      },
    ];
    render(<AgentStepList trajectory={steps} activeNode="crawler" />);

    expect(screen.queryByText('searxng_search')).not.toBeInTheDocument();
    expect(screen.queryByText('searxng_news_search')).not.toBeInTheDocument();
    expect(screen.queryByText('excel_read_sheet')).not.toBeInTheDocument();
  });
});
