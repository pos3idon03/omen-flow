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
      VITE_SIGNUP_ENABLED: 'false',
    };
    expect(getRuntimeConfig('VITE_SIGNUP_ENABLED')).toBe(
      'false',
    );
  });

  it('falls back to Vite env when runtime config is not set', () => {
    import.meta.env.VITE_SIGNUP_ENABLED = 'false';
    expect(getRuntimeConfig('VITE_SIGNUP_ENABLED')).toBe(
      'false',
    );
  });

  it('prefers runtime config over Vite env', () => {
    import.meta.env.VITE_SIGNUP_ENABLED = 'true';
    window.__RUNTIME_CONFIG__ = {
      VITE_SIGNUP_ENABLED: 'false',
    };
    expect(getRuntimeConfig('VITE_SIGNUP_ENABLED')).toBe(
      'false',
    );
  });

  it('returns undefined when neither runtime config nor Vite env is set', () => {
    expect(getRuntimeConfig('VITE_SIGNUP_ENABLED')).toBeUndefined();
  });

  it('skips empty string in runtime config and falls back to Vite env', () => {
    window.__RUNTIME_CONFIG__ = { VITE_SIGNUP_ENABLED: '' };
    import.meta.env.VITE_SIGNUP_ENABLED = 'false';
    expect(getRuntimeConfig('VITE_SIGNUP_ENABLED')).toBe(
      'false',
    );
  });

  it('returns undefined when runtime config is empty and no Vite env', () => {
    window.__RUNTIME_CONFIG__ = { VITE_SIGNUP_ENABLED: '' };
    expect(getRuntimeConfig('VITE_SIGNUP_ENABLED')).toBeUndefined();
  });
});
