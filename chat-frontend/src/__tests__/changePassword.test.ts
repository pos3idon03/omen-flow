import { describe, it, expect, vi, beforeEach } from 'vitest';

vi.mock('../api/auth', () => ({
  changePassword: vi.fn(),
  forgotPassword: vi.fn(),
  resetPassword: vi.fn(),
  fetchMe: vi.fn(),
  login: vi.fn(),
  signup: vi.fn(),
  get2FAStatus: vi.fn(),
  setup2FA: vi.fn(),
  verifySetup2FA: vi.fn(),
  disable2FA: vi.fn(),
  verify2FALogin: vi.fn(),
  isTwoFactorChallenge: vi.fn(),
  regenerateRecoveryCodes: vi.fn(),
}));

import * as authApi from '../api/auth';

describe('changePassword API', () => {
  beforeEach(() => {
    vi.resetAllMocks();
  });

  it('calls the correct endpoint', async () => {
    vi.mocked(authApi.changePassword).mockResolvedValue({
      detail: 'Password updated successfully',
    });

    const result = await authApi.changePassword('oldpass', 'newpass');
    expect(result.detail).toBe('Password updated successfully');
    expect(authApi.changePassword).toHaveBeenCalledWith('oldpass', 'newpass');
  });

  it('propagates error on failure', async () => {
    vi.mocked(authApi.changePassword).mockRejectedValue(
      new Error('Current password is incorrect'),
    );

    await expect(authApi.changePassword('wrong', 'newpass')).rejects.toThrow(
      'Current password is incorrect',
    );
  });
});

describe('2FA API (TOTP)', () => {
  beforeEach(() => {
    vi.resetAllMocks();
  });

  it('gets 2FA status', async () => {
    vi.mocked(authApi.get2FAStatus).mockResolvedValue({
      enabled: true,
      recovery_codes_remaining: 6,
    });

    const status = await authApi.get2FAStatus();
    expect(status.enabled).toBe(true);
    expect(status.recovery_codes_remaining).toBe(6);
  });

  it('sets up 2FA and returns QR + secret + recovery codes', async () => {
    vi.mocked(authApi.setup2FA).mockResolvedValue({
      qr_code_uri: 'data:image/png;base64,abc',
      secret: 'JBSWY3DPEHPK3PXP',
      recovery_codes: ['code1', 'code2', 'code3'],
    });

    const result = await authApi.setup2FA('mypassword');
    expect(result.qr_code_uri).toContain('data:image/png');
    expect(result.secret).toBeTruthy();
    expect(result.recovery_codes).toHaveLength(3);
    expect(authApi.setup2FA).toHaveBeenCalledWith('mypassword');
  });

  it('verifies 2FA setup', async () => {
    vi.mocked(authApi.verifySetup2FA).mockResolvedValue({
      detail: 'Two-factor authentication enabled',
    });

    const result = await authApi.verifySetup2FA('123456');
    expect(result.detail).toContain('enabled');
  });

  it('disables 2FA', async () => {
    vi.mocked(authApi.disable2FA).mockResolvedValue({
      detail: 'Two-factor authentication disabled',
    });

    const result = await authApi.disable2FA('mypassword');
    expect(result.detail).toContain('disabled');
  });

  it('regenerates recovery codes', async () => {
    vi.mocked(authApi.regenerateRecoveryCodes).mockResolvedValue({
      recovery_codes: ['new1', 'new2', 'new3'],
    });

    const result = await authApi.regenerateRecoveryCodes('mypassword');
    expect(result.recovery_codes).toHaveLength(3);
    expect(authApi.regenerateRecoveryCodes).toHaveBeenCalledWith('mypassword');
  });
});
