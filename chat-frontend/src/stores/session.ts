/** Counts the sign-outs on this page. */
let session = 0;

const forgets: (() => void)[] = [];

/** Each store says here what it does at a sign-out. The store of the sign-in must not import them: they import it. */
export function onSignOut(forget: () => void): void {
  forgets.push(forget);
}

export function endSession(): void {
  session += 1;
  forgets.forEach((forget) => forget());
}

/**
 * Returns a question to ask after each `await`: is the same person still signed in? A request gets the token
 * of whoever is signed in when it is sent, so what began before must neither show nor save anything after.
 */
export function sameSession(): () => boolean {
  const mine = session;
  return () => mine === session;
}
