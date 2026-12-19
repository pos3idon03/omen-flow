import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, act, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import ExecuteModal from '../components/modals/ExecuteModal';

const mockUploadAttachment = vi.fn();
const mockStartRun = vi.fn();
const mockFollowRun = vi.fn();
const mockTerminateRun = vi.fn();

vi.mock('../api/execution', () => ({
  uploadAttachment: (...args: unknown[]) => mockUploadAttachment(...args),
}));

vi.mock('../api/runs', () => ({
  getLatestRun: async () => null,
  startRun: (...args: unknown[]) => mockStartRun(...args),
  followRun: (...args: unknown[]) => mockFollowRun(...args),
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
    mockFollowRun.mockReturnValue(new AbortController());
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
      expect(mockUploadAttachment).toHaveBeenCalledWith(pdfFile);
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

    const runBtn = screen.getByRole('button', { name: 'Run' });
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
        expect.any(String),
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

  it('sends the file that is still there, also when another was taken away during its upload', async () => {
    const finish = new Map<string, () => void>();
    mockUploadAttachment.mockImplementation((file: File) => new Promise((resolve) => {
      finish.set(file.name, () => resolve({ attachment: { original_name: file.name, storage_path: file.name } }));
    }));
    const user = userEvent.setup();
    render(<ExecuteModal open workflowId="wf-1" onClose={vi.fn()} />);
    const files = ['private.pdf', 'report.pdf'].map((name) => new File(['x'], name, { type: 'application/pdf' }));
    await user.upload(document.querySelector<HTMLInputElement>('input[type="file"]')!, files);
    await user.click(screen.getByRole('button', { name: 'Remove private.pdf' }));
    await act(async () => finish.get('private.pdf')!());
    await act(async () => finish.get('report.pdf')!());
    await user.click(screen.getByRole('button', { name: 'Run' }));
    expect(mockStartRun.mock.calls[0][3].map((a: { storage_path: string }) => a.storage_path)).toEqual(['report.pdf']);
  });

  it('runs nothing when there is only a file that could not be uploaded', async () => {
    mockUploadAttachment.mockRejectedValue(new Error('Too large'));
    const user = userEvent.setup();
    render(<ExecuteModal open workflowId="wf-1" onClose={vi.fn()} />);
    await user.upload(document.querySelector<HTMLInputElement>('input[type="file"]')!, new File(['x'], 'a.pdf'));
    expect(screen.getByRole('button', { name: 'Run' })).toBeDisabled();
    await user.type(screen.getByLabelText('Message'), '{Enter}');
    expect(mockStartRun).not.toHaveBeenCalled();
  });

  it('does not run without a file that was refused, and says why', async () => {
    mockUploadAttachment.mockImplementation(async (file: File) => {
      if (file.name === 'a.exe') throw new Error('Unsupported file type.');
      return { attachment: { original_name: file.name, storage_path: file.name } };
    });
    const user = userEvent.setup({ applyAccept: false });
    render(<ExecuteModal open workflowId="wf-1" onClose={vi.fn()} />);
    await user.upload(
      document.querySelector<HTMLInputElement>('input[type="file"]')!, ['a.exe', 'report.pdf'].map((name) => new File(['x'], name)),
    );
    expect(await screen.findByRole('alert')).toHaveTextContent('a.exe was not attached. Unsupported file type.');
    const box = screen.getByLabelText('Message');
    const run = screen.getByRole('button', { name: 'Run' });
    await user.type(box, 'Read both{Enter}');
    expect(mockStartRun).not.toHaveBeenCalled();
    expect(run).toBeDisabled();
    expect(run).toHaveAccessibleDescription('To run the workflow, remove the file that was not attached.');
    expect(box).toHaveAccessibleDescription('To run the workflow, remove the file that was not attached.');

    await user.click(screen.getByRole('button', { name: 'Remove a.exe' }));
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    await user.click(run);
    expect(mockStartRun.mock.calls[0][3].map((a: { storage_path: string }) => a.storage_path)).toEqual(['report.pdf']);
  });
});
