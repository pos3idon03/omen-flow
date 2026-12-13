import { describe, it, expect, vi, afterEach } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import SignInPage from '../pages/SignInPage';
import SignUpPage from '../pages/SignUpPage';
import { signup } from '../api/auth';
import { isSignupOpen } from '../utils/runtimeConfig';

vi.mock('../api/auth', () => ({ login: vi.fn(), signup: vi.fn(), fetchMe: vi.fn() }));

function show(page: React.ReactElement, signup?: string) {
  if (signup !== undefined) window.__RUNTIME_CONFIG__ = { VITE_SIGNUP_ENABLED: signup };
  return render(<MemoryRouter>{page}</MemoryRouter>);
}

afterEach(() => {
  delete window.__RUNTIME_CONFIG__;
});

describe('sign-up', () => {
  it('is open when the server says nothing', () => {
    show(<SignInPage />);
    expect(screen.getByRole('link', { name: 'Sign up' })).toBeInTheDocument();
  });

  it('has no link on the sign-in page when it is closed', () => {
    show(<SignInPage />, 'false');
    expect(screen.queryByRole('link', { name: 'Sign up' })).not.toBeInTheDocument();
    expect(screen.queryByText(/No account\?/)).not.toBeInTheDocument();
  });

  it('shows a sentence instead of the form when it is closed', () => {
    show(<SignUpPage />, 'false');
    expect(screen.getByText('Sign-up is closed. Ask an administrator to add you.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Sign up' })).not.toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Sign in' })).toHaveAttribute('href', '/signin');
  });

  it('shows the form when it is open', () => {
    show(<SignUpPage />, 'true');
    expect(screen.getByRole('button', { name: 'Sign up' })).toBeInTheDocument();
  });

  it('shows the sentence of the gateway, which decides', async () => {
    vi.mocked(signup).mockRejectedValue(new Error('Sign-up is closed. Ask an administrator to add you.'));
    show(<SignUpPage />);
    fireEvent.change(screen.getByLabelText('Username'), { target: { value: 'ana' } });
    fireEvent.change(screen.getByLabelText('Email'), { target: { value: 'ana@example.com' } });
    fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'long-enough' } });
    fireEvent.click(screen.getByRole('button', { name: 'Sign up' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Sign-up is closed. Ask an administrator to add you.');
  });

  // The gateway reads SIGNUP_ENABLED with the same words.
  it.each(['false', 'False', '0', 'no', 'off'])('treats %s as closed', (value) => {
    window.__RUNTIME_CONFIG__ = { VITE_SIGNUP_ENABLED: value };
    expect(isSignupOpen()).toBe(false);
  });
});
