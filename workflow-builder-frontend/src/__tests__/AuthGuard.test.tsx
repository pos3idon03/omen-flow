import { describe, it, expect, beforeEach, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import AuthGuard from '../components/auth/AuthGuard';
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
});
