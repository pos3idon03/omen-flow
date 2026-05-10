import { describe, it, expect } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import WorkflowListTable from '../components/observability/WorkflowListTable';

const WORKFLOW = {
  workflow_id: 'wf-1',
  workflow_name: 'Email Bot',
  total_runs: 5,
  total_tokens: 1200,
  prompt_tokens: 700,
  completion_tokens: 500,
  total_cost: 0.04,
};

describe('WorkflowListTable', () => {
  it('renders workflow rows and detail links', () => {
    render(
      <MemoryRouter>
        <WorkflowListTable workflows={[WORKFLOW]} total={1} loading={false} />
      </MemoryRouter>,
    );

    expect(screen.getByText('Email Bot')).toBeInTheDocument();
    const link = screen.getByRole('link', { name: 'View details' });
    expect(link).toHaveAttribute('href', '/observability/workflows/wf-1');
  });

  it('shows "No data retrieved" when workflow list is empty', () => {
    render(
      <MemoryRouter>
        <WorkflowListTable workflows={[]} total={0} loading={false} />
      </MemoryRouter>,
    );

    expect(screen.getByText('No data retrieved')).toBeInTheDocument();
  });

  it('renders token columns', () => {
    render(
      <MemoryRouter>
        <WorkflowListTable workflows={[WORKFLOW]} total={1} loading={false} />
      </MemoryRouter>,
    );

    expect(screen.getByText('Input Tokens')).toBeInTheDocument();
    expect(screen.getByText('Output Tokens')).toBeInTheDocument();
    expect(screen.getByText('Total Tokens')).toBeInTheDocument();
  });
});
