import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import ChatView from '../components/chat/ChatView';
import { getRunStatus, startRun, terminateRun } from '../api/runs';
import { stopWatching } from '../stores/runTurn';
import { useChatStore } from '../stores/chatStore';
import { guardEvent } from './approvalRow';
import { AGENT_CONVERSATION, contents, CONVERSATION, emptyPage, openPage } from './chatPage';
import { forget, history, last, records, streams } from './chatServer';
import type { SSEEvent, StopOutcome } from '../types/execution';

vi.mock('../api/history', async () => (await import('./chatServer')).history);
vi.mock('../api/chat', () => ({
  uploadAttachment: vi.fn(), terminateThread: vi.fn(), startRoute: vi.fn(),
  generateChatTitle: vi.fn().mockResolvedValue('Title'),
}));
vi.mock('../api/observability', () => ({ fetchWorkflowAvgDuration: vi.fn().mockResolvedValue({}) }));
vi.mock('../api/evaluations', () => ({ pollEvaluation: vi.fn().mockResolvedValue(null) }));
vi.mock('../api/approvals', () => ({ listApprovals: vi.fn().mockResolvedValue({ to_give: [], to_receive: [], done: [] }) }));
vi.mock('../api/runs', async () => (await import('./chatServer')).runs);
vi.mock('../api/agents', async () => (await import('./chatServer')).agents);

const OTHER = { ...CONVERSATION, id: 'c2', threadId: 'thread-2' };
/** From the backend's `workflow_executor.py`. */
const LIMIT = 'The workflow reached its maximum complexity limit. Partial results from completed agents are included above.';
/** From `cut_off_action` in the backend's `stop.py`. */
const PARTLY = 'The approved action send_memo was at work when this was stopped, so it may already be partly done. '
  + 'Please check before you ask for it again.';
const reply = (outcome: StopOutcome, message = 'Terminated') =>
  ({ terminated: outcome === 'ended', outcome, message, thread_id: 'thread-1' });
const send = (...events: SSEEvent[]) => act(async () => events.forEach((event) => last().send(event)));
const stopButton = () => screen.queryByRole('button', { name: /^Stop/ });
const box = () => screen.getByRole('textbox', { name: 'Message' });

async function running(conversation = CONVERSATION) {
  await openPage(conversation, OTHER);
  render(<MemoryRouter><ChatView /></MemoryRouter>);
  await act(async () => { await useChatStore.getState().sendMessage('Write it'); });
  return userEvent.setup();
}

describe('the end of a run', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
    stopWatching();
    forget();
    Element.prototype.scrollIntoView = vi.fn();
    vi.mocked(startRun).mockResolvedValue({ run_id: 'run-1', thread_id: 'thread-1', status: 'queued' });
  });

  it.each([
    ['with the reason', { type: 'terminated', message: PARTLY }, PARTLY],
    ['without one', { type: 'terminated' }, 'This was stopped before it ended. An action that was at work may already be partly done.'],
    ['with an error', { type: 'error', message: 'The model is not reachable.' }, 'Error: The model is not reachable.'],
  ])('says what is known %s, also after a reload', async (_what, event, text) => {
    await running();
    await send(event as SSEEvent);
    expect(contents()).toEqual(['user: Write it', `system: ${text}`]);
    await act(() => openPage(CONVERSATION));
    expect(contents()).toEqual(['user: Write it', `system: ${text}`]);
  });

  it.each([
    'You already have a run at work in this conversation.', 'The queue cannot be reached. Please send it again later.',
  ])('is no end at all for a request that was not taken: it goes back into the box with the reason: %s', async (detail) => {
    vi.mocked(startRun).mockRejectedValueOnce(Object.assign(new Error(detail), { status: 409 }));
    await running();
    expect(screen.getByRole('alert')).toHaveTextContent(detail);
    expect(box()).toHaveValue('Write it');
    expect(contents()).toEqual([]);
    expect(stopButton()).not.toBeInTheDocument();
  });

  describe('at the step limit', () => {
    it('keeps the results that the text speaks of', async () => {
      await running();
      await send(
        { type: 'chunk', node: 'Reader', content: 'The figures are up.' }, { type: 'chunk', node: 'Tools' },
        { type: 'chunk', node: 'Writer', content: 'The memo is written.' },
        { type: 'chunk', node: '__system__', content: LIMIT }, { type: 'done', response: LIMIT, partial_results: true },
      );
      const text = `The figures are up.\n\nThe memo is written.\n\n${LIMIT}`;
      expect(contents()[1]).toBe(`assistant: ${text}`);
    });

    it('does not speak of results that are not here', async () => {
      await running();
      await send({ type: 'done', response: `${LIMIT}\n\nNot carried out: send the memo.`, partial_results: true });
      expect(contents()[1]).toBe(
        'assistant: The workflow reached its maximum complexity limit.\n\nNot carried out: send the memo.',
      );
    });
  });

  describe('after Stop', () => {
    it.each(['event', 'reply'])('is the same when the %s comes first', async (first) => {
      let answer!: (value: ReturnType<typeof reply>) => void;
      vi.mocked(terminateRun).mockReturnValue(new Promise((resolve) => { answer = resolve; }));
      const user = await running();
      await user.click(stopButton()!);
      expect(terminateRun).toHaveBeenCalledWith('run-1');
      expect(screen.getByRole('button', { name: 'Stopping...' })).toBeDisabled();

      const steps = [() => send({ type: 'terminated', message: PARTLY }), () => act(async () => answer(reply('ended')))];
      for (const step of first === 'event' ? steps : steps.reverse()) await step();
      expect(stopButton()).not.toBeInTheDocument();
      expect(contents()).toEqual(['user: Write it', `system: ${PARTLY}`]);
      expect(useChatStore.getState().stopping.size).toBe(0);
      expect(useChatStore.getState().notice).toBeNull();
    });

    it('can still be a result or a question: the last event says it', async () => {
      vi.mocked(terminateRun).mockResolvedValue(reply('not_yet', 'Cancellation requested.'));
      const user = await running();
      await user.click(stopButton()!);
      await send({ type: 'interrupt', workflow_id: 'wf', ...guardEvent({ to: 'board' }) });
      expect(screen.getByRole('button', { name: 'Approve' })).toBeEnabled();
      expect(useChatStore.getState().stopping.size).toBe(0);
    });

    it('is not touched by an answer that comes after the next run has begun', async () => {
      let answer!: (value: ReturnType<typeof reply>) => void;
      vi.mocked(terminateRun).mockReturnValue(new Promise((resolve) => { answer = resolve; }));
      const user = await running();
      await user.click(stopButton()!);
      await send({ type: 'done', response: 'Sent.' });
      await user.type(box(), 'Another{Enter}');
      await act(async () => answer(reply('failed', 'I could not find out.')));
      expect(useChatStore.getState().notice).toBeNull();
      expect(screen.getByRole('button', { name: 'Stop' })).toBeEnabled();
    });

    it.each([
      ['failed', () => Promise.resolve(reply('failed', 'I could not find out.')), 'I could not find out.'],
      ['refused', () => Promise.reject(Object.assign(new Error('You may not stop this.'), { status: 403 })), 'You may not stop this.'],
    ])('shows a stop that %s, and offers it again', async (_what, answer, text) => {
      vi.mocked(terminateRun).mockImplementation(answer);
      const user = await running();
      await user.click(stopButton()!);
      expect(screen.getByRole('alert')).toHaveTextContent(text);
      expect(screen.getByRole('button', { name: 'Stop' })).toBeEnabled();
    });

    it('waits for the id of a run that has just been asked for', async () => {
      let started!: (value: Awaited<ReturnType<typeof startRun>>) => void;
      vi.mocked(startRun).mockReturnValue(new Promise((resolve) => { started = resolve; }));
      vi.mocked(terminateRun).mockResolvedValue(reply('not_begun'));
      await openPage(CONVERSATION);
      render(<MemoryRouter><ChatView /></MemoryRouter>);
      await act(async () => { void useChatStore.getState().sendMessage('Write it'); });
      await userEvent.click(stopButton()!);
      expect(terminateRun).not.toHaveBeenCalled();
      await act(async () => started({ run_id: 'run-9', thread_id: 'thread-1', status: 'queued' }));
      expect(terminateRun).toHaveBeenCalledTimes(1);
      expect(terminateRun).toHaveBeenCalledWith('run-9');
    });

    it('goes to the run on the screen, whatever was started last', async () => {
      vi.mocked(terminateRun).mockResolvedValue(reply('ended'));
      const user = await running();
      vi.mocked(startRun).mockResolvedValue({ run_id: 'run-2', thread_id: 'thread-2', status: 'queued' });
      await act(() => useChatStore.getState().switchConversation('c2'));
      expect(stopButton()).not.toBeInTheDocument();
      await act(async () => { await useChatStore.getState().sendMessage('Write another'); });
      await act(() => useChatStore.getState().switchConversation('c1'));
      await user.click(stopButton()!);
      expect(terminateRun).toHaveBeenCalledWith('run-1');
      await act(async () => streams[0].send({ type: 'terminated', message: PARTLY }));
      expect(contents('c1')).toEqual(['user: Write it', `system: ${PARTLY}`]);
      expect(contents('c2')).toEqual(['user: Write another']);
    });

    it('names the run of an agent', async () => {
      vi.mocked(terminateRun).mockResolvedValue(reply('ended'));
      const user = await running(AGENT_CONVERSATION);
      await user.click(stopButton()!);
      expect(terminateRun).toHaveBeenCalledWith('agent');
      await send({ type: 'terminated', message: 'This was stopped.' });
      expect(contents()[1]).toBe('system: This was stopped.');
    });
  });
});
