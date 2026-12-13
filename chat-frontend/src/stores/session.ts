/** Counts the sign-outs on this page. */
let session = 0;

export function endSession(): void {
  session += 1;
}

/**
 * Returns a question to ask after each `await`: is the same person still signed in? A request gets the token
 * of whoever is signed in when it is sent, so what began before must neither show nor save anything after.
 */
export function sameSession(): () => boolean {
  const mine = session;
  return () => mine === session;
}
