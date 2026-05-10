import React from 'react';
import { render, screen, fireEvent } from '@testing-library/react';
import '@testing-library/jest-dom';
import { describe, expect, it, vi } from 'vitest';
import ThreadsTable from '../components/threads/ThreadsTable';
import type { UnifiedThreadRecord } from '../api/history';

const mockThreads: UnifiedThreadRecord[] = [
  {
    id: 't1',
    job_role_name: 'Analyst',
    conversation_type: 'workflow',
    title: 'Budget Review',
    query: 'Review the quarterly budget',
    created_at: '2026-04-25T10:30:00Z',
    kind: 'chat',
    entity_name: 'Finance Workflow',
  },
  {
    id: 't2',
    job_role_name: 'Deep Agent',
    conversation_type: 'deep_agent',
    title: 'Research Task',
    query: 'Find competitor pricing data',
    created_at: '2026-04-26T14:00:00Z',
    kind: 'deep_agent',
    entity_name: 'Deep Agent',
  },
  {
    id: 't3',
    job_role_name: null,
    conversation_type: 'agent',
    title: 'Quick Chat',
    query: null,
    created_at: '2026-04-24T08:15:00Z',
    kind: 'chat',
    entity_name: null,
  },
];

describe('ThreadsTable', () => {
  it('renders all thread rows with entity names in Title column', () => {
    render(<ThreadsTable threads={mockThreads} onSelect={vi.fn()} onDelete={vi.fn()} />);
    expect(screen.getByText('Finance Workflow')).toBeInTheDocument();
    expect(screen.getAllByText('Deep Agent').length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText('Not Defined')).toBeInTheDocument();
  });

  it('displays formatted date as DD/MM/YYYY', () => {
    render(<ThreadsTable threads={mockThreads} onSelect={vi.fn()} onDelete={vi.fn()} />);
    expect(screen.getByText('25/04/2026')).toBeInTheDocument();
    expect(screen.getByText('26/04/2026')).toBeInTheDocument();
  });

  it('displays formatted time as HH:mm', () => {
    render(<ThreadsTable threads={mockThreads} onSelect={vi.fn()} onDelete={vi.fn()} />);
    const timeCell = screen.getByText((content) => content.includes('10:30') || content.includes('13:30'));
    expect(timeCell).toBeInTheDocument();
  });

  it('shows type badges with correct labels', () => {
    render(<ThreadsTable threads={mockThreads} onSelect={vi.fn()} onDelete={vi.fn()} />);
    expect(screen.getByText('Workflow')).toBeInTheDocument();
    expect(screen.getAllByText('Deep Agent').length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText('Agent').length).toBeGreaterThanOrEqual(1);
  });

  it('shows dash for null job role', () => {
    render(<ThreadsTable threads={mockThreads} onSelect={vi.fn()} onDelete={vi.fn()} />);
    const dashes = screen.getAllByText('—');
    expect(dashes.length).toBeGreaterThanOrEqual(1);
  });

  it('summarizes query to 5 words max', () => {
    render(<ThreadsTable threads={mockThreads} onSelect={vi.fn()} onDelete={vi.fn()} />);
    expect(screen.getByText('Review the quarterly budget')).toBeInTheDocument();
    expect(screen.getByText('Find competitor pricing data')).toBeInTheDocument();
  });

  it('calls onSelect when a row is clicked', () => {
    const onSelect = vi.fn();
    render(<ThreadsTable threads={mockThreads} onSelect={onSelect} onDelete={vi.fn()} />);
    fireEvent.click(screen.getByText('Finance Workflow'));
    expect(onSelect).toHaveBeenCalledWith(mockThreads[0]);
  });

  it('sorts by column when header clicked', () => {
    render(<ThreadsTable threads={mockThreads} onSelect={vi.fn()} onDelete={vi.fn()} />);
    const titleHeader = screen.getByText('Title');
    fireEvent.click(titleHeader);

    const rows = screen.getAllByRole('row');
    const firstDataRow = rows[1];
    expect(firstDataRow.textContent).toContain('Deep Agent');
  });

  it('toggles sort direction on double click', () => {
    render(<ThreadsTable threads={mockThreads} onSelect={vi.fn()} onDelete={vi.fn()} />);
    const titleHeader = screen.getByText('Title');
    fireEvent.click(titleHeader);
    fireEvent.click(titleHeader);

    const rows = screen.getAllByRole('row');
    const firstDataRow = rows[1];
    expect(firstDataRow.textContent).toContain('Not Defined');
  });

  it('shows empty state when no threads', () => {
    render(<ThreadsTable threads={[]} onSelect={vi.fn()} onDelete={vi.fn()} />);
    expect(screen.getByText('No threads found')).toBeInTheDocument();
  });
});
