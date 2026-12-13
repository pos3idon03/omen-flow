import { expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import AuthGuard from '../components/auth/AuthGuard';
import { fetchMe } from '../api/auth';
import gatewayClient from '../api/gatewayClient';
import { AUTH_TOKEN_KEY } from '../constants/auth';
import { useAuthStore } from '../stores/authStore';

vi.mock('../api/auth', () => ({ fetchMe: vi.fn() }));

it('does not ask for a sign-in when the server cannot be reached, but tries again', async () => {
  localStorage.setItem(AUTH_TOKEN_KEY, 'tok');
  useAuthStore.setState({ accessToken: null, user: null, hydrated: false });
  vi.mocked(fetchMe).mockRejectedValueOnce(new Error('Network Error'));
  render(
    <MemoryRouter>
      <Routes>
        <Route path="/signin" element={<p>Sign in</p>} />
        <Route element={<AuthGuard />}><Route path="/" element={<p>The app</p>} /></Route>
      </Routes>
    </MemoryRouter>,
  );
  expect(await screen.findByRole('alert')).toHaveTextContent('You are still signed in');
  expect(screen.queryByText('Sign in')).not.toBeInTheDocument();

  vi.mocked(fetchMe).mockResolvedValueOnce({ user: { id: 'u', username: 'ana' } as never });
  await userEvent.click(screen.getByRole('button', { name: 'Try again' }));
  expect(await screen.findByText('The app')).toBeInTheDocument();
});

it('a refusal of the gateway has its status', async () => {
  const refused = gatewayClient.get('/auth/me', {
    adapter: (config) => Promise.reject(Object.assign(new Error('x'), { config, response: { status: 403, data: { detail: 'No.' } } })),
  });
  await expect(refused).rejects.toMatchObject({ message: 'No.', status: 403 });
});
