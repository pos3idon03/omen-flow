/** In minutes, the largest first. */
const UNITS = { days: 1440, hours: 60, minutes: 1 };
export type ExpiryUnit = keyof typeof UNITS;

const MOST_MINUTES = 365 * UNITS.days;

const isEmpty = (value: unknown) => value === undefined || value === null || value === '';

/** The minutes for what was typed, or none when it is empty. Text that is no number stays, so that it can be refused. */
export function toMinutes(text: string, unit: ExpiryUnit): number | string | undefined {
  if (!text.trim()) return undefined;
  const amount = Number(text);
  // 1.1 hours are 66 minutes, and not 66.00000000000001.
  return Number.isFinite(amount) ? Number((amount * UNITS[unit]).toFixed(6)) : text;
}

/** Stored minutes in the largest unit that divides them exactly. */
export function fromMinutes(value: unknown): { text: string; unit: ExpiryUnit } {
  if (isEmpty(value)) return { text: '', unit: 'hours' };
  if (!Number.isInteger(value)) return { text: String(value), unit: 'minutes' };
  const minutes = value as number;
  const unit = (Object.keys(UNITS) as ExpiryUnit[]).find((u) => minutes % UNITS[u] === 0)!;
  return { text: String(minutes / UNITS[unit]), unit };
}

/** Why a request cannot expire after this, or an empty text. */
export function expiryProblem(value: unknown): string {
  if (isEmpty(value)) return '';
  if (typeof value !== 'number') return 'Write a number, for example 2.';
  if (value <= 0) return 'Write a number above 0, or leave it empty.';
  if (value > MOST_MINUTES) return 'Choose 365 days or less.';
  return Number.isInteger(value) ? '' : 'Choose a whole number of minutes.';
}
