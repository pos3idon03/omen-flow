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
      { node: 'page_user', status: 'completed', tools: ['playwright_browser_navigate'] },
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
        tools: ['playwright_browser_navigate', 'playwright_browser_click'],
      },
      {
        node: 'crawler',
        status: 'active',
        tools: ['firecrawl_scrape'],
      },
    ];
    render(<AgentStepList trajectory={steps} activeNode="crawler" />);

    expect(screen.queryByText('playwright_browser_navigate')).not.toBeInTheDocument();
    expect(screen.queryByText('playwright_browser_click')).not.toBeInTheDocument();
    expect(screen.queryByText('firecrawl_scrape')).not.toBeInTheDocument();
  });
});
