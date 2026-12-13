/** A day of a chart, for example "Mar 22". The server counts by day and names it `2026-03-22`, so it is the same day everywhere. */
export function chartDay(day: string): string {
  return new Date(day).toLocaleDateString('en-US', { month: 'short', day: 'numeric', timeZone: 'UTC' });
}
