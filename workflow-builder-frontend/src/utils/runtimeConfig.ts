interface RuntimeConfig {
  VITE_NANGO_PUBLIC_URL?: string;
  VITE_NANGO_CONNECT_URL?: string;
}

declare global {
  interface Window {
    __RUNTIME_CONFIG__?: RuntimeConfig;
  }
}

/**
 * Runtime config values injected by docker-entrypoint.sh take precedence
 * over Vite build-time env vars.  This lets Koyeb (or any non-compose
 * deployment) set Nango URLs at container start instead of image build.
 */
export function getRuntimeConfig<K extends keyof RuntimeConfig>(
  key: K,
): string | undefined {
  return window.__RUNTIME_CONFIG__?.[key] || import.meta.env[key] || undefined;
}
