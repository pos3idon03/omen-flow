import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { streamNodeTest, type NodeTestEvent } from '../api/nodes';
import NodeTestPanel from '../components/modals/NodeTestPanel';

vi.mock('../api/execution', () => ({
  uploadAttachment: vi.fn(),
}));

vi.mock('../api/nodes', () => ({
  streamNodeTest: vi.fn(() => new AbortController()),
}));

describe('NodeTestPanel', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('renders the input, attach button, and send button', () => {
    render(<NodeTestPanel nodeId="n1" workflowId="w1" />);

    expect(screen.getByPlaceholderText('Type a test message...')).toBeInTheDocument();
    expect(screen.getByTitle('Attach file')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /send/i })).toBeInTheDocument();
  });

  it('disables send when message is empty', () => {
    render(<NodeTestPanel nodeId="n1" workflowId="w1" />);

    const sendBtn = screen.getByRole('button', { name: /send/i });
    expect(sendBtn).toBeDisabled();
  });

  it('enables send when message is typed', async () => {
    const user = userEvent.setup();
    render(<NodeTestPanel nodeId="n1" workflowId="w1" />);

    const input = screen.getByPlaceholderText('Type a test message...');
    await user.type(input, 'Hello agent');

    const sendBtn = screen.getByRole('button', { name: /send/i });
    expect(sendBtn).toBeEnabled();
  });

  it('calls streamNodeTest on send', async () => {
    const { streamNodeTest } = await import('../api/nodes');
    const user = userEvent.setup();
    render(<NodeTestPanel nodeId="n1" workflowId="w1" />);

    const input = screen.getByPlaceholderText('Type a test message...');
    await user.type(input, 'Test query');

    const sendBtn = screen.getByRole('button', { name: /send/i });
    await user.click(sendBtn);

    expect(streamNodeTest).toHaveBeenCalledWith(
      'w1',
      'n1',
      'Test query',
      [],
      expect.any(Function),
      expect.any(Function),
      expect.any(Function),
    );
  });

  it('does not show half an answer as the whole one', async () => {
    Element.prototype.scrollTo ??= () => {};
    const user = userEvent.setup();
    render(<NodeTestPanel nodeId="n1" workflowId="w1" />);
    const send = async (...events: NodeTestEvent[]) => {
      vi.mocked(streamNodeTest).mockImplementationOnce((_w, _n, _m, _a, onEvent, _onError, onDone) => {
        events.forEach(onEvent);
        onDone();
        return new AbortController();
      });
      await user.type(screen.getByPlaceholderText('Type a test message...'), 'Hi');
      await user.click(screen.getByRole('button', { name: /send/i }));
    };
    await send({ type: 'chunk', content: 'Half an' });
    expect(screen.getByText(/The connection ended before/)).toBeInTheDocument();
    await send({ type: 'chunk', content: 'Whole' }, { type: 'done' });
    expect(screen.queryByText(/The connection ended before/)).not.toBeInTheDocument();
  });

  it('shows for how long the step works, because some take minutes', async () => {
    const user = userEvent.setup();
    render(<NodeTestPanel nodeId="n1" workflowId="w1" />);
    await user.type(screen.getByPlaceholderText('Type a test message...'), 'Hi');
    const now = vi.spyOn(Date, 'now').mockReturnValue(1_000);
    await user.click(screen.getByRole('button', { name: /send/i }));
    now.mockReturnValue(126_000);
    expect(screen.getByText('Reasoning...')).toBeInTheDocument();
    expect(await screen.findByText('2:05', undefined, { timeout: 2000 })).toBeInTheDocument();
    now.mockRestore();
  });

  it('shows placeholder text before any interaction', () => {
    render(<NodeTestPanel nodeId="n1" workflowId="w1" />);

    expect(screen.getByText('Response will appear here...')).toBeInTheDocument();
  });

  it('offers text files too', () => {
    render(<NodeTestPanel nodeId="n1" workflowId="w1" />);
    const offered = document.querySelector<HTMLInputElement>('input[type=file]')!.accept.split(',');
    expect(offered).toEqual(expect.arrayContaining(['.pdf', '.docx', '.txt', '.md', '.csv', '.html', '.htm']));
  });

  it('shows description text', () => {
    render(<NodeTestPanel nodeId="n1" workflowId="w1" />);

    expect(
      screen.getByText(/Send a test query to this agent/),
    ).toBeInTheDocument();
  });
});
