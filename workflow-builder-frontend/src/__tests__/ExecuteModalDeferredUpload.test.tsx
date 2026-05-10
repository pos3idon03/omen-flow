import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, act, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import ExecuteModal from '../components/modals/ExecuteModal';

const mockUploadAttachment = vi.fn();
const mockStartRun = vi.fn();
const mockSubscribeRunEvents = vi.fn();
const mockTerminateRun = vi.fn();

vi.mock('../api/execution', () => ({
  uploadAttachment: (...args: unknown[]) => mockUploadAttachment(...args),
}));

vi.mock('../api/runs', () => ({
  startRun: (...args: unknown[]) => mockStartRun(...args),
  subscribeRunEvents: (...args: unknown[]) => mockSubscribeRunEvents(...args),
  terminateRun: (...args: unknown[]) => mockTerminateRun(...args),
}));

describe('ExecuteModal deferred upload', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockUploadAttachment.mockResolvedValue({
      attachment: {
        file_url: 'https://storage.test/signed/report.pdf',
        file_type: 'pdf',
        mime_type: 'application/pdf',
        original_name: 'report.pdf',
        storage_path: 'pdf/abc_report.pdf',
      },
    });
    mockStartRun.mockResolvedValue({
      run_id: 'run-1',
      thread_id: 'thread-1',
      status: 'queued',
    });
    mockSubscribeRunEvents.mockReturnValue(new AbortController());
  });

  it('uploads file immediately when attached, not on Run click', async () => {
    const user = userEvent.setup();
    render(<ExecuteModal open workflowId="wf-1" onClose={vi.fn()} />);

    const fileInput = document.querySelector('input[type="file"]') as HTMLInputElement;
    const pdfFile = new File(['%PDF-1.4'], 'report.pdf', { type: 'application/pdf' });

    await act(async () => {
      await user.upload(fileInput, pdfFile);
    });

    await waitFor(() => {
      expect(mockUploadAttachment).toHaveBeenCalledTimes(1);
      expect(mockUploadAttachment).toHaveBeenCalledWith(
        pdfFile,
        expect.objectContaining({ workflowId: 'wf-1' }),
      );
    });
  });

  it('passes pre-uploaded attachments to startRun on Run click', async () => {
    const user = userEvent.setup();
    render(<ExecuteModal open workflowId="wf-1" onClose={vi.fn()} />);

    const fileInput = document.querySelector('input[type="file"]') as HTMLInputElement;
    const pdfFile = new File(['%PDF-1.4'], 'report.pdf', { type: 'application/pdf' });

    await act(async () => {
      await user.upload(fileInput, pdfFile);
    });

    await waitFor(() => {
      expect(mockUploadAttachment).toHaveBeenCalled();
    });

    const msgInput = screen.getByPlaceholderText('Enter your message...');
    await user.type(msgInput, 'Analyze this');

    const runBtn = screen.getByRole('button', { name: /run/i });
    await user.click(runBtn);

    await waitFor(() => {
      expect(mockStartRun).toHaveBeenCalledWith(
        'wf-1',
        'Analyze this',
        undefined,
        [
          expect.objectContaining({
            file_url: 'https://storage.test/signed/report.pdf',
            storage_path: 'pdf/abc_report.pdf',
          }),
        ],
      );
    });
  });

  it('disables Run button while files are uploading', async () => {
    mockUploadAttachment.mockImplementation(
      () => new Promise(() => {}),
    );
    const user = userEvent.setup();
    render(<ExecuteModal open workflowId="wf-1" onClose={vi.fn()} />);

    const fileInput = document.querySelector('input[type="file"]') as HTMLInputElement;
    const pdfFile = new File(['%PDF-1.4'], 'report.pdf', { type: 'application/pdf' });

    await act(async () => {
      await user.upload(fileInput, pdfFile);
    });

    const msgInput = screen.getByPlaceholderText('Enter your message...');
    await user.type(msgInput, 'Analyze');

    const runBtn = screen.getByRole('button', { name: /uploading/i });
    expect(runBtn).toBeDisabled();
  });
});
