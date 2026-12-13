import { describe, it, expect, beforeEach, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import AuthGuard from '../components/auth/AuthGuard';
import { fetchMe } from '../api/auth';
import gatewayClient from '../api/gatewayClient';
import { AUTH_TOKEN_KEY } from '../constants/auth';
import { useAuthStore } from '../stores/authStore';

vi.mock('../api/auth', () => ({
  fetchMe: vi.fn(),
}));

function renderWithRouter(initialEntry = '/') {
  return render(
    <MemoryRouter initialEntries={[initialEntry]}>
      <Routes>
        <Route path="/signin" element={<div>SignIn Page</div>} />
        <Route element={<AuthGuard />}>
          <Route path="/" element={<div>Protected Content</div>} />
        </Route>
      </Routes>
    </MemoryRouter>,
  );
}

const { hydrateFromStorage } = useAuthStore.getState();
const noopHydrate = async () => {};

describe('AuthGuard', () => {
  beforeEach(() => {
    useAuthStore.setState({
      accessToken: null,
      user: null,
      hydrated: false,
      hydrateFromStorage: noopHydrate,
    });
  });

  it('shows loading state when not hydrated', () => {
    renderWithRouter();
    expect(screen.getByText(/loading/i)).toBeInTheDocument();
  });

  it('redirects to /signin when hydrated without a token', () => {
    useAuthStore.setState({ hydrated: true, accessToken: null });
    renderWithRouter();
    expect(screen.getByText('SignIn Page')).toBeInTheDocument();
  });

  it('renders child route when authenticated', () => {
    useAuthStore.setState({
      hydrated: true,
      accessToken: 'test-token',
      user: {
        id: '00000000-0000-0000-0000-000000000001',
        username: 'dev',
        email: 'dev@test.com',
        platform_role: 'Admin',
        workflow_access: [],
      },
    });
    renderWithRouter();
    expect(screen.getByText('Protected Content')).toBeInTheDocument();
  });

  it('does not ask for a sign-in when the server cannot be reached, but tries again', async () => {
    localStorage.setItem(AUTH_TOKEN_KEY, 'tok');
    useAuthStore.setState({ hydrateFromStorage });
    vi.mocked(fetchMe).mockRejectedValueOnce(new Error('Network Error'));
    renderWithRouter();
    expect(await screen.findByRole('alert')).toHaveTextContent('You are still signed in');
    expect(localStorage.getItem(AUTH_TOKEN_KEY)).toBe('tok');

    vi.mocked(fetchMe).mockResolvedValueOnce({ user: { id: 'u', username: 'ana' } as never });
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }));
    expect(await screen.findByText('Protected Content')).toBeInTheDocument();
  });

  it('asks for a sign-in when the server refuses', async () => {
    localStorage.setItem(AUTH_TOKEN_KEY, 'tok');
    useAuthStore.setState({ hydrateFromStorage });
    vi.mocked(fetchMe).mockRejectedValueOnce(Object.assign(new Error('No.'), { status: 401 }));
    renderWithRouter();
    expect(await screen.findByText('SignIn Page')).toBeInTheDocument();
    expect(localStorage.getItem(AUTH_TOKEN_KEY)).toBeNull();
  });

  it('a refusal of the gateway has its status', async () => {
    const refused = gatewayClient.get('/auth/me', {
      adapter: (config) => Promise.reject(Object.assign(new Error('x'), { config, response: { status: 403, data: { detail: 'No.' } } })),
    });
    await expect(refused).rejects.toMatchObject({ message: 'No.', status: 403 });
  });
});
