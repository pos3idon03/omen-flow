import { describe, it, expect, beforeEach, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import SignInPage from '../pages/SignInPage';
import * as authApi from '../api/auth';
import { useAuthStore } from '../stores/authStore';

vi.mock('../api/auth', () => ({
  login: vi.fn(),
  signup: vi.fn(),
  fetchMe: vi.fn(),
}));

function renderPage() {
  return render(
    <MemoryRouter initialEntries={['/signin']}>
      <SignInPage />
    </MemoryRouter>,
  );
}

describe('SignInPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    useAuthStore.setState({ accessToken: null, user: null, hydrated: true });
  });

  it('renders form fields and submit button', () => {
    renderPage();
    expect(screen.getByLabelText('Email')).toBeInTheDocument();
    expect(screen.getByLabelText('Password')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /sign in/i })).toBeInTheDocument();
  });

  it('calls login API on submit', async () => {
    const user = userEvent.setup();
    const mockResponse = {
      access_token: 'tok',
      token_type: 'bearer',
      user: {
        id: '00000000-0000-0000-0000-000000000001',
        username: 'admin',
        email: 'a@x.com',
        platform_role: 'Admin',
        workflow_access: [],
      },
    };
    vi.mocked(authApi.login).mockResolvedValue(mockResponse);

    renderPage();
    await user.type(screen.getByLabelText('Email'), 'a@x.com');
    await user.type(screen.getByLabelText('Password'), 'secret');
    await user.click(screen.getByRole('button', { name: /sign in/i }));

    await waitFor(() => {
      expect(authApi.login).toHaveBeenCalledWith('a@x.com', 'secret');
    });
  });

  it('shows error on login failure', async () => {
    const user = userEvent.setup();
    vi.mocked(authApi.login).mockRejectedValue(new Error('Invalid credentials'));

    renderPage();
    await user.type(screen.getByLabelText('Email'), 'bad@x.com');
    await user.type(screen.getByLabelText('Password'), 'wrong');
    await user.click(screen.getByRole('button', { name: /sign in/i }));

    expect(await screen.findByText('Invalid credentials')).toBeInTheDocument();
  });
});
