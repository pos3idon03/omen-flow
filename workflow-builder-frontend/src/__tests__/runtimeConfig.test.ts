import { getRuntimeConfig } from '../utils/runtimeConfig';

describe('getRuntimeConfig', () => {
  const originalEnv = { ...import.meta.env };

  afterEach(() => {
    delete window.__RUNTIME_CONFIG__;
    Object.keys(import.meta.env).forEach((key) => {
      if (!(key in originalEnv)) delete import.meta.env[key];
    });
    Object.assign(import.meta.env, originalEnv);
  });

  it('returns runtime config value when set', () => {
    window.__RUNTIME_CONFIG__ = {
      VITE_NANGO_PUBLIC_URL: 'https://nango.example.com',
    };
    expect(getRuntimeConfig('VITE_NANGO_PUBLIC_URL')).toBe(
      'https://nango.example.com',
    );
  });

  it('falls back to Vite env when runtime config is not set', () => {
    import.meta.env.VITE_NANGO_CONNECT_URL = 'https://connect.example.com';
    expect(getRuntimeConfig('VITE_NANGO_CONNECT_URL')).toBe(
      'https://connect.example.com',
    );
  });

  it('prefers runtime config over Vite env', () => {
    import.meta.env.VITE_NANGO_PUBLIC_URL = 'https://vite-value.example.com';
    window.__RUNTIME_CONFIG__ = {
      VITE_NANGO_PUBLIC_URL: 'https://runtime-value.example.com',
    };
    expect(getRuntimeConfig('VITE_NANGO_PUBLIC_URL')).toBe(
      'https://runtime-value.example.com',
    );
  });

  it('returns undefined when neither runtime config nor Vite env is set', () => {
    expect(getRuntimeConfig('VITE_NANGO_PUBLIC_URL')).toBeUndefined();
  });

  it('skips empty string in runtime config and falls back to Vite env', () => {
    window.__RUNTIME_CONFIG__ = { VITE_NANGO_PUBLIC_URL: '' };
    import.meta.env.VITE_NANGO_PUBLIC_URL = 'https://fallback.example.com';
    expect(getRuntimeConfig('VITE_NANGO_PUBLIC_URL')).toBe(
      'https://fallback.example.com',
    );
  });

  it('returns undefined when runtime config is empty and no Vite env', () => {
    window.__RUNTIME_CONFIG__ = { VITE_NANGO_PUBLIC_URL: '' };
    expect(getRuntimeConfig('VITE_NANGO_PUBLIC_URL')).toBeUndefined();
  });
});
