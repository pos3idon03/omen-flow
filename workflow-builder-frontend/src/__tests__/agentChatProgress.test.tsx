import { act, fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import AgentChatPanel from '../components/agents/AgentChatPanel';
import type { AgentChatEvent } from '../types/agent';
import { agentRuns, chat } from './agentRun';
import { guardEvent } from './approvalRow';

vi.mock('../api/execution', () => ({ uploadAttachment: vi.fn(), terminateThread: vi.fn() }));
vi.mock('../api/approvals', () => ({ listApprovals: vi.fn().mockResolvedValue({ to_give: [], to_receive: [], done: [] }) }));
vi.mock('../api/runs', () => ({ followRun: vi.fn(), getRunStatus: vi.fn(), terminateRun: vi.fn() }));
vi.mock('../api/agents', () => ({ startAgentRun: vi.fn(), resumeAgentRun: vi.fn(), getChatHistory: vi.fn().mockResolvedValue({ messages: [] }) }));

type Send = (event: AgentChatEvent) => void;
let follow: Send;

const send = async (to: () => Send, ...events: unknown[]) => {
  await act(async () => events.forEach((e) => to()(e as AgentChatEvent)));
  act(() => vi.advanceTimersByTime(0));
};
const says = (...events: unknown[]) => send(() => chat, ...events);
const pass = (ms: number) => act(() => vi.advanceTimersByTime(ms));
const status = (label: string) => ({ type: 'status', phase: 'tool', label, node: 'agent' });
const tool = { type: 'tool_call', name: 'web_search' };
const plan = (...states: string[]) => ({
  type: 'plan_progress', node: 'agent', steps: states.map((s, i) => ({ title: `Step no. ${i + 1}`, status: s })),
});
const rows = () => screen.getAllByRole('listitem').map((row) => row.textContent);
const line = () => screen.getByTestId('run-status');
const panel = (active = true) => <MemoryRouter><AgentChatPanel agentId="a1" active={active} /></MemoryRouter>;

async function start() {
  const view = render(panel());
  fireEvent.change(screen.getByLabelText('Message'), { target: { value: 'Write it' } });
  fireEvent.click(screen.getByRole('button', { name: /send/i }));
  await says({ type: 'thread_id', thread_id: 'thread-1' });
  return view;
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.useFakeTimers();
  agentRuns((onEvent) => {
    follow = onEvent;
    return new AbortController();
  });
});
afterEach(() => { vi.useRealTimers(); });

describe('while the agent works', () => {
  it('one line says what it does now, without a chip for each tool', async () => {
    await start();
    expect(line()).toHaveTextContent('Thinking…');
    pass(1000);
    await says(status('Searching the news'), tool, tool, tool);
    expect(line()).toHaveTextContent(/^Searching the news$/);
    expect(line()).toHaveAttribute('role', 'status');
    expect(screen.queryByText('web_search')).not.toBeInTheDocument();
    pass(64_000);
    expect(screen.getByText('1:05')).toBeInTheDocument();
  });

  it('stays below a text that has come already', async () => {
    await start();
    pass(1000);
    await says({ type: 'chunk', content: 'First part.' }, status('Reading web pages'));
    expect(screen.getByText('First part.').compareDocumentPosition(line())).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
  });

  it('shows the plan in short, and whole on request', async () => {
    await start();
    await says(plan('done', 'failed', 'active', 'pending'));
    expect(screen.getByText('Step 3 of 4')).toBeInTheDocument();
    expect(rows()).toEqual(['1 step done', '1 step failed', 'Step no. 3', '1 step left']);
    fireEvent.click(screen.getByRole('button', { name: 'Show all steps' }));
    expect(rows()).toHaveLength(4);
    expect(rows()[1]).toBe('Step no. 2 (failed)');
  });

  it('a file that is read is named once, in the same line', async () => {
    await start();
    pass(1000);
    await says({ type: 'doc_progress', filename: 'a.pdf' });
    expect(line()).toHaveTextContent(/^Reading a\.pdf\.\.\.$/);
    pass(1000);
    await says(status('Searching the news'));
    expect(line()).toHaveTextContent('Searching the news');
  });

  it.each([
    ['their place in the message, also with the same name', [[0, 'a.jpg'], [1, 'a.jpg'], [2, 'c.jpg']]],
    ['their names, from an older server', [[undefined, 'a.jpg'], [undefined, 'b.jpg'], [undefined, 'c.jpg']]],
  ])('counts the files that are read at the same time by %s', async (_how, files) => {
    const event = (type: string, n: number) => ({ type, index: files[n][0], filename: files[n][1] });
    await start();
    pass(1000);
    await says(...[0, 1, 2].map((n) => event('doc_progress', n)));
    expect(line()).toHaveTextContent(/^Reading 3 files\.\.\.$/);
    pass(1000);
    await says(event('doc_done', 1));
    expect(line()).toHaveTextContent(/^Reading 2 files\.\.\.$/);
    pass(1000);
    await says(event('doc_done', 0));
    expect(line()).toHaveTextContent(/^Reading c\.jpg\.\.\.$/);
    pass(1000);
    await says(event('doc_done', 2));
    expect(line()).toHaveTextContent('Thinking…');
  });

  it('a new message begins without the files of the one before', async () => {
    const reading = (index: number) => ({ type: 'doc_progress', index, filename: `${index}.jpg` });
    await start();
    await says(reading(0), reading(1), { type: 'error', message: 'No.' });
    expect(screen.queryByTestId('run-status')).not.toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('Message'), { target: { value: 'Again' } });
    fireEvent.click(screen.getByRole('button', { name: /send/i }));
    expect(line()).toHaveTextContent('Thinking…');
    pass(1000);
    await says(reading(2));
    expect(line()).toHaveTextContent(/^Reading 2\.jpg\.\.\.$/);
  });

  it('keeps the reasoning closed until it is asked for', async () => {
    await start();
    await says({ type: 'thinking', content: 'Let me see.' });
    const button = screen.getByRole('button', { name: 'Agent Reasoning' });
    expect(button).toHaveAttribute('aria-expanded', 'false');
    expect(screen.queryByText('Let me see.')).not.toBeInTheDocument();
    fireEvent.click(button);
    expect(screen.getByText('Let me see.')).toBeInTheDocument();
  });

  it.each([{ type: 'status' }, { type: 'status', label: {} }, { type: 'plan_progress', steps: [null, 3] }, { type: 'new_one' }])(
    'is not changed by %j', async (event) => {
      await start();
      pass(1000);
      await says(event);
      expect(line()).toHaveTextContent('Thinking…');
      expect(screen.queryByRole('listitem')).not.toBeInTheDocument();
    },
  );
});

describe('a server that does not say what the agent does', () => {
  it('still names the tools, and shows only the text once that comes', async () => {
    await start();
    await says(tool);
    expect(line()).toHaveTextContent('Thinking…');
    expect(screen.getByText('web_search')).toBeInTheDocument();
    await says({ type: 'chunk', content: 'Hello' });
    expect(screen.queryByTestId('run-status')).not.toBeInTheDocument();
  });
});

describe('when the answer comes', () => {
  it('all of it is one line at the answer, and the next run begins at zero', async () => {
    await start();
    await says(status('Searching the news'), tool, tool, plan('done', 'active'));
    pass(65_000);
    await says({ type: 'done', response: 'Memo.', run_summary: '2 steps · 2 tools · 1:05' });
    expect(screen.getByText('2 steps · 2 tools · 1:05')).toBeInTheDocument();
    expect(screen.queryByTestId('run-status')).not.toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('Message'), { target: { value: 'More' } });
    fireEvent.click(screen.getByRole('button', { name: /send/i }));
    expect(line()).toHaveTextContent('Thinking…');
    expect(screen.queryByRole('listitem')).not.toBeInTheDocument();
    pass(5000);
    await says({ type: 'done', response: 'Quick.' });
    expect(screen.getByText('Quick.')).toBeInTheDocument();
    expect(screen.queryByText(/0:05/)).not.toBeInTheDocument();
  });
});

it('a hidden panel goes on without announcing anything, and is right on return', async () => {
  const { rerender } = await start();
  pass(1000);
  rerender(panel(false));
  expect(screen.queryByRole('status')).not.toBeInTheDocument();
  await says(status('Reading web pages'), plan('done', 'active'));
  pass(1000);
  expect(screen.queryByRole('status')).not.toBeInTheDocument();
  rerender(panel(true));
  expect(line()).toHaveAttribute('role', 'status');
  expect(line()).toHaveTextContent('Reading web pages');
  expect(screen.getByText('Step 2 of 2')).toBeInTheDocument();
});

it('a run that goes on after the answer of a reviewer has its own status, plan and time', async () => {
  await start();
  await says(status('Searching the news'), tool, plan('active', 'pending'));
  await says({ type: 'interrupt', ...guardEvent({ to: 'board' }), notification_channel: 'approvals_page', resume_run_id: 'run-after' });
  expect(screen.queryByTestId('run-status')).not.toBeInTheDocument();
  pass(3_600_000);
  await send(() => follow, status('Sending the memo'), tool, plan('done', 'active'));
  expect(line()).toHaveTextContent('Sending the memo');
  expect(screen.getByText('Step 2 of 2')).toBeInTheDocument();
  pass(9000);
  await send(() => follow, { type: 'done', response: 'Sent.', run_summary: '2 steps · 1 tool · 0:09' });
  expect(screen.getByText('2 steps · 1 tool · 0:09')).toBeInTheDocument();
});
