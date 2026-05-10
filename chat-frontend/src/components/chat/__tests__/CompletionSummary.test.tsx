import React from 'react';
import { render, screen } from '@testing-library/react';
import '@testing-library/jest-dom';
import { describe, expect, it } from 'vitest';
import CompletionSummary from '../CompletionSummary';

describe('CompletionSummary', () => {
  it('renders nothing when actualDuration is 0', () => {
    const { container } = render(
      <CompletionSummary actualDuration={0} stepsCount={3} expectedDuration={null} />,
    );
    expect(container.firstChild).toBeNull();
  });

  it('renders completion time and step count', () => {
    render(
      <CompletionSummary actualDuration={135_000} stepsCount={4} expectedDuration={null} />,
    );
    expect(screen.getByText(/Completed in 2m 15s/)).toBeInTheDocument();
    expect(screen.getByText('(4 steps)')).toBeInTheDocument();
  });

  it('shows faster than average when actual < expected', () => {
    render(
      <CompletionSummary actualDuration={60_000} stepsCount={2} expectedDuration={120_000} />,
    );
    expect(screen.getByText(/50% faster than average/)).toBeInTheDocument();
  });

  it('shows slower than average when actual > expected', () => {
    render(
      <CompletionSummary actualDuration={180_000} stepsCount={3} expectedDuration={120_000} />,
    );
    expect(screen.getByText(/50% slower than average/)).toBeInTheDocument();
  });

  it('handles singular step count', () => {
    render(
      <CompletionSummary actualDuration={30_000} stepsCount={1} expectedDuration={null} />,
    );
    expect(screen.getByText('(1 step)')).toBeInTheDocument();
  });

  it('renders duration under a minute correctly', () => {
    render(
      <CompletionSummary actualDuration={45_000} stepsCount={2} expectedDuration={null} />,
    );
    expect(screen.getByText(/Completed in 45s/)).toBeInTheDocument();
  });
});
