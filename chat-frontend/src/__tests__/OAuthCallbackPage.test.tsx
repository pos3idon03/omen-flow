import { StrictMode } from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import OAuthCallbackPage from '../pages/OAuthCallbackPage';
import { finishApp } from '../api/connectedApps';
import { finishOAuth } from '../api/toolAccounts';

vi.mock('../api/connectedApps', () => ({ finishApp: vi.fn() }));
vi.mock('../api/toolAccounts', () => ({ finishOAuth: vi.fn() }));

function Address() {
  const { search } = useLocation();
  return <span data-testid="search">{search}</span>;
}

const open = (search: string) => render(
  <StrictMode>
    <MemoryRouter initialEntries={[`/oauth/callback${search}`]}>
      <Routes><Route path="/oauth/callback" element={<><OAuthCallbackPage /><Address /></>} /></Routes>
    </MemoryRouter>
  </StrictMode>,
);

beforeEach(() => vi.clearAllMocks());

describe('OAuthCallbackPage', () => {
  it('finishes once, even in StrictMode, and removes the code from the address', async () => {
    vi.mocked(finishOAuth).mockResolvedValue({ tool_id: 'o1', tool_name: 'Ads' });
    open('?code=c1&state=s1');
    expect(screen.getByRole('status')).toHaveTextContent('Connecting your account');
    expect(await screen.findByRole('heading', { name: 'Connected to Ads' })).toBeInTheDocument();
    expect(finishOAuth).toHaveBeenCalledTimes(1);
    expect(finishOAuth).toHaveBeenCalledWith({ code: 'c1', state: 's1' });
    expect(screen.getByTestId('search')).toBeEmptyDOMElement();
    expect(screen.getByRole('link', { name: 'Back to Settings' })).toHaveAttribute('href', '/settings');
  });

  it('shows the reason of the server and a way to try again', async () => {
    vi.mocked(finishOAuth).mockRejectedValue(new Error('The provider refused: access_denied'));
    open('?error=access_denied&state=s1');
    expect(await screen.findByRole('alert')).toHaveTextContent('The provider refused: access_denied');
    expect(finishOAuth).toHaveBeenCalledWith({ error: 'access_denied', state: 's1' });
    expect(screen.getByRole('link', { name: 'Try again from Settings' })).toHaveAttribute('href', '/settings');
  });

  it('finishes an app once and says whose account it is', async () => {
    vi.mocked(finishApp).mockResolvedValue({ name: 'Gmail', label: 'ann@x.com' });
    open('?status=success&session_uri=s-1');
    expect(await screen.findByRole('heading', { name: 'Connected to Gmail as ann@x.com' })).toBeInTheDocument();
    expect(finishApp).toHaveBeenCalledTimes(1);
    expect(finishApp).toHaveBeenCalledWith({ session_uri: 's-1', failed: false });
    expect(screen.getByTestId('search')).toBeEmptyDOMElement();
  });

  it.each([
    ['?status=failed&connected_account_id=ca_1', true],
    ['?status=success&connected_account_id=ca_1', false],
  ])('tells the server about a return without a check: %s', async (search, failed) => {
    vi.mocked(finishApp).mockRejectedValue(new Error('Nothing was connected'));
    open(search);
    expect(await screen.findByRole('alert')).toHaveTextContent('Nothing was connected');
    expect(finishApp).toHaveBeenCalledWith({ session_uri: '', failed });
    expect(finishOAuth).not.toHaveBeenCalled();
  });

  it('sends nothing without a state', async () => {
    open('');
    expect(await screen.findByRole('alert')).toHaveTextContent(/nothing to finish/i);
    expect(finishOAuth).not.toHaveBeenCalled();
  });
});
