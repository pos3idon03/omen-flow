import { describe, it, expect, beforeEach, vi } from 'vitest';
import { AUTH_TOKEN_KEY } from '../constants/auth';
import { useAuthStore } from '../stores/authStore';
import * as authApi from '../api/auth';

vi.mock('../api/auth', () => ({
  fetchMe: vi.fn(),
  login: vi.fn(),
  signup: vi.fn(),
}));

const mockUser = {
  id: '1',
  username: 'u',
  email: 'a@b.com',
  platform_role: 'Viewer' as const,
  workflow_access: [],
};

describe('AuthStore', () => {
  beforeEach(() => {
    localStorage.clear();
    vi.resetAllMocks();
    useAuthStore.setState({
      accessToken: null,
      user: null,
      hydrated: false,
    });
  });

  it('session writes token on setSession', () => {
    useAuthStore.getState().setSession('tok', mockUser);
    expect(localStorage.getItem(AUTH_TOKEN_KEY)).toBe('tok');
    expect(useAuthStore.getState().accessToken).toBe('tok');
  });

  it('clearSession removes token', () => {
    localStorage.setItem(AUTH_TOKEN_KEY, 'x');
    useAuthStore.setState({ accessToken: 'x', user: null });
    useAuthStore.getState().clearSession();
    expect(localStorage.getItem(AUTH_TOKEN_KEY)).toBeNull();
    expect(useAuthStore.getState().accessToken).toBeNull();
  });

  it('hydrateFromStorage replaces token when /me returns a fresh one', async () => {
    localStorage.setItem(AUTH_TOKEN_KEY, 'old-token');
    vi.mocked(authApi.fetchMe).mockResolvedValue({
      user: mockUser,
      access_token: 'fresh-token',
    });

    await useAuthStore.getState().hydrateFromStorage();

    expect(localStorage.getItem(AUTH_TOKEN_KEY)).toBe('fresh-token');
    expect(useAuthStore.getState().accessToken).toBe('fresh-token');
    expect(useAuthStore.getState().user).toEqual(mockUser);
    expect(useAuthStore.getState().hydrated).toBe(true);
  });

  it('hydrateFromStorage keeps old token when /me returns no fresh token', async () => {
    localStorage.setItem(AUTH_TOKEN_KEY, 'old-token');
    vi.mocked(authApi.fetchMe).mockResolvedValue({
      user: mockUser,
    });

    await useAuthStore.getState().hydrateFromStorage();

    expect(localStorage.getItem(AUTH_TOKEN_KEY)).toBe('old-token');
    expect(useAuthStore.getState().accessToken).toBe('old-token');
    expect(useAuthStore.getState().user).toEqual(mockUser);
  });

  it('refreshMe replaces token when /me returns a fresh one', async () => {
    localStorage.setItem(AUTH_TOKEN_KEY, 'old-token');
    useAuthStore.setState({ accessToken: 'old-token' });
    vi.mocked(authApi.fetchMe).mockResolvedValue({
      user: mockUser,
      access_token: 'refreshed-token',
    });

    await useAuthStore.getState().refreshMe();

    expect(localStorage.getItem(AUTH_TOKEN_KEY)).toBe('refreshed-token');
    expect(useAuthStore.getState().accessToken).toBe('refreshed-token');
    expect(useAuthStore.getState().user).toEqual(mockUser);
  });

  it('refreshMe keeps old token when /me returns no fresh token', async () => {
    localStorage.setItem(AUTH_TOKEN_KEY, 'old-token');
    useAuthStore.setState({ accessToken: 'old-token' });
    vi.mocked(authApi.fetchMe).mockResolvedValue({
      user: mockUser,
    });

    await useAuthStore.getState().refreshMe();

    expect(localStorage.getItem(AUTH_TOKEN_KEY)).toBe('old-token');
    expect(useAuthStore.getState().accessToken).toBe('old-token');
  });
});
