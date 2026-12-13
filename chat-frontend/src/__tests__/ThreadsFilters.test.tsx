import React from 'react';
import { render, screen, fireEvent } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import '@testing-library/jest-dom';
import { describe, expect, it, vi } from 'vitest';
import ThreadsFilters, { getEmptyFilters } from '../components/threads/ThreadsFilters';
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
    job_role_name: 'Analyst',
    conversation_type: 'agent',
    title: 'Quick Chat',
    query: null,
    created_at: '2026-04-20T08:15:00Z',
    kind: 'chat',
    entity_name: 'Support Agent',
  },
];

describe('ThreadsFilters component', () => {
  it('renders all four filter controls', () => {
    const onChange = vi.fn();
    render(
      <ThreadsFilters
        threads={mockThreads}
        filters={getEmptyFilters()}
        onChange={onChange}
      />,
    );
    expect(screen.getByText('Job Role')).toBeInTheDocument();
    expect(screen.getByText('Type')).toBeInTheDocument();
    expect(screen.getByText('Title')).toBeInTheDocument();
    expect(screen.getByText('From')).toBeInTheDocument();
    expect(screen.getByText('To')).toBeInTheDocument();
  });

  it('opens dropdown when clicked', () => {
    const onChange = vi.fn();
    render(
      <ThreadsFilters
        threads={mockThreads}
        filters={getEmptyFilters()}
        onChange={onChange}
      />,
    );
    fireEvent.click(screen.getByText('Job Role'));
    expect(screen.getByText('Analyst')).toBeInTheDocument();
    expect(screen.getByText('Deep Agent')).toBeInTheDocument();
  });

  it('shows selected count in filter button', () => {
    const onChange = vi.fn();
    const filters = { ...getEmptyFilters(), jobRoles: ['Analyst'] };
    render(
      <ThreadsFilters
        threads={mockThreads}
        filters={filters}
        onChange={onChange}
      />,
    );
    expect(screen.getByText('Job Role (1)')).toBeInTheDocument();
  });

  it('takes one filter away with a button of its own', async () => {
    const onChange = vi.fn();
    const filters = { ...getEmptyFilters(), jobRoles: ['Analyst'], types: ['Agent'] };
    render(<ThreadsFilters threads={mockThreads} filters={filters} onChange={onChange} />);
    screen.getByRole('button', { name: 'Job Role (1)' }).focus();
    await userEvent.keyboard('{Enter}{Tab}{Enter}');
    expect(onChange.mock.calls).toEqual([[{ ...filters, jobRoles: [] }]]);
  });
});
