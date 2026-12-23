import React from 'react';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import '@testing-library/jest-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import ChatInput from '../ChatInput';

const mockSendMessage = vi.fn();

vi.mock('../../../stores/chatStore', () => ({
  useChatStore: (sel: (s: Record<string, unknown>) => unknown) =>
    sel({
      running: false,
      uploading: false,
      sendMessage: mockSendMessage,
      stopExecution: vi.fn(),
      stopping: new Set(),
    }),
}));

const mockUploadAttachment = vi.fn();

vi.mock('../../../api/chat', () => ({
  uploadAttachment: (...args: unknown[]) => mockUploadAttachment(...args),
}));

describe('ChatInput', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockUploadAttachment.mockResolvedValue({
      attachment: {
        file_url: 'https://storage.test/signed/doc.pdf',
        file_type: 'pdf',
        mime_type: 'application/pdf',
        original_name: 'doc.pdf',
        storage_path: 'pdf/abc_doc.pdf',
      },
    });
  });

  it('renders an Attach pill button', () => {
    render(<ChatInput />);
    expect(screen.getByRole('button', { name: /attach/i })).toBeInTheDocument();
  });

  it('renders Attach on the left and Record on the right of the textarea', () => {
    render(<ChatInput />);
    const buttons = screen.getAllByRole('button');
    const attachIdx = buttons.findIndex((b) => b.textContent?.match(/attach/i));
    const recordIdx = buttons.findIndex((b) => b.textContent?.match(/record/i));
    expect(attachIdx).toBeGreaterThanOrEqual(0);
    expect(recordIdx).toBeGreaterThan(attachIdx);
  });

  it('hides the Send button when no text or files are present', () => {
    render(<ChatInput />);
    const buttons = screen.getAllByRole('button');
    const sendBtn = buttons.find((b) => b.querySelector('.lucide-send'));
    expect(sendBtn).toBeUndefined();
  });

  it('opens file picker when Attach button is clicked', () => {
    render(<ChatInput />);
    const fileInput = document.querySelector('input[type="file"]') as HTMLInputElement;
    const clickSpy = vi.spyOn(fileInput, 'click');
    fireEvent.click(screen.getByRole('button', { name: /attach/i }));
    expect(clickSpy).toHaveBeenCalled();
  });

  it('allows sending with attachment and message text (no separate description needed)', async () => {
    render(<ChatInput />);

    const fileInput = document.querySelector('input[type="file"]') as HTMLInputElement;
    const pdfFile = new File(['%PDF-1.4'], 'doc.pdf', { type: 'application/pdf' });

    await act(async () => {
      fireEvent.change(fileInput, { target: { files: [pdfFile] } });
    });

    await waitFor(() => expect(mockUploadAttachment).toHaveBeenCalled());

    expect(screen.queryByText('What do these attachments include?')).not.toBeInTheDocument();

    const messageInput = screen.getByPlaceholderText('Type a message...');
    fireEvent.change(messageInput, { target: { value: 'Please read this PDF' } });
    fireEvent.keyDown(messageInput, { key: 'Enter', code: 'Enter' });
    expect(mockSendMessage).toHaveBeenCalled();
  });

  it('allows sending attachment-only without message text', async () => {
    render(<ChatInput />);

    const fileInput = document.querySelector('input[type="file"]') as HTMLInputElement;
    const png = new File(['x'], 'x.png', { type: 'image/png' });

    mockUploadAttachment.mockResolvedValue({
      attachment: {
        file_url: 'https://storage.test/signed/x.png',
        file_type: 'image',
        mime_type: 'image/png',
        original_name: 'x.png',
        storage_path: 'image/abc_x.png',
      },
    });

    await act(async () => {
      fireEvent.change(fileInput, { target: { files: [png] } });
    });

    await waitFor(() => expect(mockUploadAttachment).toHaveBeenCalled());

    expect(screen.queryByText('What do these attachments include?')).not.toBeInTheDocument();

    const buttons = screen.getAllByRole('button');
    const sendBtn = buttons.find((b) => b.querySelector('.lucide-send'));
    expect(sendBtn).toBeTruthy();
    fireEvent.click(sendBtn!);
    expect(mockSendMessage).toHaveBeenCalled();
  });

  it('renders inside a floating card with shadow', () => {
    const { container } = render(<ChatInput />);
    const card = container.querySelector('.rounded-lg.shadow-card');
    expect(card).toBeInTheDocument();
  });

  it('places Attach on the left and Record on the right in the action bar below the textarea', () => {
    const { container } = render(<ChatInput />);
    const actionBar = container.querySelector('.flex.items-center.justify-between');
    expect(actionBar).toBeTruthy();
    const children = Array.from(actionBar!.children);
    expect(children[0]?.textContent).toMatch(/attach/i);
    expect(children[children.length - 1]?.textContent).toMatch(/record/i);
  });

  it('sends pre-uploaded attachments without duplicating text as documentContext', async () => {
    render(<ChatInput />);

    const fileInput = document.querySelector('input[type="file"]') as HTMLInputElement;
    const pdfFile = new File(['%PDF-1.4'], 'doc.pdf', { type: 'application/pdf' });

    await act(async () => {
      fireEvent.change(fileInput, { target: { files: [pdfFile] } });
    });

    await waitFor(() => expect(mockUploadAttachment).toHaveBeenCalled());

    fireEvent.change(screen.getByPlaceholderText('Type a message...'), {
      target: { value: 'Please process this invoice' },
    });

    const buttons = screen.getAllByRole('button');
    const sendBtn = buttons.find((b) => b.querySelector('.lucide-send'));
    expect(sendBtn).toBeTruthy();
    fireEvent.click(sendBtn!);

    expect(mockSendMessage).toHaveBeenCalledWith(
      'Please process this invoice',
      undefined,
      expect.objectContaining({
        preUploadedAttachments: [
          expect.objectContaining({
            file_url: 'https://storage.test/signed/doc.pdf',
            original_name: 'doc.pdf',
          }),
        ],
      }),
    );

    const opts = mockSendMessage.mock.calls[0][2];
    expect(opts.documentContext).toBeUndefined();
  });
});
