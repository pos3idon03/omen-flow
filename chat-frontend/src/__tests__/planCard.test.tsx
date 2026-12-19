import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import DeepAgentChat from '../components/deepAgent/DeepAgentChat';
import PlanCard from '../components/deepAgent/PlanCard';
import { useDeepAgentStore } from '../stores/deepAgentStore';

const PLAN = { reasoning: 'Search first', steps: [{ step_number: 1, agent_id: 'a1', agent_name: 'Writer', description: 'd', expected_input: '' }] };
const rejectPlan = vi.fn();
const button = (name: string) => screen.getByRole('button', { name });

beforeEach(() => {
  vi.clearAllMocks();
  Element.prototype.scrollIntoView = vi.fn();
  useDeepAgentStore.setState({ ...useDeepAgentStore.getInitialState(), planStatus: 'awaiting_approval', rejectPlan }, true);
});

describe('the box for changes', () => {
  async function open() {
    render(<PlanCard plan={PLAN} isNewest />);
    const user = userEvent.setup();
    expect(button('Request Changes')).toHaveAttribute('aria-expanded', 'false');
    await user.click(button('Request Changes'));
    expect(button('Request Changes')).toHaveAttribute('aria-expanded', 'true');
    return { user, box: screen.getByRole('textbox', { name: 'What should be changed?' }) };
  }

  it('is closed by its X, which sends nothing and keeps the text', async () => {
    const { user, box } = await open();
    expect(box).toHaveFocus();
    await user.type(box, 'Shorter');
    await user.click(button('Close'));
    expect(rejectPlan).not.toHaveBeenCalled();
    expect(screen.queryByRole('textbox')).not.toBeInTheDocument();
    expect(button('Request Changes')).toHaveFocus();
    await user.click(button('Request Changes'));
    expect(screen.getByRole('textbox')).toHaveValue('Shorter');
  });

  it('sends the text with a button that says so', async () => {
    const { user, box } = await open();
    expect(button('Send changes')).toBeDisabled();
    await user.type(box, ' Shorter ');
    await user.click(button('Send changes'));
    expect(rejectPlan).toHaveBeenCalledWith('Shorter');
  });
});

it('a plan says whether it is open', async () => {
  render(<PlanCard plan={PLAN} isNewest />);
  const header = screen.getByRole('button', { name: /Execution Plan/ });
  expect(header).toHaveAttribute('aria-expanded', 'true');
  await userEvent.click(header);
  expect(header).toHaveAttribute('aria-expanded', 'false');
  expect(screen.queryByText('Search first')).not.toBeInTheDocument();
});

it('the full output of a step says whether it is open', async () => {
  useDeepAgentStore.setState({ messages: [{
    id: 'm', role: 'assistant', content: 'Short', messageType: 'step_result', rawOutput: 'Long', timestamp: '', metadata: { step: 1 },
  }] });
  render(<MemoryRouter><DeepAgentChat /></MemoryRouter>);
  await userEvent.click(screen.getByRole('button', { name: 'Show full output' }));
  expect(button('Hide full output')).toHaveAttribute('aria-expanded', 'true');
});

it('a page without a plan has a box to ask for one', () => {
  useDeepAgentStore.setState({ planStatus: 'idle' });
  const { unmount } = render(<MemoryRouter><DeepAgentChat /></MemoryRouter>);
  expect(screen.getByRole('textbox', { name: 'Message' })).toBeInTheDocument();
  unmount();
  useDeepAgentStore.setState({ conversationId: 'A', running: true }); // it is being loaded
  render(<MemoryRouter><DeepAgentChat /></MemoryRouter>);
  expect(screen.queryByRole('textbox')).not.toBeInTheDocument();
});
