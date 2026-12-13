interface RuntimeConfig {
  VITE_SIGNUP_ENABLED?: string;
}

declare global {
  interface Window {
    __RUNTIME_CONFIG__?: RuntimeConfig;
  }
}

/**
 * Runtime config values injected by docker-entrypoint.sh take precedence
 * over Vite build-time env vars, so one image can serve differently
 * configured servers.
 */
export function getRuntimeConfig<K extends keyof RuntimeConfig>(
  key: K,
): string | undefined {
  return window.__RUNTIME_CONFIG__?.[key] || import.meta.env[key] || undefined;
}

// The words that the gateway reads as "false" in SIGNUP_ENABLED.
const OFF = new Set(['false', 'f', '0', 'no', 'n', 'off']);

/** Whether people may create their own account. The gateway enforces it. */
export function isSignupOpen(): boolean {
  return !OFF.has((getRuntimeConfig('VITE_SIGNUP_ENABLED') ?? '').trim().toLowerCase());
}
