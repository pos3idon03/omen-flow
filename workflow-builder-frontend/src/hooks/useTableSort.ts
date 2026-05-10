import { useMemo, useState } from 'react';

export type SortDirection = 'asc' | 'desc';

export interface UseTableSortOptions<T> {
  items: T[];
  defaultSortKey: string;
  defaultDirection?: SortDirection;
  accessors?: Record<string, (item: T) => string | number | null | undefined>;
}

export interface UseTableSortReturn<T> {
  sortedItems: T[];
  sortKey: string;
  sortDirection: SortDirection;
  onSort: (key: string) => void;
}

function resolveValue<T>(
  item: T,
  key: string,
  accessors?: Record<string, (item: T) => string | number | null | undefined>,
): string | number | null | undefined {
  if (accessors?.[key]) {
    return accessors[key](item);
  }

  const value = (item as Record<string, unknown>)[key];

  if (value === null || value === undefined) return null;
  if (typeof value === 'string' || typeof value === 'number') return value;
  if (Array.isArray(value)) return value.length;
  return String(value);
}

function compareValues(
  a: string | number | null | undefined,
  b: string | number | null | undefined,
  direction: SortDirection,
): number {
  const aNull = a === null || a === undefined || a === '';
  const bNull = b === null || b === undefined || b === '';

  if (aNull && bNull) return 0;
  if (aNull) return 1;
  if (bNull) return -1;

  let result: number;

  if (typeof a === 'number' && typeof b === 'number') {
    result = a - b;
  } else {
    result = String(a).localeCompare(String(b), undefined, {
      sensitivity: 'base',
      numeric: true,
    });
  }

  return direction === 'asc' ? result : -result;
}

export function useTableSort<T>({
  items,
  defaultSortKey,
  defaultDirection = 'asc',
  accessors,
}: UseTableSortOptions<T>): UseTableSortReturn<T> {
  const [sortKey, setSortKey] = useState(defaultSortKey);
  const [sortDirection, setSortDirection] = useState<SortDirection>(defaultDirection);

  const onSort = (key: string) => {
    if (key === sortKey) {
      setSortDirection((prev) => (prev === 'asc' ? 'desc' : 'asc'));
    } else {
      setSortKey(key);
      setSortDirection('asc');
    }
  };

  const sortedItems = useMemo(() => {
    const copy = [...items];
    copy.sort((a, b) =>
      compareValues(
        resolveValue(a, sortKey, accessors),
        resolveValue(b, sortKey, accessors),
        sortDirection,
      ),
    );
    return copy;
  }, [items, sortKey, sortDirection, accessors]);

  return { sortedItems, sortKey, sortDirection, onSort };
}
