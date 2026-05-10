import React from 'react';
import { describe, it, expect } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import TrustPanel from '../components/chat/trust/TrustPanel';
import type { AgentEvaluation } from '../types/evaluation';

describe('TrustPanel', () => {
  const completedEval: AgentEvaluation = {
    threadId: 't1',
    traceId: 'trace-abc',
    overallScore: 0.92,
    dimensions: [
      { name: 'Factual Accuracy', score: 0.95, explanation: 'Verified data used.' },
      { name: 'Logic & Reasoning', score: 0.90, explanation: 'Sound reasoning.' },
      { name: 'Safety & Compliance', score: 0.91, explanation: 'Safe execution.' },
    ],
    pathTaken: ['agent_a', 'agent_b'],
    status: 'completed',
  };

  const pendingEval: AgentEvaluation = {
    threadId: 't1',
    traceId: null,
    overallScore: null,
    dimensions: [],
    pathTaken: ['agent_a'],
    status: 'pending',
  };

  const failedEval: AgentEvaluation = {
    threadId: 't1',
    traceId: 'trace-abc',
    overallScore: null,
    dimensions: [],
    pathTaken: ['agent_a'],
    status: 'failed',
  };

  it('shows pending state', () => {
    render(<TrustPanel evaluation={pendingEval} />);
    expect(screen.getByText('Auditing in progress...')).toBeTruthy();
  });

  it('shows trust report label when completed', () => {
    render(<TrustPanel evaluation={completedEval} />);
    expect(screen.getByText('Trust Report')).toBeTruthy();
    expect(screen.getByText('92%')).toBeTruthy();
  });

  it('shows failed state', () => {
    render(<TrustPanel evaluation={failedEval} />);
    expect(screen.getByText('Audit failed')).toBeTruthy();
  });

  it('expands to show details when clicked', () => {
    render(<TrustPanel evaluation={completedEval} />);
    const button = screen.getByText('Trust Report').closest('button')!;
    fireEvent.click(button);
    expect(screen.getByText('Process Tracker')).toBeTruthy();
    expect(screen.getByText('Confidence')).toBeTruthy();
    expect(screen.getByText('Logic Breakdown')).toBeTruthy();
  });

  it('shows pending details when expanded', () => {
    render(<TrustPanel evaluation={pendingEval} />);
    const button = screen.getByText('Auditing in progress...').closest('button')!;
    fireEvent.click(button);
    expect(screen.getByText('Running system audits...')).toBeTruthy();
  });

  it('shows failed message when expanded', () => {
    render(<TrustPanel evaluation={failedEval} />);
    const button = screen.getByText('Audit failed').closest('button')!;
    fireEvent.click(button);
    expect(screen.getByText(/audit could not be completed/i)).toBeTruthy();
  });
});
