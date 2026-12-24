/** Small things that this tab of the browser remembers over a reload, by a key. Not what the server has to know. */
export function recall<T extends object>(key: string): Partial<T> {
  try {
    return JSON.parse(sessionStorage.getItem(key) ?? '{}');
  } catch {
    return {};
  }
}

export function remember<T extends object>(key: string, change: Partial<T>): void {
  try {
    sessionStorage.setItem(key, JSON.stringify({ ...recall<T>(key), ...change }));
  } catch {
    // No storage: then it is there until the page is left.
  }
}
