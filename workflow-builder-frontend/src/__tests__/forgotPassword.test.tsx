import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import ForgotPasswordPage from '../pages/ForgotPasswordPage';

vi.mock('../api/auth', () => ({
  forgotPassword: vi.fn(),
  login: vi.fn(),
  signup: vi.fn(),
  fetchMe: vi.fn(),
}));

import * as authApi from '../api/auth';

describe('ForgotPasswordPage', () => {
  beforeEach(() => {
    vi.resetAllMocks();
  });

  it('renders the form', () => {
    render(
      <MemoryRouter>
        <ForgotPasswordPage />
      </MemoryRouter>,
    );
    expect(screen.getByText('Forgot Password')).toBeTruthy();
    expect(screen.getByLabelText('Email')).toBeTruthy();
  });

  it('submits and shows success message', async () => {
    vi.mocked(authApi.forgotPassword).mockResolvedValue({
      detail: 'If the email exists, a reset link has been sent',
    });

    render(
      <MemoryRouter>
        <ForgotPasswordPage />
      </MemoryRouter>,
    );

    fireEvent.change(screen.getByLabelText('Email'), {
      target: { value: 'user@test.com' },
    });
    fireEvent.click(screen.getByText('Send Reset Link'));

    await waitFor(() => {
      expect(screen.getByText(/reset link has been sent/i)).toBeTruthy();
    });

    expect(authApi.forgotPassword).toHaveBeenCalledWith('user@test.com');
  });

  it('shows error on failure', async () => {
    vi.mocked(authApi.forgotPassword).mockRejectedValue(
      new Error('Network error'),
    );

    render(
      <MemoryRouter>
        <ForgotPasswordPage />
      </MemoryRouter>,
    );

    fireEvent.change(screen.getByLabelText('Email'), {
      target: { value: 'user@test.com' },
    });
    fireEvent.click(screen.getByText('Send Reset Link'));

    await waitFor(() => {
      expect(screen.getByText('Network error')).toBeTruthy();
    });
  });
});
