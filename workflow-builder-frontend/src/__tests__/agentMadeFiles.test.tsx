import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { act, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import AgentChatPanel from '../components/agents/AgentChatPanel';
import { getChatHistory } from '../api/agents';
import { followRun, terminateRun } from '../api/runs';
import apiClient from '../api/client';
import { agentRuns, chat, CHAT_RUN } from './agentRun';
import { guardEvent } from './approvalRow';
import { answers } from './runAnswers';
import type { AgentChatEvent, AgentChatMessage } from '../types/agent';
import type { Attachment } from '../types/execution';

vi.mock('../api/execution', () => ({ uploadAttachment: vi.fn(), terminateThread: vi.fn() }));
vi.mock('../api/runs', () => ({ followRun: vi.fn(), getRunStatus: vi.fn(), terminateRun: vi.fn() }));
vi.mock('../api/agents', () => ({ startAgentRun: vi.fn(), resumeAgentRun: vi.fn(), getChatHistory: vi.fn() }));

const FRESH = '/api/storage/v1/object/sign/attachments/agent-outputs/t1/cv.docx?token=fresh';
const cv: Attachment = {
  file_url: '/api/storage/v1/object/sign/attachments/agent-outputs/t1/cv.docx?token=old',
  storage_path: 'agent-outputs/t1/cv.docx',
  file_type: 'document',
  mime_type: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
  original_name: 'a_very_long_name_of_a_candidate_for_the_role_of_engineer.docx',
};
const ANSWER = 'The file is attached.';
const question: AgentChatMessage = { id: 'm1', role: 'user', content: 'Make it', tool_calls: [] };
const answer = (attachments?: Attachment[] | null): AgentChatMessage => ({
  id: 'm2', role: 'assistant', content: ANSWER, tool_calls: [], attachments,
});

const list = () => screen.queryByRole('list', { name: 'Files from the agent' });
const button = () => screen.getByRole('button', { name: `Download ${cv.original_name}` });
const saved = (messages: AgentChatMessage[], more = {}) =>
  vi.mocked(getChatHistory).mockResolvedValue({ thread_id: 't1', messages, ...more });
const say = (event: Parameters<typeof chat>[0]) => act(async () => chat(event));
const send = async () => {
  await userEvent.type(screen.getByLabelText('Message'), 'Make it');
  await userEvent.click(screen.getByRole('button', { name: /send/i }));
};

describe('the files that an agent made', () => {
  let opened: HTMLAnchorElement[];
  const post = vi.spyOn(apiClient, 'post');

  beforeEach(() => {
    vi.clearAllMocks();
    agentRuns();
    opened = [];
    post.mockResolvedValue({ data: { signed_url: FRESH } });
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) { opened.push(this); });
  });
  afterEach(() => vi.mocked(HTMLAnchorElement.prototype.click).mockRestore());

  it('are under the answer when the run ends, with whole names and types', async () => {
    render(<AgentChatPanel agentId="a1" />);
    await send();
    await say({ type: 'done', response: ANSWER, attachments: [cv] });

    expect(within(list()!).getByText(cv.original_name)).toBeInTheDocument();
    expect(within(list()!).getByText('Word')).toBeInTheDocument();
    expect(screen.getByText(ANSWER).compareDocumentPosition(list()!)).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
  });

  it('are shown when the run ends without a text', async () => {
    render(<AgentChatPanel agentId="a1" />);
    await send();
    await say({ type: 'done', response: '', attachments: [cv] });
    expect(button()).toBeInTheDocument();
  });

  it('are there after an approval', async () => {
    saved([question], {
      open_question: guardEvent({ name: 'cv.docx' }) as AgentChatEvent,
    });
    render(<AgentChatPanel agentId="a1" selectedThreadId={answers.start.without_a_conversation.thread_id} />);
    await userEvent.click(await screen.findByRole('button', { name: /approve/i }));
    await say({ type: 'done', response: ANSWER, attachments: [cv] });
    expect(button()).toBeInTheDocument();
  });

  it('are there after a reload, and the keyboard saves one from a new address', async () => {
    saved([question, answer([cv])]);
    render(<AgentChatPanel agentId="a1" selectedThreadId="t1" />);
    (await screen.findByRole('button', { name: `Download ${cv.original_name}` })).focus();
    await userEvent.keyboard('{Enter}');

    await waitFor(() => expect(opened).toHaveLength(1));
    expect(post).toHaveBeenCalledWith('/attachments/refresh-url', { storage_path: cv.storage_path, signed_url: cv.file_url });
    expect(opened[0].getAttribute('href')).toBe(FRESH);
    expect(opened[0].download).toBe(cv.original_name);
  });

  it.each([
    ['both have them', [cv]],
    ['only the event has them', undefined],
  ])('are shown once when the event and the history arrive and %s', async (_, inHistory) => {
    saved([question], { running_run_id: CHAT_RUN });
    render(<AgentChatPanel agentId="a1" selectedThreadId="t1" />);
    await screen.findByText('Make it');
    // The run is followed from the history, so the first event finds its reader.
    saved([question, answer(inHistory)]);
    await say({ type: 'done', response: ANSWER, attachments: [cv] });

    await waitFor(() => expect(getChatHistory).toHaveBeenCalledTimes(2));
    expect(screen.getAllByText(ANSWER)).toHaveLength(1);
    expect(screen.getAllByRole('button', { name: /^Download / })).toHaveLength(1);
  });

  it.each([[undefined], [null], [[]]])('are not mentioned when there are none: %s', async (none) => {
    saved([question, answer(none)]);
    render(<AgentChatPanel agentId="a1" selectedThreadId="t1" />);
    expect(await screen.findByText(ANSWER)).toBeInTheDocument();
    expect(list()).not.toBeInTheDocument();
  });

  it.each([
    'javascript:alert(1)', 'https://evil.example/cv.docx', '', '//evil.example/storage/v1/object/sign/cv.docx',
    '\\\\evil.example\\storage/v1/object/sign/cv.docx', '/\t/evil.example/storage/v1/object/sign/cv.docx',
    'javascript:/storage/v1/object/sign/cv.docx',
  ])('are not opened from another address: %s', async (file_url) => {
    saved([question, answer([{ ...cv, file_url, storage_path: undefined }])]);
    render(<AgentChatPanel agentId="a1" selectedThreadId="t1" />);
    expect(await screen.findByText(/cannot be downloaded/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /^Download / })).not.toBeInTheDocument();
    expect(within(list()!).queryByRole('link')).not.toBeInTheDocument();
  });

  describe('when the run ends without an answer', () => {
    const THREAD = answers.start.without_a_conversation.thread_id;
    const NOTE = 'The memo was sent.';
    const made: AgentChatMessage = { ...answer([cv]), content: 'These files were made before the work ended:' };
    const said = (id: string, content: string): AgentChatMessage => ({ id, role: 'assistant', content, tool_calls: [] });
    const waits = {
      ...guardEvent({ name: 'cv.docx' }), type: 'interrupt', notification_channel: 'approvals_page', resume_run_id: 'run-2',
    } as AgentChatEvent;
    const ENDS = [['error'], ['terminated']] as const;
    const downloads = () => screen.queryAllByRole('button', { name: /^Download / });
    const follower = () => vi.mocked(followRun).mock.calls.find(([id]) => id === 'run-2')![1] as unknown as (event: AgentChatEvent) => void;

    it.each(ENDS)('are there at once, and once after the saved messages were read: %s', async (type) => {
      let read!: (value: Awaited<ReturnType<typeof getChatHistory>>) => void;
      vi.mocked(getChatHistory).mockReturnValue(new Promise((resolve) => { read = resolve; }));
      render(<AgentChatPanel agentId="a1" />);
      await send();
      await say({ type, message: 'It ended.', attachments: [cv] });
      expect(downloads()).toHaveLength(1);
      expect(screen.getByText('It ended.')).toBeInTheDocument();

      await act(async () => read({ thread_id: THREAD, messages: [question, made, said('m3', 'It ended.')] }));
      expect(downloads()).toHaveLength(1);
      expect(screen.getAllByText('It ended.')).toHaveLength(1);
    });

    it('stay when the saved messages do not have them yet', async () => {
      saved([question]);
      render(<AgentChatPanel agentId="a1" />);
      await send();
      await say({ type: 'error', message: 'It ended.', attachments: [cv] });
      expect(downloads()).toHaveLength(1);
      expect(screen.getByRole('alert')).toHaveTextContent('It ended.');
    });

    it('are there after an approved action, whose note is saved apart from the reason', async () => {
      saved([question], { open_question: guardEvent({ name: 'cv.docx' }) });
      render(<AgentChatPanel agentId="a1" selectedThreadId={THREAD} />);
      await userEvent.click(await screen.findByRole('button', { name: /approve/i }));
      saved([question, made, said('m3', NOTE), said('m4', 'It failed.')]);
      await say({ type: 'error', message: `${NOTE} It failed.` });
      expect(await screen.findByText(NOTE)).toBeInTheDocument();
      expect(downloads()).toHaveLength(1);
      expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    });

    it.each(ENDS)('are there when it went on after a reviewer: %s', async (type) => {
      saved([question], { open_question: waits });
      render(<AgentChatPanel agentId="a1" selectedThreadId={THREAD} />, { wrapper: MemoryRouter });
      await screen.findByText('Waiting for a reviewer');
      await act(async () => follower()({ type: 'chunk', content: 'I go on' }));
      await act(async () => follower()({ type, message: 'It ended.', attachments: [cv] }));
      expect(downloads()).toHaveLength(1);
      expect(screen.getByText('It ended.')).toBeInTheDocument();
    });

    it('are there when it was stopped while it waited for a reviewer, although no event says it', async () => {
      saved([question], { open_question: waits });
      vi.mocked(terminateRun).mockResolvedValue({ terminated: true, outcome: 'ended', message: '' } as never);
      render(<AgentChatPanel agentId="a1" selectedThreadId={THREAD} />, { wrapper: MemoryRouter });
      await screen.findByText('Waiting for a reviewer');
      saved([question, made]);
      await userEvent.click(screen.getByRole('button', { name: 'Stop' }));
      await waitFor(() => expect(downloads()).toHaveLength(1));
      expect(screen.getByText('This was stopped.')).toBeInTheDocument();
    });
  });

  it.each([
    [404, /no longer there/],
    [502, /Try again/],
  ])('say why one was not saved: %s', async (status, text) => {
    saved([question, answer([cv])]);
    post.mockRejectedValue(Object.assign(new Error('No.'), { status }));
    render(<AgentChatPanel agentId="a1" selectedThreadId="t1" />);
    await userEvent.click(await screen.findByRole('button', { name: `Download ${cv.original_name}` }));
    expect(await screen.findByRole('alert')).toHaveTextContent(text);
    expect(opened).toHaveLength(0);
    expect(button()).toBeEnabled();
  });
});
