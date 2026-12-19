import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import ChatView from '../components/chat/ChatView';
import { useChatStore } from '../stores/chatStore';
import { contents, CONVERSATION, emptyPage } from './chatPage';
import { forget, history, records } from './chatServer';

vi.mock('../api/history', async () => (await import('./chatServer')).history);
vi.mock('../api/approvals', () => ({ listApprovals: vi.fn().mockResolvedValue({ to_give: [], to_receive: [], done: [] }) }));

const s = () => useChatStore.getState();
const row = (id: string, chat_id = 'c1') => records.push({
  id, chat_id, query: 'Write it', response: 'The memo.', order_number: 1, workflow_name: null, message_type: 'exchange', created_at: 'x',
});
const open = (id = 'c1') => act(() => s().switchConversation(id));

beforeEach(() => {
  vi.clearAllMocks();
  forget();
  emptyPage();
  Element.prototype.scrollIntoView = vi.fn();
  useChatStore.setState({ conversations: [CONVERSATION, { ...CONVERSATION, id: 'c2' }] });
  render(<MemoryRouter><ChatView /></MemoryRouter>);
});

describe('the history of a conversation', () => {
  it('that cannot be loaded says so, and can be asked for again', async () => {
    row('r1');
    history.fetchMessages.mockRejectedValueOnce(new Error('Network Error'));
    await open();
    expect(screen.getByRole('alert')).toHaveTextContent('This conversation could not be loaded. Network Error');
    expect(screen.queryByRole('status')).not.toBeInTheDocument();
    // What was asked last is not known, so nothing can be sent.
    expect(screen.queryByRole('textbox')).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: 'Try again' }));
    expect(contents()).toEqual(['user: Write it', 'assistant: The memo.']);
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(screen.getByRole('textbox')).toBeInTheDocument();
  });

  it('keeps its error when another one is loaded behind it', async () => {
    row('r2', 'c2');
    history.fetchMessages.mockRejectedValueOnce(new Error('Network Error'));
    await open();
    await open('c2');
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    history.fetchMessages.mockRejectedValueOnce(new Error('Network Error'));
    await open();
    expect(screen.getByRole('alert')).toBeInTheDocument();
  });

  it('that is empty shows the message box, not a spinner', async () => {
    await open();
    expect(screen.queryByRole('status')).not.toBeInTheDocument();
    expect(screen.getByRole('textbox')).toBeEnabled();
  });

  it('says that it is loading', async () => {
    let reply!: (value: { messages: never[]; has_more: boolean }) => void;
    history.fetchMessages.mockReturnValueOnce(new Promise((r) => { reply = r; }));
    act(() => void s().switchConversation('c1'));
    expect(screen.getByRole('status')).toHaveTextContent('Loading the conversation');
    await act(async () => reply({ messages: [], has_more: false }));
    expect(screen.queryByRole('status')).not.toBeInTheDocument();
  });

  it('that is loaded again adds nothing twice to what came meanwhile', async () => {
    row('r1');
    history.fetchMessages.mockRejectedValueOnce(new Error('Network Error'));
    await open();
    act(() => useChatStore.setState({
      conversations: s().conversations.map((c) => ({ ...c, messages: [{ id: 'msg-1', role: 'assistant', content: 'The memo.', timestamp: 'x', recordId: 'r1' }] })),
    }));
    expect(screen.getByText('The memo.')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }));
    expect(contents()).toEqual(['user: Write it', 'assistant: The memo.']);
  });
});
