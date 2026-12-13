import gatewayClient from './gatewayClient';
import { takeNewToken } from '../stores/signIn';

export interface TokenUser {
  id: string;
  username: string;
  email: string;
  platform_role: string | null;
  workflow_access: { workflow_id: string; workflow_name: string; access_level: string }[];
  display_name: string;
  avatar_url: string;
}

export interface LoginResponse {
  access_token: string;
  token_type: string;
  user: TokenUser;
}

export interface TwoFactorChallengeResponse {
  requires_2fa: true;
  challenge_token: string;
}

export type LoginResult = LoginResponse | TwoFactorChallengeResponse;

export function isTwoFactorChallenge(r: LoginResult): r is TwoFactorChallengeResponse {
  return 'requires_2fa' in r && r.requires_2fa === true;
}

export async function login(email: string, password: string): Promise<LoginResult> {
  const { data } = await gatewayClient.post<LoginResult>('/auth/login', {
    email,
    password,
  });
  return data;
}

export async function verify2FALogin(
  challengeToken: string,
  code: string,
): Promise<LoginResponse> {
  const { data } = await gatewayClient.post<LoginResponse>('/auth/2fa/verify', {
    challenge_token: challengeToken,
    code,
  });
  return data;
}

export async function signup(
  username: string,
  email: string,
  password: string,
): Promise<LoginResponse> {
  const { data } = await gatewayClient.post<LoginResponse>('/auth/signup', {
    username,
    email,
    password,
  });
  return data;
}

export interface MeResponse {
  user: TokenUser;
  access_token?: string;
}

export async function fetchMe(): Promise<MeResponse> {
  const { data } = await gatewayClient.get<MeResponse>('/auth/me');
  return data;
}

/** After a change that ends each sign-in of the person. This device goes on with the new token. */
interface NewSignIn {
  detail: string;
  access_token?: string;
}

// --- Password management ---

export async function changePassword(
  oldPassword: string,
  newPassword: string,
): Promise<{ detail: string }> {
  const { data } = await gatewayClient.post<NewSignIn>('/auth/change-password', {
    old_password: oldPassword,
    new_password: newPassword,
  });
  takeNewToken(data.access_token);
  return data;
}

export async function forgotPassword(email: string): Promise<{ detail: string }> {
  const { data } = await gatewayClient.post<{ detail: string }>('/auth/forgot-password', {
    email,
  });
  return data;
}

export async function resetPassword(
  token: string,
  newPassword: string,
): Promise<{ detail: string }> {
  const { data } = await gatewayClient.post<{ detail: string }>('/auth/reset-password', {
    token,
    new_password: newPassword,
  });
  return data;
}

// --- Two-factor authentication (TOTP) ---

export interface TwoFactorStatusResponse {
  enabled: boolean;
  recovery_codes_remaining: number;
}

export interface TwoFactorSetupResponse {
  qr_code_uri: string;
  secret: string;
  recovery_codes: string[];
}

export async function get2FAStatus(): Promise<TwoFactorStatusResponse> {
  const { data } = await gatewayClient.get<TwoFactorStatusResponse>('/auth/2fa/status');
  return data;
}

export async function setup2FA(password: string): Promise<TwoFactorSetupResponse> {
  const { data } = await gatewayClient.post<TwoFactorSetupResponse>('/auth/2fa/setup', { password });
  return data;
}

export async function verifySetup2FA(code: string): Promise<{ detail: string }> {
  const { data } = await gatewayClient.post<NewSignIn>('/auth/2fa/verify-setup', {
    code,
  });
  takeNewToken(data.access_token);
  return data;
}

export async function disable2FA(password: string): Promise<{ detail: string }> {
  const { data } = await gatewayClient.request<NewSignIn>({
    method: 'DELETE',
    url: '/auth/2fa',
    data: { password },
  });
  takeNewToken(data.access_token);
  return data;
}

export async function regenerateRecoveryCodes(password: string): Promise<{ recovery_codes: string[] }> {
  const { data } = await gatewayClient.post<{ recovery_codes: string[] }>(
    '/auth/2fa/regenerate-recovery-codes',
    { password },
  );
  return data;
}

// --- Profile management ---

export interface UpdateProfileRequest {
  display_name?: string;
  avatar_url?: string;
}

export interface UpdateProfileResponse {
  detail: string;
  display_name: string;
  avatar_url: string;
}

export async function updateProfile(body: UpdateProfileRequest): Promise<UpdateProfileResponse> {
  const { data } = await gatewayClient.patch<UpdateProfileResponse>('/auth/profile', body);
  return data;
}

export async function uploadAvatar(file: File): Promise<{ avatar_url: string }> {
  const formData = new FormData();
  formData.append('file', file);
  const { data } = await gatewayClient.post<{ avatar_url: string }>(
    '/auth/profile/avatar',
    formData,
    { headers: { 'Content-Type': 'multipart/form-data' } },
  );
  return data;
}
