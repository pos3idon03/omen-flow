import React from 'react';
import { render, screen, fireEvent } from '@testing-library/react';
import '@testing-library/jest-dom';
import { describe, expect, it, vi, beforeEach } from 'vitest';
import DeepAgentInput from '../components/deepAgent/DeepAgentInput';

const mockSendMessage = vi.fn();
let mockRunning = false;

vi.mock('../stores/deepAgentStore', () => ({
  useDeepAgentStore: (sel: (s: Record<string, unknown>) => unknown) =>
    sel({
      running: mockRunning,
      sendMessage: mockSendMessage,
    }),
}));

describe('DeepAgentInput', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockRunning = false;
  });

  it('renders the input with placeholder text', () => {
    render(<DeepAgentInput />);
    expect(
      screen.getByPlaceholderText(/Ask anything/),
    ).toBeInTheDocument();
  });

  it('renders the Deep Agent label', () => {
    render(<DeepAgentInput />);
    expect(screen.getByText(/Deep Agent/)).toBeInTheDocument();
  });

  it('does not show send button when input is empty', () => {
    render(<DeepAgentInput />);
    expect(screen.queryByRole('button')).not.toBeInTheDocument();
  });

  it('shows send button when text is entered', () => {
    render(<DeepAgentInput />);
    const textarea = screen.getByPlaceholderText(/Ask anything/);
    fireEvent.change(textarea, { target: { value: 'Hello' } });
    expect(screen.getByRole('button')).toBeInTheDocument();
  });

  it('calls sendMessage on button click', () => {
    render(<DeepAgentInput />);
    const textarea = screen.getByPlaceholderText(/Ask anything/);
    fireEvent.change(textarea, { target: { value: 'Test message' } });
    fireEvent.click(screen.getByRole('button'));
    expect(mockSendMessage).toHaveBeenCalledWith('Test message');
  });

  it('calls sendMessage on Enter key', () => {
    render(<DeepAgentInput />);
    const textarea = screen.getByPlaceholderText(/Ask anything/);
    fireEvent.change(textarea, { target: { value: 'Enter test' } });
    fireEvent.keyDown(textarea, { key: 'Enter', shiftKey: false });
    expect(mockSendMessage).toHaveBeenCalledWith('Enter test');
  });

  it('does not send on Shift+Enter', () => {
    render(<DeepAgentInput />);
    const textarea = screen.getByPlaceholderText(/Ask anything/);
    fireEvent.change(textarea, { target: { value: 'Newline' } });
    fireEvent.keyDown(textarea, { key: 'Enter', shiftKey: true });
    expect(mockSendMessage).not.toHaveBeenCalled();
  });

  it('disables textarea when running', () => {
    mockRunning = true;
    render(<DeepAgentInput />);
    const textarea = screen.getByPlaceholderText(/Ask anything/);
    expect(textarea).toBeDisabled();
  });

  it('clears input after sending', () => {
    render(<DeepAgentInput />);
    const textarea = screen.getByPlaceholderText(/Ask anything/) as HTMLTextAreaElement;
    fireEvent.change(textarea, { target: { value: 'Clear me' } });
    fireEvent.click(screen.getByRole('button'));
    expect(textarea.value).toBe('');
  });
});
