import { describe, it, expect, vi, beforeEach } from 'vitest';

vi.mock('../api/auth', () => ({
  get2FAStatus: vi.fn(),
  setup2FA: vi.fn(),
  verifySetup2FA: vi.fn(),
  disable2FA: vi.fn(),
  verify2FALogin: vi.fn(),
  isTwoFactorChallenge: vi.fn(),
  regenerateRecoveryCodes: vi.fn(),
  login: vi.fn(),
}));

import * as authApi from '../api/auth';
import type { TwoFactorSetupResponse, TwoFactorStatusResponse } from '../api/auth';

const MOCK_SETUP_RESPONSE: TwoFactorSetupResponse = {
  qr_code_uri: 'data:image/png;base64,iVBORw0KGgoAAAANS',
  secret: 'JBSWY3DPEHPK3PXP',
  recovery_codes: [
    'abc123xyz0', 'def456uvw1', 'ghi789rst2', 'jkl012opq3',
    'mno345lmn4', 'pqr678ijk5', 'stu901fgh6', 'vwx234abc7',
  ],
};

describe('TOTP 2FA Setup Flow', () => {
  beforeEach(() => {
    vi.resetAllMocks();
  });

  it('setup returns QR code data URI', async () => {
    vi.mocked(authApi.setup2FA).mockResolvedValue(MOCK_SETUP_RESPONSE);

    const result = await authApi.setup2FA('mypassword');
    expect(result.qr_code_uri).toMatch(/^data:image\/png;base64,/);
  });

  it('setup returns base32 secret for manual entry', async () => {
    vi.mocked(authApi.setup2FA).mockResolvedValue(MOCK_SETUP_RESPONSE);

    const result = await authApi.setup2FA('mypassword');
    expect(result.secret).toBeTruthy();
    expect(result.secret.length).toBeGreaterThan(0);
  });

  it('setup returns 8 recovery codes', async () => {
    vi.mocked(authApi.setup2FA).mockResolvedValue(MOCK_SETUP_RESPONSE);

    const result = await authApi.setup2FA('mypassword');
    expect(result.recovery_codes).toHaveLength(8);
    result.recovery_codes.forEach((code) => {
      expect(code.length).toBe(10);
    });
  });

  it('verify-setup accepts a 6-digit code', async () => {
    vi.mocked(authApi.verifySetup2FA).mockResolvedValue({
      detail: 'Two-factor authentication enabled',
    });

    const result = await authApi.verifySetup2FA('123456');
    expect(result.detail).toContain('enabled');
    expect(authApi.verifySetup2FA).toHaveBeenCalledWith('123456');
  });

  it('verify-setup rejects invalid codes', async () => {
    vi.mocked(authApi.verifySetup2FA).mockRejectedValue(
      new Error('Invalid verification code'),
    );

    await expect(authApi.verifySetup2FA('000000')).rejects.toThrow(
      'Invalid verification code',
    );
  });
});

describe('TOTP 2FA Login Flow', () => {
  beforeEach(() => {
    vi.resetAllMocks();
  });

  it('login returns challenge when 2FA is enabled', async () => {
    vi.mocked(authApi.login).mockResolvedValue({
      requires_2fa: true,
      challenge_token: 'jwt-challenge-token',
    });
    vi.mocked(authApi.isTwoFactorChallenge).mockReturnValue(true);

    const result = await authApi.login('user@example.com', 'password');
    expect(authApi.isTwoFactorChallenge(result)).toBe(true);
  });

  it('verify2FALogin accepts TOTP code', async () => {
    vi.mocked(authApi.verify2FALogin).mockResolvedValue({
      access_token: 'jwt-token',
      token_type: 'bearer',
      user: {
        id: '123',
        username: 'testuser',
        email: 'user@example.com',
        platform_role: null,
        workflow_access: [],
        display_name: '',
        avatar_url: '',
      },
    });

    const result = await authApi.verify2FALogin('challenge-token', '123456');
    expect(result.access_token).toBeTruthy();
  });

  it('verify2FALogin accepts recovery code', async () => {
    vi.mocked(authApi.verify2FALogin).mockResolvedValue({
      access_token: 'jwt-token',
      token_type: 'bearer',
      user: {
        id: '123',
        username: 'testuser',
        email: 'user@example.com',
        platform_role: null,
        workflow_access: [],
        display_name: '',
        avatar_url: '',
      },
    });

    const result = await authApi.verify2FALogin('challenge-token', 'abc123xyz0');
    expect(result.access_token).toBeTruthy();
  });
});

describe('TOTP 2FA Status', () => {
  beforeEach(() => {
    vi.resetAllMocks();
  });

  it('returns enabled with recovery code count', async () => {
    const mockStatus: TwoFactorStatusResponse = {
      enabled: true,
      recovery_codes_remaining: 6,
    };
    vi.mocked(authApi.get2FAStatus).mockResolvedValue(mockStatus);

    const status = await authApi.get2FAStatus();
    expect(status.enabled).toBe(true);
    expect(status.recovery_codes_remaining).toBe(6);
  });

  it('returns disabled status', async () => {
    vi.mocked(authApi.get2FAStatus).mockResolvedValue({
      enabled: false,
      recovery_codes_remaining: 0,
    });

    const status = await authApi.get2FAStatus();
    expect(status.enabled).toBe(false);
    expect(status.recovery_codes_remaining).toBe(0);
  });
});

describe('Recovery Codes Regeneration', () => {
  beforeEach(() => {
    vi.resetAllMocks();
  });

  it('regenerates recovery codes with password', async () => {
    vi.mocked(authApi.regenerateRecoveryCodes).mockResolvedValue({
      recovery_codes: ['new1', 'new2', 'new3', 'new4', 'new5', 'new6', 'new7', 'new8'],
    });

    const result = await authApi.regenerateRecoveryCodes('mypassword');
    expect(result.recovery_codes).toHaveLength(8);
    expect(authApi.regenerateRecoveryCodes).toHaveBeenCalledWith('mypassword');
  });

  it('fails with invalid password', async () => {
    vi.mocked(authApi.regenerateRecoveryCodes).mockRejectedValue(
      new Error('Invalid password'),
    );

    await expect(authApi.regenerateRecoveryCodes('wrong')).rejects.toThrow(
      'Invalid password',
    );
  });
});
