import React from 'react';
import { render, screen, fireEvent } from '@testing-library/react';
import '@testing-library/jest-dom';
import { describe, expect, it, vi } from 'vitest';
import ThreadsFilters, { applyFilters, getEmptyFilters } from '../components/threads/ThreadsFilters';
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

describe('applyFilters', () => {
  it('returns all threads with empty filters', () => {
    const result = applyFilters(mockThreads, getEmptyFilters());
    expect(result).toHaveLength(3);
  });

  it('filters by job role', () => {
    const filters = { ...getEmptyFilters(), jobRoles: ['Analyst'] };
    const result = applyFilters(mockThreads, filters);
    expect(result).toHaveLength(2);
    expect(result.every((t) => t.job_role_name === 'Analyst')).toBe(true);
  });

  it('filters by type', () => {
    const filters = { ...getEmptyFilters(), types: ['Deep Agent'] };
    const result = applyFilters(mockThreads, filters);
    expect(result).toHaveLength(1);
    expect(result[0].conversation_type).toBe('deep_agent');
  });

  it('filters by title (entity_name)', () => {
    const filters = { ...getEmptyFilters(), titles: ['Finance Workflow'] };
    const result = applyFilters(mockThreads, filters);
    expect(result).toHaveLength(1);
    expect(result[0].id).toBe('t1');
  });

  it('filters by date range', () => {
    const filters = { ...getEmptyFilters(), dateFrom: '2026-04-25', dateTo: '2026-04-26' };
    const result = applyFilters(mockThreads, filters);
    expect(result).toHaveLength(2);
    expect(result.some((t) => t.id === 't3')).toBe(false);
  });

  it('combines multiple filters', () => {
    const filters = { ...getEmptyFilters(), jobRoles: ['Analyst'], types: ['Workflow'] };
    const result = applyFilters(mockThreads, filters);
    expect(result).toHaveLength(1);
    expect(result[0].id).toBe('t1');
  });
});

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
});
