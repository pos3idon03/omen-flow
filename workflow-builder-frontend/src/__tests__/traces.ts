import { vi } from 'vitest';

const LOGS = ['log', 'info', 'warn', 'error', 'debug'] as const;

/** Where a secret can stay although no page shows it. Ask the result at the end of the test. */
export function traces(): () => string {
  const logs = LOGS.map((level) => vi.spyOn(console, level));
  return () => JSON.stringify([
    window.location.href, window.history.state, { ...localStorage }, { ...sessionStorage },
    logs.map((log) => log.mock.calls.map((call) => call.map(String))),
  ]);
}
