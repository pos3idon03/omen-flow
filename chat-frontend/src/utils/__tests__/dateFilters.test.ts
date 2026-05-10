import { filterLast7Days } from '../dateFilters';

function daysAgo(n: number): string {
  const d = new Date();
  d.setDate(d.getDate() - n);
  return d.toISOString();
}

describe('filterLast7Days', () => {
  it('keeps items within the last 7 days', () => {
    const items = [
      { id: '1', created_at: daysAgo(0) },
      { id: '2', created_at: daysAgo(3) },
      { id: '3', created_at: daysAgo(6) },
    ];
    expect(filterLast7Days(items)).toHaveLength(3);
  });

  it('excludes items older than 7 days', () => {
    const items = [
      { id: '1', created_at: daysAgo(1) },
      { id: '2', created_at: daysAgo(8) },
      { id: '3', created_at: daysAgo(30) },
    ];
    const result = filterLast7Days(items);
    expect(result).toHaveLength(1);
    expect(result[0].id).toBe('1');
  });

  it('prefers resolved_at over created_at', () => {
    const items = [
      { id: '1', resolved_at: daysAgo(1), created_at: daysAgo(20) },
      { id: '2', resolved_at: daysAgo(10), created_at: daysAgo(2) },
    ];
    const result = filterLast7Days(items);
    expect(result).toHaveLength(1);
    expect(result[0].id).toBe('1');
  });

  it('falls back to created_at when resolved_at is null', () => {
    const items = [
      { id: '1', resolved_at: null, created_at: daysAgo(2) },
      { id: '2', resolved_at: null, created_at: daysAgo(10) },
    ];
    const result = filterLast7Days(items);
    expect(result).toHaveLength(1);
    expect(result[0].id).toBe('1');
  });

  it('excludes items with no date fields', () => {
    const items = [
      { id: '1', resolved_at: null, created_at: null },
      { id: '2' },
    ];
    expect(filterLast7Days(items)).toHaveLength(0);
  });

  it('returns empty array for empty input', () => {
    expect(filterLast7Days([])).toEqual([]);
  });
});
