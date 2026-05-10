import { describe, it, expect } from 'vitest';
import { renderHook, act } from '@testing-library/react';
import { useTableSort } from '../hooks/useTableSort';

interface TestItem {
  name: string;
  age: number;
  created_at: string | null;
  score?: number | null;
}

const ITEMS: TestItem[] = [
  { name: 'Charlie', age: 30, created_at: '2026-03-01T00:00:00Z', score: 85 },
  { name: 'alice', age: 25, created_at: '2026-01-01T00:00:00Z', score: 92 },
  { name: 'Bob', age: 35, created_at: '2026-02-01T00:00:00Z', score: null },
  { name: 'diana', age: 28, created_at: null, score: 78 },
];

describe('useTableSort', () => {
  it('sorts by default key and direction', () => {
    const { result } = renderHook(() =>
      useTableSort({ items: ITEMS, defaultSortKey: 'name', defaultDirection: 'asc' }),
    );

    expect(result.current.sortKey).toBe('name');
    expect(result.current.sortDirection).toBe('asc');
    expect(result.current.sortedItems.map((i) => i.name)).toEqual([
      'alice', 'Bob', 'Charlie', 'diana',
    ]);
  });

  it('defaults direction to asc when not specified', () => {
    const { result } = renderHook(() =>
      useTableSort({ items: ITEMS, defaultSortKey: 'name' }),
    );
    expect(result.current.sortDirection).toBe('asc');
  });

  it('toggles direction on same column click', () => {
    const { result } = renderHook(() =>
      useTableSort({ items: ITEMS, defaultSortKey: 'name', defaultDirection: 'asc' }),
    );

    act(() => result.current.onSort('name'));
    expect(result.current.sortDirection).toBe('desc');
    expect(result.current.sortedItems.map((i) => i.name)).toEqual([
      'diana', 'Charlie', 'Bob', 'alice',
    ]);

    act(() => result.current.onSort('name'));
    expect(result.current.sortDirection).toBe('asc');
  });

  it('resets to ascending when switching to a new column', () => {
    const { result } = renderHook(() =>
      useTableSort({ items: ITEMS, defaultSortKey: 'name', defaultDirection: 'desc' }),
    );

    expect(result.current.sortDirection).toBe('desc');

    act(() => result.current.onSort('age'));
    expect(result.current.sortKey).toBe('age');
    expect(result.current.sortDirection).toBe('asc');
  });

  it('sorts numbers correctly', () => {
    const { result } = renderHook(() =>
      useTableSort({ items: ITEMS, defaultSortKey: 'age', defaultDirection: 'asc' }),
    );

    expect(result.current.sortedItems.map((i) => i.age)).toEqual([25, 28, 30, 35]);
  });

  it('sorts numbers descending', () => {
    const { result } = renderHook(() =>
      useTableSort({ items: ITEMS, defaultSortKey: 'age', defaultDirection: 'desc' }),
    );

    expect(result.current.sortedItems.map((i) => i.age)).toEqual([35, 30, 28, 25]);
  });

  it('pushes null/undefined values to the end regardless of direction', () => {
    const { result } = renderHook(() =>
      useTableSort({ items: ITEMS, defaultSortKey: 'created_at', defaultDirection: 'asc' }),
    );

    const dates = result.current.sortedItems.map((i) => i.created_at);
    expect(dates[dates.length - 1]).toBeNull();

    act(() => result.current.onSort('created_at'));

    const datesDesc = result.current.sortedItems.map((i) => i.created_at);
    expect(datesDesc[datesDesc.length - 1]).toBeNull();
  });

  it('sorts date strings chronologically', () => {
    const { result } = renderHook(() =>
      useTableSort({ items: ITEMS, defaultSortKey: 'created_at', defaultDirection: 'desc' }),
    );

    const nonNullItems = result.current.sortedItems.filter((i) => i.created_at !== null);
    expect(nonNullItems.map((i) => i.name)).toEqual(['Charlie', 'Bob', 'alice']);
  });

  it('performs case-insensitive string comparison', () => {
    const { result } = renderHook(() =>
      useTableSort({ items: ITEMS, defaultSortKey: 'name', defaultDirection: 'asc' }),
    );

    expect(result.current.sortedItems.map((i) => i.name)).toEqual([
      'alice', 'Bob', 'Charlie', 'diana',
    ]);
  });

  it('supports custom accessors', () => {
    const accessors = {
      computed: (item: TestItem) => item.age * 2,
    };

    const { result } = renderHook(() =>
      useTableSort({
        items: ITEMS,
        defaultSortKey: 'computed',
        defaultDirection: 'asc',
        accessors,
      }),
    );

    expect(result.current.sortedItems.map((i) => i.age)).toEqual([25, 28, 30, 35]);
  });

  it('handles null scores with accessor', () => {
    const { result } = renderHook(() =>
      useTableSort({
        items: ITEMS,
        defaultSortKey: 'score',
        defaultDirection: 'desc',
      }),
    );

    const scores = result.current.sortedItems.map((i) => i.score);
    expect(scores[scores.length - 1]).toBeNull();
    expect(scores[0]).toBe(92);
  });

  it('does not mutate the original items array', () => {
    const original = [...ITEMS];
    renderHook(() =>
      useTableSort({ items: ITEMS, defaultSortKey: 'age', defaultDirection: 'desc' }),
    );
    expect(ITEMS).toEqual(original);
  });

  it('sorts arrays by length', () => {
    interface WithArr {
      id: string;
      tags: string[];
    }
    const items: WithArr[] = [
      { id: '1', tags: ['a', 'b', 'c'] },
      { id: '2', tags: ['a'] },
      { id: '3', tags: ['a', 'b'] },
    ];

    const { result } = renderHook(() =>
      useTableSort({ items, defaultSortKey: 'tags', defaultDirection: 'asc' }),
    );

    expect(result.current.sortedItems.map((i) => i.id)).toEqual(['2', '3', '1']);
  });
});
