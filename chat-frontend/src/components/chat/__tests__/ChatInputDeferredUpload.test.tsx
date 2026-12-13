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

describe('ChatInput deferred upload', () => {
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

  it('calls uploadAttachment immediately when a file is added', async () => {
    render(<ChatInput />);

    const fileInput = document.querySelector('input[type="file"]') as HTMLInputElement;
    const pdfFile = new File(['%PDF-1.4'], 'doc.pdf', { type: 'application/pdf' });

    await act(async () => {
      fireEvent.change(fileInput, { target: { files: [pdfFile] } });
    });

    await waitFor(() => {
      expect(mockUploadAttachment).toHaveBeenCalledTimes(1);
      expect(mockUploadAttachment).toHaveBeenCalledWith(pdfFile);
    });
  });

  it('passes pre-uploaded attachments to sendMessage without duplicating text as documentContext', async () => {
    render(<ChatInput />);

    const fileInput = document.querySelector('input[type="file"]') as HTMLInputElement;
    const pdfFile = new File(['%PDF-1.4'], 'doc.pdf', { type: 'application/pdf' });

    await act(async () => {
      fireEvent.change(fileInput, { target: { files: [pdfFile] } });
    });

    await waitFor(() => {
      expect(mockUploadAttachment).toHaveBeenCalled();
    });

    const messageInput = screen.getByPlaceholderText('Type a message...');
    fireEvent.change(messageInput, { target: { value: 'Process this' } });

    const buttons = screen.getAllByRole('button');
    const sendBtn = buttons.find((b) => b.querySelector('.lucide-send'));
    expect(sendBtn).toBeTruthy();
    fireEvent.click(sendBtn!);

    expect(mockSendMessage).toHaveBeenCalledWith(
      'Process this',
      undefined,
      expect.objectContaining({
        preUploadedAttachments: [
          expect.objectContaining({
            file_url: 'https://storage.test/signed/doc.pdf',
            storage_path: 'pdf/abc_doc.pdf',
          }),
        ],
      }),
    );

    const opts = mockSendMessage.mock.calls[0][2];
    expect(opts.documentContext).toBeUndefined();
  });

  it('shows upload status indicator on attachment chip', async () => {
    let resolveUpload: (v: unknown) => void;
    mockUploadAttachment.mockImplementation(
      () => new Promise((r) => { resolveUpload = r; }),
    );

    render(<ChatInput />);

    const fileInput = document.querySelector('input[type="file"]') as HTMLInputElement;
    const pdfFile = new File(['%PDF-1.4'], 'doc.pdf', { type: 'application/pdf' });

    await act(async () => {
      fireEvent.change(fileInput, { target: { files: [pdfFile] } });
    });

    expect(screen.getByText('doc.pdf')).toBeInTheDocument();
    const spinners = document.querySelectorAll('.animate-spin');
    expect(spinners.length).toBeGreaterThan(0);

    await act(async () => {
      resolveUpload!({
        attachment: {
          file_url: 'https://storage.test/signed/doc.pdf',
          file_type: 'pdf',
          mime_type: 'application/pdf',
          original_name: 'doc.pdf',
          storage_path: 'pdf/abc_doc.pdf',
        },
      });
    });

    await waitFor(() => {
      const checks = document.querySelectorAll('.lucide-check');
      expect(checks.length).toBeGreaterThan(0);
    });
  });

  it('shows error state when upload fails', async () => {
    mockUploadAttachment.mockRejectedValue(new Error('Network error'));

    render(<ChatInput />);

    const fileInput = document.querySelector('input[type="file"]') as HTMLInputElement;
    const pdfFile = new File(['%PDF'], 'fail.pdf', { type: 'application/pdf' });

    await act(async () => {
      fireEvent.change(fileInput, { target: { files: [pdfFile] } });
    });

    await waitFor(() => {
      const alertIcons = document.querySelectorAll('.lucide-circle-alert');
      expect(alertIcons.length).toBeGreaterThan(0);
    });
  });

  it('does not call sendMessage when files are still uploading', async () => {
    mockUploadAttachment.mockImplementation(
      () => new Promise(() => {}),
    );

    render(<ChatInput />);

    const fileInput = document.querySelector('input[type="file"]') as HTMLInputElement;
    const pdfFile = new File(['%PDF-1.4'], 'doc.pdf', { type: 'application/pdf' });

    await act(async () => {
      fireEvent.change(fileInput, { target: { files: [pdfFile] } });
    });

    const messageInput = screen.getByPlaceholderText('Type a message...');
    fireEvent.change(messageInput, { target: { value: 'Process this' } });

    fireEvent.keyDown(messageInput, { key: 'Enter', code: 'Enter' });
    expect(mockSendMessage).not.toHaveBeenCalled();
  });

  it('allows removing a file while it is uploading', async () => {
    mockUploadAttachment.mockImplementation(
      () => new Promise(() => {}),
    );

    render(<ChatInput />);

    const fileInput = document.querySelector('input[type="file"]') as HTMLInputElement;
    const pdfFile = new File(['%PDF-1.4'], 'doc.pdf', { type: 'application/pdf' });

    await act(async () => {
      fireEvent.change(fileInput, { target: { files: [pdfFile] } });
    });

    expect(screen.getByText('doc.pdf')).toBeInTheDocument();

    const removeBtn = screen.getByText('doc.pdf').closest('div')?.querySelector('button');
    expect(removeBtn).toBeTruthy();
    fireEvent.click(removeBtn!);

    expect(screen.queryByText('doc.pdf')).not.toBeInTheDocument();
  });

  it('sends the file that is still there, also when another was taken away during its upload', async () => {
    const finish = new Map<string, () => void>();
    mockUploadAttachment.mockImplementation((file: File) => new Promise((resolve) => {
      finish.set(file.name, () => resolve({ attachment: { original_name: file.name, storage_path: file.name } }));
    }));
    render(<ChatInput />);
    const files = ['private.pdf', 'report.pdf'].map((name) => new File(['x'], name, { type: 'application/pdf' }));
    await act(async () => {
      fireEvent.change(document.querySelector('input[type="file"]')!, { target: { files } });
    });
    fireEvent.click(screen.getByRole('button', { name: 'Remove private.pdf' }));
    await act(async () => finish.get('private.pdf')!());
    await act(async () => finish.get('report.pdf')!());
    fireEvent.click(screen.getByRole('button', { name: 'Send' }));
    expect(mockSendMessage.mock.calls[0][2].preUploadedAttachments.map((a: { storage_path: string }) => a.storage_path))
      .toEqual(['report.pdf']);
  });

  it('sends nothing when there is only a file that could not be uploaded', async () => {
    mockUploadAttachment.mockRejectedValue(new Error('Too large'));
    render(<ChatInput />);
    await act(async () => {
      fireEvent.change(document.querySelector('input[type="file"]')!, { target: { files: [new File(['x'], 'a.pdf')] } });
    });
    fireEvent.keyDown(screen.getByLabelText('Message'), { key: 'Enter' });
    expect(screen.queryByRole('button', { name: 'Send' })).not.toBeInTheDocument();
    expect(mockSendMessage).not.toHaveBeenCalled();
  });
});
