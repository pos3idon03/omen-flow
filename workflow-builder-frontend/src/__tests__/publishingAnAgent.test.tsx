import { useState } from 'react';
import { beforeEach, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import * as api from '../api/agents';
import PublishingBar from '../components/agents/PublishingBar';
import { askFirst } from '../components/shared/askFirst';
import AgentEditorPage from '../pages/AgentEditorPage';
import type { AgentDraft, StandaloneAgent } from '../types/agent';
import { asRole } from './asRole';

vi.mock('../api/client');
vi.mock('../api/agents');
vi.mock('../components/shared/askFirst');

const AGENT = { id: 'a', name: 'Mailer', description: '', config: {}, needs_approval: true, draft_state: 'waiting' } as StandaloneAgent;
const DRAFT: AgentDraft = {
  name: 'Post', description: 'New text', config: {}, revision: 'r1', state: 'waiting', changed_by: 'ana', changed_at: '2026-01-01T00:00:00Z',
  note: 'Friendlier', note_by: 'ana', diff: '-role: Clerk\n+role: Writer', keys_changed: false, not_publishable: null,
};
const changed = vi.fn();

function Bar({ start }: { start: Partial<StandaloneAgent> }) {
  const [agent, setAgent] = useState({ ...AGENT, ...start });
  return <PublishingBar agent={agent} followers={2} onChanged={(now, isDiscarded) => { setAgent(now); changed(isDiscarded); }} />;
}
const open = async (draft: Partial<AgentDraft> = {}, agent: Partial<StandaloneAgent> = {}) => {
  vi.mocked(api.getDraft).mockResolvedValue({ ...DRAFT, ...draft });
  const user = userEvent.setup();
  render(<Bar start={{ draft_state: draft.state ?? 'waiting', ...agent }} />);
  await user.click(screen.getByRole('button', { name: 'See changes' }));
  await screen.findByText('+role: Writer');
  return user;
};
const button = (name: string) => screen.queryByRole('button', { name });

beforeEach(() => {
  vi.resetAllMocks();
  Element.prototype.scrollIntoView = vi.fn();
  asRole('Builder');
  vi.mocked(askFirst).mockResolvedValue(true);
});

it('another person approves the draft that they see', async () => {
  vi.mocked(api.publishDraft).mockResolvedValue({ ...AGENT, draft_state: null });
  const user = await open();
  expect(screen.getByText('Friendlier')).toBeInTheDocument();
  expect(button('Send back')).toBeDisabled();
  await user.click(button('Approve and publish')!);
  expect(api.publishDraft).toHaveBeenCalledWith('a', 'r1');
  await screen.findByText(/stay a draft until another person approves/);
});

it('sends it back with a reason', async () => {
  vi.mocked(api.sendDraftBack).mockResolvedValue({ ...AGENT, draft_state: 'sent_back' });
  const user = await open();
  await user.type(screen.getByRole('textbox'), 'Too long');
  await user.click(button('Send back')!);
  expect(api.sendDraftBack).toHaveBeenCalledWith('a', 'r1', 'Too long');
});

it('who wrote it reads why they cannot approve it', async () => {
  await open({ not_publishable: 'Another person must approve it.' });
  expect(screen.getByText('Another person must approve it.')).toBeInTheDocument();
  expect(button('Approve and publish')).toBeNull();
});

it('asks for approval first, and says when a key changed', async () => {
  vi.mocked(api.askForApproval).mockResolvedValue(AGENT);
  const user = await open({ state: 'draft', note: '', keys_changed: true, not_publishable: 'Not asked yet.' });
  expect(screen.getByText(/A key or an address was changed/)).toBeInTheDocument();
  expect(button('Approve and publish')).toBeNull();
  await user.type(screen.getByRole('textbox'), 'Shorter');
  await user.click(button('Ask for approval')!);
  expect(api.askForApproval).toHaveBeenCalledWith('a', 'Shorter');
});

it('a refusal stays on the screen with the draft', async () => {
  vi.mocked(api.publishDraft).mockRejectedValue(new Error('This draft was changed since you opened it.'));
  const user = await open();
  await user.click(button('Approve and publish')!);
  expect(await screen.findByRole('alert')).toHaveTextContent('changed since');
});

it('a draft of before is published by anybody when no approval is needed', async () => {
  await open({ state: 'draft' }, { needs_approval: false });
  expect(button('Publish')).toBeEnabled();
  expect(button('Ask for approval')).toBeNull();
});

it('only an Admin is offered to turn approval off', () => {
  const { unmount } = render(<Bar start={{ draft_state: null }} />);
  expect(button('Stop requiring approval')).toBeNull();
  unmount();
  asRole('Admin');
  render(<Bar start={{ draft_state: null }} />);
  expect(button('Stop requiring approval')).toBeEnabled();
});

it('the editor opens the draft, saves to it, and shows the agent again when it is discarded', async () => {
  vi.mocked(api.getAgent).mockResolvedValue({ ...AGENT, draft_state: 'draft' });
  vi.mocked(api.getDraft).mockResolvedValue({ ...DRAFT, state: 'draft' });
  vi.mocked(api.usesOfAgent).mockResolvedValue({ agents: [], steps: [] });
  vi.mocked(api.listChatThreads).mockResolvedValue([]);
  vi.mocked(api.updateAgent).mockResolvedValue({ ...AGENT, draft_state: 'draft' });
  vi.mocked(api.discardDraft).mockResolvedValue({ ...AGENT, draft_state: null });
  vi.mocked(api.startAgentRun).mockReturnValue(new Promise(() => {}));
  const user = userEvent.setup();
  render(<MemoryRouter initialEntries={['/agents/a']}><Routes><Route path="/agents/:id" element={<AgentEditorPage />} /></Routes></MemoryRouter>);
  await screen.findByDisplayValue('Post');
  await user.click(button('Save Draft')!);
  await waitFor(() => expect(api.updateAgent).toHaveBeenCalledWith('a', expect.objectContaining({ name: 'Post' })));

  await user.type(screen.getByRole('textbox', { name: 'Message' }), 'Hi{Enter}');
  await waitFor(() => expect(vi.mocked(api.startAgentRun).mock.calls[0][5]).toBe(true));

  await user.click(button('See changes')!);
  await user.click(await screen.findByRole('button', { name: 'Discard draft' }));
  expect(await screen.findByDisplayValue('Mailer')).toBeInTheDocument();
});
