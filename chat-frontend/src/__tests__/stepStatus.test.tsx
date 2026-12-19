import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import type { DeepAgentSSEEvent } from '../api/deepAgent';
import DeepAgentChat from '../components/deepAgent/DeepAgentChat';
import { useDeepAgentStore } from '../stores/deepAgentStore';
import { happens, restart } from './planServer';

// While a step of a plan works, the page says which one, who works on it and what happens now.

vi.mock('../api/deepAgent', async () => (await import('./planServer')).planApi);
vi.mock('../api/approvals', () => ({ listApprovals: vi.fn().mockResolvedValue({ to_give: [], to_receive: [], done: [] }) }));

const s = () => useDeepAgentStore.getState();
const step = (step_number: number, agent_name: string, description: string) =>
  ({ step_number, agent_id: `a${step_number}`, agent_name, description, expected_input: '' });
const STEPS = [step(1, 'Writer', 'Collect the offers'), step(2, 'Research Analyst', 'Compare the three suppliers')];
const starts = (n: number) =>
  happens({ type: 'step_start', step: n, agent_name: STEPS[n - 1].agent_name, description: STEPS[n - 1].description });
const says = (label: string, n: number) => happens({ type: 'status', label, step: n });
const block = () => screen.queryByTestId('step-status');
/** A label stays for a second, so that it does not flicker. */
const shows = (label: string) => vi.waitFor(() => expect(screen.getByTestId('run-status')).toHaveTextContent(label), 3_000);

async function reload() {
  act(() => useDeepAgentStore.setState(useDeepAgentStore.getInitialState(), true));
  await act(() => s().loadConversation('A'));
}

beforeEach(async () => {
  restart();
  Element.prototype.scrollIntoView = vi.fn();
  useDeepAgentStore.setState(useDeepAgentStore.getInitialState(), true);
  render(<MemoryRouter><DeepAgentChat /></MemoryRouter>);
  await act(async () => { await s().sendMessage('Compare'); });
  await happens({ type: 'plan', plan: { reasoning: 'r', steps: STEPS } });
  await act(() => s().approvePlan());
});

describe('a step at work', () => {
  it('says which one it is, of whom, what it is for and what happens now', async () => {
    await starts(2);
    expect(block()).toHaveTextContent('Step 2 of 2 · Research Analyst');
    expect(block()).toHaveTextContent('Compare the three suppliers');
    expect(within(block()!).getByRole('status')).toHaveTextContent(/^Thinking$/);
    await says('Reading web pages', 2);
    await shows('Reading web pages');
    await says('Writing the answer', 2);
    await shows('Writing the answer');
    expect(within(block()!).getAllByRole('status')).toHaveLength(1);
  });

  it('shows all of what it is for when asked', async () => {
    await starts(2);
    const text = screen.getByRole('button', { name: 'Compare the three suppliers' });
    expect(text).toHaveAttribute('aria-expanded', 'false');
    await userEvent.click(text);
    expect(text).toHaveAttribute('aria-expanded', 'true');
  });

  it('does not say of how many when that is not known', async () => {
    act(() => useDeepAgentStore.setState({ currentPlan: null }));
    await starts(2);
    expect(block()).toHaveTextContent('Step 2 · Research Analyst');
  });

  it('shows nothing of the step before it, also when that comes late', async () => {
    await starts(1);
    await says('Reading web pages', 1);
    await shows('Reading web pages');
    await happens({ type: 'step_done', step: 1, result: 'Three offers.' });
    expect(block()).not.toBeInTheDocument();
    await starts(2);
    await says('Searching', 1);
    expect(s().activeStep).toMatchObject({ step: 2, label: 'Thinking' });
    expect(screen.getByTestId('run-status')).toHaveTextContent(/^Thinking$/);
  });

  it('is the same after a reload', async () => {
    await starts(1);
    await happens({ type: 'step_done', step: 1, result: 'Three offers.' });
    await starts(2);
    await says('Reading web pages', 2);
    await reload();
    expect(block()).toHaveTextContent('Step 2 of 2 · Research Analyst');
    expect(block()).toHaveTextContent('Compare the three suppliers');
    await shows('Reading web pages');
  });
});

it.each<[string, DeepAgentSSEEvent]>([
  ['waits for a reviewer', { type: 'step_clarification', step: 2, waits_for_reviewer: { agent_id: 'a2', thread_id: 't' } }],
  ['asks the person', { type: 'step_clarification', step: 2, message: 'Which city?', questions: [] }],
  ['failed', { type: 'step_error', step: 2, content: 'No.' }],
  ['paused the plan', { type: 'execution_paused', paused_at_step: 2 }],
  ['was the last one', { type: 'done', summary: 'All done.' }],
  ['was stopped', { type: 'terminated', message: 'Stopped.' }],
  ['ended the plan with an error', { type: 'error', content: 'No model.' }],
])('a step that %s is not at work any more', async (_what, event) => {
  await starts(2);
  await says('Reading web pages', 2);
  await happens(event);
  expect(block()).not.toBeInTheDocument();
  expect(s().activeStep).toBeNull();
});
