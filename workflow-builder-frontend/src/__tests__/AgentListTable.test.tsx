import { describe, it, expect } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import AgentListTable from '../components/observability/AgentListTable';
import type { AgentListItem } from '../types/observability';

function makeAgent(overrides: Partial<AgentListItem> = {}): AgentListItem {
  return {
    agent_name: 'Agent A',
    node_type: 'llm',
    total_runs: 10,
    prompt_tokens: 5000,
    completion_tokens: 3000,
    total_tokens: 8000,
    total_cost: 0.5,
    ...overrides,
  };
}

const AGENTS: AgentListItem[] = [
  makeAgent({ agent_name: 'Cheap Agent', total_cost: 0.1, total_runs: 50, total_tokens: 2000 }),
  makeAgent({ agent_name: 'Expensive Agent', total_cost: 5.0, total_runs: 5, total_tokens: 100000 }),
  makeAgent({ agent_name: 'Medium Agent', total_cost: 1.0, total_runs: 20, total_tokens: 50000 }),
];

function renderTable(agents = AGENTS) {
  return render(
    <MemoryRouter>
      <AgentListTable agents={agents} total={agents.length} loading={false} />
    </MemoryRouter>,
  );
}

describe('AgentListTable', () => {
  it('renders rows sorted by total cost descending by default', () => {
    renderTable();
    const rows = screen.getAllByRole('row');
    const dataRows = rows.slice(1);
    expect(dataRows[0]).toHaveTextContent('Expensive Agent');
    expect(dataRows[1]).toHaveTextContent('Medium Agent');
    expect(dataRows[2]).toHaveTextContent('Cheap Agent');
  });

  it('toggles sort direction when clicking the active column header', () => {
    renderTable();
    const costHeader = screen.getByText('Total Cost');
    fireEvent.click(costHeader);

    const rows = screen.getAllByRole('row').slice(1);
    expect(rows[0]).toHaveTextContent('Cheap Agent');
    expect(rows[2]).toHaveTextContent('Expensive Agent');
  });

  it('sorts by a different column when clicking a new header', () => {
    renderTable();
    const tokensHeader = screen.getByText('Total Tokens');
    fireEvent.click(tokensHeader);

    // useTableSort defaults new columns to ascending
    const rows = screen.getAllByRole('row').slice(1);
    expect(rows[0]).toHaveTextContent('Cheap Agent');
    expect(rows[2]).toHaveTextContent('Expensive Agent');
  });

  it('resets page to 0 when sorting changes', () => {
    const manyAgents = Array.from({ length: 15 }, (_, i) =>
      makeAgent({ agent_name: `Agent ${i}`, total_cost: i * 0.1 }),
    );
    renderTable(manyAgents);

    const buttons = screen.getAllByRole('button');
    const nextPage = buttons[buttons.length - 1];
    fireEvent.click(nextPage);
    expect(screen.getByText('Page 2 of 2')).toBeInTheDocument();

    const tokensHeader = screen.getByText('Total Tokens');
    fireEvent.click(tokensHeader);

    expect(screen.getByText('Page 1 of 2')).toBeInTheDocument();
  });

  it('shows empty state when not loading and no data', () => {
    render(
      <MemoryRouter>
        <AgentListTable agents={[]} total={0} loading={false} />
      </MemoryRouter>,
    );
    expect(screen.getByText('No data retrieved')).toBeInTheDocument();
  });
});
