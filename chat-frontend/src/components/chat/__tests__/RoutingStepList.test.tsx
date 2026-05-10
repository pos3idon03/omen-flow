import React from 'react';
import { render, screen } from '@testing-library/react';
import '@testing-library/jest-dom';
import { describe, expect, it } from 'vitest';
import RoutingStepList from '../RoutingStepList';
import type { RoutingStep } from '../../../types/execution';

describe('RoutingStepList', () => {
  it('renders nothing when steps is empty', () => {
    const { container } = render(<RoutingStepList steps={[]} />);
    expect(container.firstChild).toBeNull();
  });

  it('renders a single active step', () => {
    const steps: RoutingStep[] = [
      { step: 'analyzing', detail: 'Analyzing your request…', stepNumber: 1, totalSteps: 3, status: 'active' },
    ];
    render(<RoutingStepList steps={steps} />);
    expect(screen.getByText('Analyzing your request…')).toBeInTheDocument();
  });

  it('renders completed and active steps', () => {
    const steps: RoutingStep[] = [
      { step: 'analyzing', detail: 'Analyzing your request…', stepNumber: 1, totalSteps: 3, status: 'completed' },
      { step: 'evaluating', detail: 'Evaluating 5 workflows…', stepNumber: 2, totalSteps: 3, status: 'active' },
    ];
    render(<RoutingStepList steps={steps} />);
    expect(screen.getByText('Analyzing your request…')).toBeInTheDocument();
    expect(screen.getByText('Evaluating 5 workflows…')).toBeInTheDocument();
  });

  it('renders all three steps when routing completes', () => {
    const steps: RoutingStep[] = [
      { step: 'analyzing', detail: 'Analyzing your request…', stepNumber: 1, totalSteps: 3, status: 'completed' },
      { step: 'evaluating', detail: 'Evaluating 3 workflows…', stepNumber: 2, totalSteps: 3, status: 'completed' },
      { step: 'matched', detail: 'Selected: My Workflow', stepNumber: 3, totalSteps: 3, status: 'completed' },
    ];
    render(<RoutingStepList steps={steps} />);
    expect(screen.getByText('Selected: My Workflow')).toBeInTheDocument();
  });
});
