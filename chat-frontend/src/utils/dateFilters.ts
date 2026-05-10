export function filterLast7Days<
  T extends { resolved_at?: string | null; created_at?: string | null },
>(items: T[]): T[] {
  const cutoff = new Date();
  cutoff.setDate(cutoff.getDate() - 7);
  return items.filter((item) => {
    const dateStr = item.resolved_at ?? item.created_at;
    if (!dateStr) return false;
    return new Date(dateStr) >= cutoff;
  });
}
