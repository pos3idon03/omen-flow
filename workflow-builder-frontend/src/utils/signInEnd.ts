/**
 * What a sign-in that has ended leaves for the next one, in this tab only: where the person was, and what stood
 * in the message box there. Another person never gets the text.
 */
const ENDED_AT = 'sign-in-ended-at';
const KEPT = 'kept-text';
const MAX_LENGTH = 20_000;

interface Kept {
  userId: string;
  path: string;
  text: string;
}

let typed = '';
let refused = '';

const here = () => window.location.pathname;

/** What stands in the message box now. */
export function setTyped(text: string): void {
  typed = text;
}

/** What was sent and not taken because the sign-in has ended, when it does not go back into the box. */
export function keepRefused(text: string): void {
  refused = text;
}

export function noteEnd(userId?: string, path = here()): void {
  sessionStorage.setItem(ENDED_AT, path);
  const text = typed.trim() ? typed : refused;
  if (userId && text.trim() && text.length <= MAX_LENGTH) {
    sessionStorage.setItem(KEPT, JSON.stringify({ userId, path, text } satisfies Kept));
  }
  refused = '';
}

/** Where the person was when the sign-in ended. Null when they left themselves. */
export function endedAt(): string | null {
  return sessionStorage.getItem(ENDED_AT);
}

function kept(): Kept | null {
  return JSON.parse(sessionStorage.getItem(KEPT) ?? 'null');
}

/** The text that was kept for this page, once. */
export function takeKept(): string {
  const found = kept();
  if (found?.path !== here()) return '';
  sessionStorage.removeItem(KEPT);
  return found.text;
}

/** Somebody has signed in. */
export function forgetEnd(userId: string): void {
  refused = '';
  sessionStorage.removeItem(ENDED_AT);
  if (kept()?.userId !== userId) sessionStorage.removeItem(KEPT);
}

/** Somebody has signed out. */
export function forgetKept(): void {
  sessionStorage.removeItem(ENDED_AT);
  sessionStorage.removeItem(KEPT);
}
