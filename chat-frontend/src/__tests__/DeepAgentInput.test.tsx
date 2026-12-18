import React from 'react';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import '@testing-library/jest-dom';
import { describe, expect, it, vi, beforeEach } from 'vitest';
import DeepAgentInput from '../components/deepAgent/DeepAgentInput';
import { uploadAttachment } from '../api/chat';

const mockSendMessage = vi.fn();
let mockRunning = false;
let mockPlanStatus = 'idle';

vi.mock('../stores/deepAgentStore', () => ({
  useDeepAgentStore: (sel: (s: Record<string, unknown>) => unknown) =>
    sel({
      running: mockRunning,
      planStatus: mockPlanStatus,
      sendMessage: mockSendMessage,
    }),
}));
vi.mock('../api/chat', () => ({ uploadAttachment: vi.fn() }));

const FILE = { file_url: 'u', file_type: 'pdf', mime_type: 'application/pdf', original_name: 'doc.pdf', storage_path: 'p' };
const box = () => screen.getByPlaceholderText(/Ask anything/) as HTMLTextAreaElement;
const send = () => screen.getByRole('button', { name: 'Send' });
const attach = (name = 'doc.pdf') => {
  const input = document.querySelector('input[type="file"]') as HTMLInputElement;
  fireEvent.change(input, { target: { files: [new File(['x'], name, { type: 'application/pdf' })] } });
};

describe('DeepAgentInput', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockRunning = false;
    mockPlanStatus = 'idle';
  });

  it('renders the input with placeholder text', () => {
    render(<DeepAgentInput />);
    expect(box()).toBeInTheDocument();
  });

  it('renders the Complex tasks label', () => {
    render(<DeepAgentInput />);
    expect(screen.getByText(/^Complex tasks/)).toBeInTheDocument();
  });

  it('does not show send button when input is empty', () => {
    render(<DeepAgentInput />);
    expect(screen.queryByRole('button', { name: 'Send' })).not.toBeInTheDocument();
  });

  it('shows send button when text is entered', () => {
    render(<DeepAgentInput />);
    fireEvent.change(box(), { target: { value: 'Hello' } });
    expect(send()).toBeInTheDocument();
  });

  it('calls sendMessage on button click', () => {
    render(<DeepAgentInput />);
    fireEvent.change(box(), { target: { value: 'Test message' } });
    fireEvent.click(send());
    expect(mockSendMessage).toHaveBeenCalledWith('Test message', { attachments: [] });
  });

  it('calls sendMessage on Enter key', () => {
    render(<DeepAgentInput />);
    fireEvent.change(box(), { target: { value: 'Enter test' } });
    fireEvent.keyDown(box(), { key: 'Enter', shiftKey: false });
    expect(mockSendMessage).toHaveBeenCalledWith('Enter test', { attachments: [] });
  });

  it('does not send on Shift+Enter', () => {
    render(<DeepAgentInput />);
    fireEvent.change(box(), { target: { value: 'Newline' } });
    fireEvent.keyDown(box(), { key: 'Enter', shiftKey: true });
    expect(mockSendMessage).not.toHaveBeenCalled();
  });

  it('disables textarea when running', () => {
    mockRunning = true;
    render(<DeepAgentInput />);
    expect(box()).toBeDisabled();
  });

  it('clears input after sending', () => {
    render(<DeepAgentInput />);
    fireEvent.change(box(), { target: { value: 'Clear me' } });
    fireEvent.click(send());
    expect(box().value).toBe('');
  });

  it('sends an attached file with the text, then clears both', async () => {
    vi.mocked(uploadAttachment).mockResolvedValue({ attachment: FILE } as never);
    render(<DeepAgentInput />);
    attach();
    fireEvent.change(box(), { target: { value: 'Sum it up' } });
    await waitFor(() => expect(send()).toBeEnabled());
    fireEvent.click(send());
    expect(mockSendMessage).toHaveBeenCalledWith('Sum it up', { attachments: [FILE] });
    expect(box().value).toBe('');
    expect(screen.queryByText('doc.pdf')).not.toBeInTheDocument();
  });

  it('does not send while a file is uploading', () => {
    vi.mocked(uploadAttachment).mockReturnValue(new Promise(() => {}));
    render(<DeepAgentInput />);
    attach();
    fireEvent.change(box(), { target: { value: 'Sum it up' } });
    expect(send()).toBeDisabled();
    fireEvent.keyDown(box(), { key: 'Enter' });
    expect(mockSendMessage).not.toHaveBeenCalled();
  });

  it('does not send with a file that was not attached, until it is removed', async () => {
    vi.mocked(uploadAttachment).mockRejectedValue(new Error('Too big.'));
    render(<DeepAgentInput />);
    attach();
    fireEvent.change(box(), { target: { value: 'Sum it up' } });
    expect(await screen.findByRole('alert')).toHaveTextContent('doc.pdf was not attached. Too big.');
    expect(send()).toBeDisabled();
    fireEvent.click(screen.getByRole('button', { name: 'Remove doc.pdf' }));
    expect(send()).toBeEnabled();
  });

  it.each([['a new task', false], ['a follow-up', true]])('sends a file alone in %s, asking to do what it says', async (_, followUp) => {
    vi.mocked(uploadAttachment).mockResolvedValue({ attachment: FILE } as never);
    render(<DeepAgentInput followUp={followUp} />);
    attach('voice.webm');
    await waitFor(() => expect(send()).toBeEnabled());
    fireEvent.click(send());
    expect(mockSendMessage).toHaveBeenCalledWith('Do what the attached files ask.', { attachments: [FILE] });
  });

  it('takes no files for an answer to a step', () => {
    mockPlanStatus = 'awaiting_step_clarification';
    render(<DeepAgentInput followUp />);
    expect(document.querySelector('input[type="file"]')).toBeNull();
    expect(screen.getByPlaceholderText(/Provide the requested information/)).toBeInTheDocument();
  });

  it('removes the files and says so when a step starts to ask for an answer', async () => {
    vi.mocked(uploadAttachment).mockResolvedValue({ attachment: FILE } as never);
    const { rerender } = render(<DeepAgentInput followUp />);
    attach();
    expect(await screen.findByText('doc.pdf')).toBeInTheDocument();

    mockPlanStatus = 'awaiting_step_clarification';
    rerender(<DeepAgentInput followUp />);
    expect(screen.queryByText('doc.pdf')).not.toBeInTheDocument();
    expect(screen.getByRole('status')).toHaveTextContent('This step takes a written answer, so the attached files were removed.');

    fireEvent.change(screen.getByRole('textbox'), { target: { value: 'Athens' } });
    fireEvent.click(send());
    expect(mockSendMessage).toHaveBeenCalledWith('Athens', { attachments: [] });
  });

  it('shows no introduction in a follow-up', () => {
    render(<DeepAgentInput followUp />);
    expect(screen.queryByText(/^Complex tasks/)).not.toBeInTheDocument();
    expect(screen.getByPlaceholderText('Ask a follow-up or start a new task...')).toBeInTheDocument();
  });
});
