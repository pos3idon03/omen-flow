import React from 'react';
import { render, screen } from '@testing-library/react';
import '@testing-library/jest-dom';
import { describe, expect, it, vi } from 'vitest';
import WorkflowProgressBar from '../WorkflowProgressBar';

describe('WorkflowProgressBar', () => {
  it('renders a progress bar', () => {
    const startedAt = Date.now() - 30_000;
    const { container } = render(
      <WorkflowProgressBar startedAt={startedAt} expectedDuration={60_000} />,
    );
    const bar = container.querySelector('.rounded-full.h-1:not(.bg-surface-sunken)');
    expect(bar).toBeInTheDocument();
  });

  it('shows overdue message when elapsed exceeds expected', () => {
    const startedAt = Date.now() - 120_000;
    render(
      <WorkflowProgressBar startedAt={startedAt} expectedDuration={60_000} />,
    );
    expect(screen.getByText(/Taking longer than usual/)).toBeInTheDocument();
  });

  it('does not show overdue message when within expected time', () => {
    const startedAt = Date.now() - 10_000;
    render(
      <WorkflowProgressBar startedAt={startedAt} expectedDuration={60_000} />,
    );
    expect(screen.queryByText(/Taking longer than usual/)).toBeNull();
  });
});
