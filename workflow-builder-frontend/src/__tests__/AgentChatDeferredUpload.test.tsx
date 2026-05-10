import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, act, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import AgentChatPanel from '../components/agents/AgentChatPanel';

const mockUploadAttachment = vi.fn();
const mockGetChatHistory = vi.fn();

vi.mock('../api/execution', () => ({
  uploadAttachment: (...args: unknown[]) => mockUploadAttachment(...args),
}));

vi.mock('../api/agents', () => ({
  streamAgentChat: vi.fn((_id, _msg, _thread, _att, _onEvent, _onErr, onDone) => {
    setTimeout(() => onDone?.(), 0);
    return new AbortController();
  }),
  getChatHistory: (...args: unknown[]) => mockGetChatHistory(...args),
}));

describe('AgentChatPanel deferred upload', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockGetChatHistory.mockResolvedValue({ thread_id: 'thread-1', messages: [] });
    mockUploadAttachment.mockResolvedValue({
      attachment: {
        file_url: 'https://storage.test/signed/img.png',
        file_type: 'image',
        mime_type: 'image/png',
        original_name: 'img.png',
        storage_path: 'image/abc_img.png',
      },
    });
  });

  it('calls uploadAttachment without pdfOcrMode (deferred)', async () => {
    const user = userEvent.setup();
    render(<AgentChatPanel agentId="agent-1" />);

    const fileInput = document.querySelector('input[type="file"]') as HTMLInputElement;
    const png = new File(['x'], 'img.png', { type: 'image/png' });

    await act(async () => {
      await user.upload(fileInput, png);
    });

    await waitFor(() => {
      expect(mockUploadAttachment).toHaveBeenCalledTimes(1);
      const callArgs = mockUploadAttachment.mock.calls[0];
      expect(callArgs[0]).toBe(png);
      expect(callArgs[1]).toEqual(expect.objectContaining({ agentId: 'agent-1' }));
      expect(callArgs[1].pdfOcrMode).toBeUndefined();
    });
  });

  it('uploads files in parallel when multiple are attached', async () => {
    const user = userEvent.setup();
    render(<AgentChatPanel agentId="agent-1" />);

    const fileInput = document.querySelector('input[type="file"]') as HTMLInputElement;
    const file1 = new File(['a'], 'a.png', { type: 'image/png' });
    const file2 = new File(['b'], 'b.png', { type: 'image/png' });

    await act(async () => {
      await user.upload(fileInput, [file1, file2]);
    });

    await waitFor(() => {
      expect(mockUploadAttachment).toHaveBeenCalledTimes(2);
    });
  });
});
