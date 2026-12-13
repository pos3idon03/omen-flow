import React from 'react';
import { render, screen, fireEvent, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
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

const rowOf = (title: string) => screen.getByRole('button', { name: new RegExp(`^${title}`) }).closest('tr')!;

describe('ThreadsTable', () => {
  it('opens a thread with the keyboard, once', async () => {
    const onSelect = vi.fn();
    render(<ThreadsTable threads={[mockThreads[0]]} onSelect={onSelect} onDelete={vi.fn()} />);
    screen.getByRole('button', { name: /^Finance Workflow/ }).focus();
    await userEvent.keyboard('{Enter}');
    expect(onSelect.mock.calls).toEqual([[mockThreads[0]]]);
  });

  it('names the thread that its delete button deletes, and does not open it', async () => {
    const [onSelect, onDelete] = [vi.fn(), vi.fn()];
    render(<ThreadsTable threads={mockThreads} onSelect={onSelect} onDelete={onDelete} />);
    await userEvent.click(screen.getByRole('button', { name: 'Delete Finance Workflow' }));
    expect(onDelete.mock.calls).toEqual([[mockThreads[0]]]);
    expect(onSelect).not.toHaveBeenCalled();
  });

  it('says by which column it is sorted', async () => {
    render(<ThreadsTable threads={mockThreads} onSelect={vi.fn()} onDelete={vi.fn()} />);
    expect(screen.getByRole('columnheader', { name: 'Date' })).toHaveAttribute('aria-sort', 'descending');
    await userEvent.click(screen.getByRole('button', { name: 'Title' }));
    expect(screen.getByRole('columnheader', { name: 'Title' })).toHaveAttribute('aria-sort', 'ascending');
    expect(screen.getByRole('columnheader', { name: 'Date' })).toHaveAttribute('aria-sort', 'none');
  });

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
    const time = new Date(mockThreads[0].created_at);
    const shown = [time.getHours(), time.getMinutes()].map((n) => String(n).padStart(2, '0')).join(':');
    expect(within(rowOf('Finance Workflow')).getByRole('cell', { name: shown })).toBeInTheDocument();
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
    const long = { ...mockThreads[0], id: 't4', entity_name: 'Long question', query: ' One two  three four five six' };
    render(<ThreadsTable threads={[...mockThreads, long]} onSelect={vi.fn()} onDelete={vi.fn()} />);
    const cells = (title: string) => within(rowOf(title));
    expect(cells('Finance Workflow').getByRole('cell', { name: 'Review the quarterly budget' })).toBeInTheDocument();
    expect(cells('Long question').getByRole('cell', { name: 'One two three four five…' })).toBeInTheDocument();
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
