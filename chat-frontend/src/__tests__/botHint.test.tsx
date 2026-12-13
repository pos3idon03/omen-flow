import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import AppSidebar from '../components/layout/AppSidebar';
import SettingsPage from '../pages/SettingsPage';
import { getTriggerStatus } from '../api/userTriggers';
import { useAuthStore } from '../stores/authStore';
import { useBotStore } from '../stores/botStore';
import { useUIStore } from '../stores/uiStore';

vi.mock('../api/jobPositions', () => ({ listJobPositions: vi.fn().mockResolvedValue({ job_positions: [], total: 0 }), getJobPosition: vi.fn() }));
vi.mock('../api/userTriggers', () => ({ getTriggerStatus: vi.fn() }));

const bot = {
  service: 'telegram', is_active: true, channel_id: 'c', connected: true, bot_name: null, team_name: null, setup_urls: null,
  needs_pairing: true, pairing_code: null, pairing_expires_at: null, pairing_url: null,
};
const answer = (over = {}) => vi.mocked(getTriggerStatus).mockResolvedValue({ triggers: [{ ...bot, ...over }] });

const show = () => render(
  <MemoryRouter>
    <AppSidebar />
    <Routes><Route path="/settings" element={<SettingsPage />} /><Route path="*" element={null} /></Routes>
  </MemoryRouter>,
);

beforeEach(() => {
  useUIStore.setState({ sidebarOpen: true, isMobile: false });
  useAuthStore.setState({ user: { id: 'u1', username: 'ann', email: 'a@x.com', platform_role: 'Viewer', workflow_access: [] } });
});
afterEach(() => useBotStore.getState().reset());

it.each([true, false])('leads to a bot that answers nobody yet (sidebar open: %s)', async (sidebarOpen) => {
  answer();
  useUIStore.setState({ sidebarOpen });
  show();
  await userEvent.click(await screen.findByRole('button', { name: 'Finish connecting your Telegram bot' }));
  expect(await screen.findByRole('heading', { name: 'Connected Accounts' })).toBeInTheDocument();
});

it('closes the menu over the page on a phone', async () => {
  answer();
  useUIStore.setState({ isMobile: true });
  show();
  await userEvent.click(await screen.findByRole('button', { name: /Finish connecting/ }));
  expect(useUIStore.getState().sidebarOpen).toBe(false);
});

it.each([
  ['knows its owner', { needs_pairing: false }], ['is switched off', { is_active: false }], ['is not connected', { connected: false }],
])('says nothing about a bot that %s', async (_how, over) => {
  answer(over);
  show();
  await vi.waitFor(() => expect(getTriggerStatus).toHaveBeenCalled());
  await Promise.resolve();
  expect(screen.queryByRole('button', { name: /Finish connecting/ })).not.toBeInTheDocument();
});

it('is gone after a sign-out', async () => {
  answer();
  show();
  await screen.findByRole('button', { name: /Finish connecting/ });
  useAuthStore.getState().clearSession();
  expect(useBotStore.getState().waiting).toEqual([]);
});
