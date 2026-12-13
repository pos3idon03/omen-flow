import { useState } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import SignInPage from '../pages/SignInPage';
import AuthGuard from '../components/auth/AuthGuard';
import { fetchMe, login } from '../api/auth';
import apiClient from '../api/client';
import { useKeptText } from '../hooks/useKeptText';
import { useAuthStore } from '../stores/authStore';
import { keepRefused, noteEnd, takeKept } from '../utils/signInEnd';

vi.mock('../api/auth', () => ({ login: vi.fn(), fetchMe: vi.fn(), isTwoFactorChallenge: () => false }));

const SENTENCE = /Your sign-in has ended\. Please sign in again/;
const person = (id: string) => ({ id, username: id, email: `${id}@x.com`, platform_role: 'Builder', workflow_access: [] });

function Box() {
  const [text, setText] = useState('');
  useKeptText(text, setText);
  return <textarea aria-label="Message" value={text} onChange={(e) => setText(e.target.value)} />;
}
const box = () => screen.getByLabelText('Message');

/** Types into the box of a page, and the sign-in ends there. */
async function typeAndEnd(text: string) {
  useAuthStore.getState().setSession('t', person('ann') as never);
  const { unmount } = render(<Box />);
  await userEvent.click(box());
  await userEvent.paste(text);
  useAuthStore.getState().clearSession();
  noteEnd('ann');
  unmount();
}

describe('after a sign-in has ended', () => {
  beforeEach(() => {
    localStorage.clear();
    sessionStorage.clear();
    window.history.replaceState({}, '', '/position/3');
  });

  afterEach(() => vi.unstubAllGlobals());

  it('the page is left once: nothing shows the sign-in page before it loads', async () => {
    const replace = vi.fn();
    vi.stubGlobal('location', { pathname: '/position/3', replace });
    useAuthStore.getState().setSession('t', person('ann') as never);
    vi.mocked(fetchMe).mockResolvedValueOnce({ user: person('ann') as never });
    render(
      <MemoryRouter initialEntries={['/position/3']}>
        <Routes>
          <Route path="/signin" element={<p>Sign in</p>} />
          <Route element={<AuthGuard />}><Route path="/position/3" element={<p>The position</p>} /></Route>
        </Routes>
      </MemoryRouter>,
    );
    expect(await screen.findByText('The position')).toBeInTheDocument();
    vi.mocked(fetchMe).mockRejectedValue(Object.assign(new Error('Ended'), { status: 401 }));
    await expect(apiClient.get('/x', {
      adapter: (config) => Promise.reject(Object.assign(new Error('x'), { config, response: { status: 401, data: {} } })),
    })).rejects.toMatchObject({ status: 401 });
    await vi.waitFor(() => expect(replace).toHaveBeenCalledWith('/signin'));
    expect(await screen.findByText('Loading…')).toBeInTheDocument();
    expect(screen.queryByText('Sign in')).not.toBeInTheDocument();
  });

  it('the sign-in page says so, and leads back to where the person was', async () => {
    await typeAndEnd('');
    vi.mocked(login).mockResolvedValue({ access_token: 't', token_type: 'bearer', user: person('ann') as never });
    render(
      <MemoryRouter initialEntries={['/signin']}>
        <Routes><Route path="/signin" element={<SignInPage />} /><Route path="/position/3" element={<p>The position</p>} /></Routes>
      </MemoryRouter>,
    );
    expect(screen.getByRole('status')).toHaveTextContent(SENTENCE);
    await userEvent.type(screen.getByLabelText('Email'), 'ann@x.com');
    await userEvent.type(screen.getByLabelText('Password'), 'secret');
    await userEvent.click(screen.getByRole('button', { name: 'Sign in' }));
    expect(await screen.findByText('The position')).toBeInTheDocument();
  });

  it('the page says nothing to somebody who left themselves', () => {
    useAuthStore.getState().setSession('t', person('ann') as never);
    useAuthStore.getState().clearSession();
    render(<MemoryRouter><SignInPage /></MemoryRouter>);
    expect(screen.queryByRole('status')).not.toBeInTheDocument();
  });

  it('what the person had typed is in the box again, once', async () => {
    await typeAndEnd('Half a question');
    useAuthStore.getState().setSession('t2', person('ann') as never);
    const { unmount } = render(<Box />);
    expect(box()).toHaveValue('Half a question');
    unmount();
    render(<Box />);
    expect(box()).toHaveValue('');
  });

  it.each([
    ['another person', 'bob', '/position/3'], ['another page', 'ann', '/position/4'],
  ])('it is not shown to or on %s', async (_who, who, path) => {
    await typeAndEnd('Half a question');
    useAuthStore.getState().setSession('t2', person(who) as never);
    window.history.replaceState({}, '', path);
    render(<Box />);
    expect(box()).toHaveValue('');
  });

  it('a sign-out leaves nothing of it', async () => {
    await typeAndEnd('Half a question');
    useAuthStore.getState().setSession('t2', person('ann') as never);
    useAuthStore.getState().clearSession();
    expect(sessionStorage).toHaveLength(0);
  });

  it('a text that was refused is kept too, but not for the next person', () => {
    const { setSession, clearSession } = useAuthStore.getState();
    setSession('t', person('ann') as never);
    keepRefused('A secret of Ann');
    clearSession();
    setSession('t2', person('bob') as never);
    noteEnd('bob');
    setSession('t3', person('bob') as never);
    expect(takeKept()).toBe('');

    keepRefused('A question of Bob');
    noteEnd('bob');
    setSession('t4', person('bob') as never);
    expect(takeKept()).toBe('A question of Bob');
  });

  it('a very long text is not stored', async () => {
    await typeAndEnd('x'.repeat(20_001));
    expect(JSON.stringify({ ...sessionStorage })).not.toContain('xxx');
  });
});
