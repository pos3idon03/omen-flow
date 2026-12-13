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

/** The first moment of a day as a date field gives it (`2026-04-25`), where this person is. Alone, that text is midnight in UTC. */
export function startOfDay(day: string): Date {
  return new Date(`${day}T00:00:00`);
}

export function endOfDay(day: string): Date {
  return new Date(`${day}T23:59:59.999`);
}
