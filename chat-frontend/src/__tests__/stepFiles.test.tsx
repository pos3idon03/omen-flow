import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import type { DeepAgentSSEEvent } from '../api/deepAgent';
import { refreshSignedUrl } from '../api/storedFile';
import DeepAgentChat from '../components/deepAgent/DeepAgentChat';
import { useDeepAgentStore } from '../stores/deepAgentStore';
import type { Attachment } from '../types/execution';
import { happens, planOf, restart, stored } from './planServer';

// The files that a step of a plan makes are at its result, with a download at a fresh address.

vi.mock('../api/deepAgent', async () => (await import('./planServer')).planApi);
vi.mock('../api/approvals', () => ({ listApprovals: vi.fn().mockResolvedValue({ to_give: [], to_receive: [], done: [] }) }));
vi.mock('../api/storedFile', async (original) => ({
  ...(await original<typeof import('../api/storedFile')>()),
  refreshSignedUrl: vi.fn(),
}));

const s = () => useDeepAgentStore.getState();
const file = (original_name: string): Attachment =>
  ({ original_name, file_url: '', file_type: 'pdf', mime_type: 'application/pdf', storage_path: `made/${original_name}` });
const downloads = () => screen.queryAllByRole('button', { name: /^Download .*\.pdf$/ }).map((b) => b.getAttribute('aria-label'));
const DONE: DeepAgentSSEEvent = { type: 'step_done', step: 1, result: 'Here it is.', raw_output: 'All that was said.', attachments: [file('offer.pdf')] };

async function reload() {
  act(() => useDeepAgentStore.setState(useDeepAgentStore.getInitialState(), true));
  expect(downloads()).toEqual([]);
  await act(() => s().loadConversation('A'));
}

async function begin(attachments?: Attachment[]) {
  await act(async () => { await s().sendMessage('Write it', { attachments }); });
  await happens({ type: 'plan', plan: planOf('Write it') });
  await act(() => s().approvePlan());
}

beforeEach(() => {
  restart();
  vi.mocked(refreshSignedUrl).mockReset().mockResolvedValue('https://files.example/fresh');
  vi.stubGlobal('open', vi.fn());
  Element.prototype.scrollIntoView = vi.fn();
  useDeepAgentStore.setState(useDeepAgentStore.getInitialState(), true);
  render(<MemoryRouter><DeepAgentChat /></MemoryRouter>);
});

describe('the files of a step', () => {
  it('are there while its full output is closed, and open at a fresh address', async () => {
    await begin();
    await happens(DONE);
    expect(screen.getByRole('button', { name: 'Show full output' })).toHaveAttribute('aria-expanded', 'false');
    await userEvent.click(screen.getByRole('button', { name: 'Download offer.pdf' }));
    expect(refreshSignedUrl).toHaveBeenCalledWith({ storagePath: 'made/offer.pdf', signedUrl: '' });
    await waitFor(() => expect(window.open).toHaveBeenCalledWith('https://files.example/fresh', '_blank', 'noopener,noreferrer'));
  });

  it.each<[string, DeepAgentSSEEvent]>([
    ['is done', DONE],
    ['failed', { type: 'step_error', step: 1, content: 'No.', attachments: [file('offer.pdf')] }],
    ['asks', { type: 'step_clarification', step: 1, message: 'Which?', questions: ['Which city?'], attachments: [file('offer.pdf')] }],
  ])('that %s are there once: live, and after a reload that gets the row and the event', async (_what, event) => {
    await begin();
    await happens(event);
    expect(downloads()).toEqual(['Download offer.pdf']);
    await reload();
    // The run is still followed: all its events come again, after the rows.
    await happens({ type: 'status', label: 'Thinking', step: 1 });
    expect(downloads()).toEqual(['Download offer.pdf']);
  });

  it('stay with their step when the plan goes on after an answer', async () => {
    await begin();
    await happens({ type: 'step_clarification', step: 1, message: 'Which?', questions: ['Which city?'], attachments: [file('draft.pdf')] });
    await happens({ type: 'execution_paused', paused_at_step: 1, remaining_steps: [], accumulated_context: '' });
    await act(() => s().answerStepClarification('Athens'));
    await happens({ ...DONE, attachments: [file('final.pdf')] });
    const both = ['Download draft.pdf', 'Download final.pdf'];
    expect(downloads()).toEqual(both);
    await reload();
    expect(downloads()).toEqual(both);
  });

  it('are not shown when there are none', async () => {
    await begin();
    await happens({ ...DONE, attachments: undefined });
    expect(screen.getByText('Here it is.')).toBeInTheDocument();
    expect(downloads()).toEqual([]);
    expect(stored.rows[stored.rows.length - 1].metadata).not.toHaveProperty('attachments');
    await reload();
    expect(downloads()).toEqual([]);
  });

  it('are apart from those that the person has sent', async () => {
    await begin([file('mine.pdf')]);
    await happens(DONE);
    const check = () => {
      expect(downloads()).toEqual(['Download mine.pdf', 'Download offer.pdf']);
      const bubble = (name: string) => screen.getByRole('button', { name }).closest('.rounded-xl');
      expect(bubble('Download mine.pdf')).toHaveTextContent('Write it');
      expect(bubble('Download mine.pdf')).not.toHaveTextContent('Here it is.');
      expect(bubble('Download offer.pdf')).toHaveTextContent('Step 1 result');
    };
    check();
    await reload();
    check();
  });
});
