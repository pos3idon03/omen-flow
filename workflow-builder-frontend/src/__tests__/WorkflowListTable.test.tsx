import { describe, it, expect } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import WorkflowListTable from '../components/observability/WorkflowListTable';
import type { WorkflowListItem } from '../types/observability';

function makeWorkflow(overrides: Partial<WorkflowListItem> = {}): WorkflowListItem {
  return {
    workflow_id: 'wf-1',
    workflow_name: 'Workflow A',
    total_runs: 10,
    prompt_tokens: 5000,
    completion_tokens: 3000,
    total_tokens: 8000,
    total_cost: 0.5,
    ...overrides,
  };
}

const WORKFLOWS: WorkflowListItem[] = [
  makeWorkflow({ workflow_id: 'wf-1', workflow_name: 'Cheap', total_cost: 0.1, total_runs: 50, total_tokens: 2000 }),
  makeWorkflow({ workflow_id: 'wf-2', workflow_name: 'Expensive', total_cost: 5.0, total_runs: 5, total_tokens: 100000 }),
  makeWorkflow({ workflow_id: 'wf-3', workflow_name: 'Medium', total_cost: 1.0, total_runs: 20, total_tokens: 50000 }),
];

function renderTable(workflows = WORKFLOWS) {
  return render(
    <MemoryRouter>
      <WorkflowListTable workflows={workflows} total={workflows.length} loading={false} />
    </MemoryRouter>,
  );
}

describe('WorkflowListTable', () => {
  it('renders rows sorted by total cost descending by default', () => {
    renderTable();
    const rows = screen.getAllByRole('row');
    const dataRows = rows.slice(1);
    expect(dataRows[0]).toHaveTextContent('Expensive');
    expect(dataRows[1]).toHaveTextContent('Medium');
    expect(dataRows[2]).toHaveTextContent('Cheap');
  });

  it('toggles sort direction when clicking the active column header', () => {
    renderTable();
    const costHeader = screen.getByText('Total Cost');
    fireEvent.click(costHeader);

    const rows = screen.getAllByRole('row').slice(1);
    expect(rows[0]).toHaveTextContent('Cheap');
    expect(rows[2]).toHaveTextContent('Expensive');
  });

  it('sorts by a different column when clicking a new header', () => {
    renderTable();
    const tokensHeader = screen.getByText('Total Tokens');
    fireEvent.click(tokensHeader);

    // useTableSort defaults new columns to ascending
    const rows = screen.getAllByRole('row').slice(1);
    expect(rows[0]).toHaveTextContent('Cheap');
    expect(rows[2]).toHaveTextContent('Expensive');
  });

  it('shows loading state when loading and no data', () => {
    render(
      <MemoryRouter>
        <WorkflowListTable workflows={[]} total={0} loading={true} />
      </MemoryRouter>,
    );
    expect(screen.queryByRole('table')).not.toBeInTheDocument();
  });

  it('shows empty state when not loading and no data', () => {
    render(
      <MemoryRouter>
        <WorkflowListTable workflows={[]} total={0} loading={false} />
      </MemoryRouter>,
    );
    expect(screen.getByText('No data retrieved')).toBeInTheDocument();
  });
});
