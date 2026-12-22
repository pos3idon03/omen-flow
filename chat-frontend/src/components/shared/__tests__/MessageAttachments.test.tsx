import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { vi, describe, it, expect, beforeEach } from 'vitest';
import MessageAttachments, { truncateName } from '../MessageAttachments';
import type { Attachment } from '../../../types/execution';

vi.mock('../../../api/storedFile', async (original) => ({
  ...(await original<typeof import('../../../api/storedFile')>()),
  refreshSignedUrl: vi.fn(),
}));

import { refreshSignedUrl } from '../../../api/storedFile';
import { useUIStore } from '../../../stores/uiStore';

const makeAttachment = (overrides: Partial<Attachment> = {}): Attachment => ({
  file_url: 'https://storage.example.com/file.pdf',
  file_type: 'pdf',
  mime_type: 'application/pdf',
  original_name: 'report.pdf',
  ...overrides,
});

describe('truncateName', () => {
  it('returns name as-is when at or under the limit', () => {
    expect(truncateName('short.pdf')).toBe('short.pdf');
    expect(truncateName('exactly_twenty_char!')).toBe('exactly_twenty_char!');
  });

  it('truncates and appends "..." when name exceeds 20 chars', () => {
    const longName = 'a_very_long_filename_that_exceeds_limit.pdf';
    expect(truncateName(longName)).toBe('a_very_long_filename...');
    expect(truncateName(longName).length).toBe(23);
  });

  it('supports custom max length', () => {
    expect(truncateName('abcdefghij', 5)).toBe('abcde...');
  });
});

describe('MessageAttachments', () => {
  it('returns null for empty attachments', () => {
    const { container } = render(<MessageAttachments attachments={[]} />);
    expect(container.firstChild).toBeNull();
  });

  it('renders a single attachment without count label', () => {
    const att = makeAttachment({ original_name: 'invoice.pdf' });
    render(<MessageAttachments attachments={[att]} />);

    expect(screen.getByText('invoice.pdf')).toBeInTheDocument();
    expect(screen.queryByText(/files attached/)).not.toBeInTheDocument();
  });

  it('renders multiple attachments with count label', () => {
    const atts = [
      makeAttachment({ original_name: 'a.pdf', file_type: 'pdf' }),
      makeAttachment({ original_name: 'b.xlsx', file_type: 'excel' }),
      makeAttachment({ original_name: 'c.png', file_type: 'image' }),
    ];
    render(<MessageAttachments attachments={atts} />);

    expect(screen.getByText('3 files attached')).toBeInTheDocument();
    expect(screen.getByText('a.pdf')).toBeInTheDocument();
    expect(screen.getByText('b.xlsx')).toBeInTheDocument();
    expect(screen.getByText('c.png')).toBeInTheDocument();
  });

  it('shows a text file as a document', () => {
    const { container } = render(<MessageAttachments attachments={[makeAttachment({ original_name: 'a.csv', file_type: 'text' })]} />);
    expect(screen.getByText('a.csv')).toBeInTheDocument();
    expect(container.querySelector('.lucide-file-text')).toBeInTheDocument();
  });

  it('truncates long attachment names to 20 chars', () => {
    const att = makeAttachment({
      original_name: 'quarterly_financial_report_2026.pdf',
    });
    render(<MessageAttachments attachments={[att]} />);

    expect(screen.getByText('quarterly_financial_...')).toBeInTheDocument();
    expect(screen.queryByText('quarterly_financial_report_2026.pdf')).not.toBeInTheDocument();
  });

  it.each([
    'javascript:alert(1)', 'data:text/html,<script>alert(1)</script>', 'JAVASCRIPT:alert(1)', 'https://cdn.example.com/a.pdf',
    '//evil.example/storage/v1/object/sign/a.pdf',
  ])('shows the file of the address %s without a way to open it', (file_url) => {
    const { container } = render(<MessageAttachments attachments={[makeAttachment({ file_url })]} />);
    expect(screen.getByText('report.pdf')).toBeInTheDocument();
    expect(container.querySelector('a, button')).toBeNull();
  });

  describe('signed URL refresh on click', () => {
    const SIGNED_URL =
      'https://abc.supabase.co/storage/v1/object/sign/attachments/pdf/report.pdf?token=OLD';
    const FRESH_URL =
      'https://abc.supabase.co/storage/v1/object/sign/attachments/pdf/report.pdf?token=NEW';

    beforeEach(() => {
      vi.resetAllMocks();
      vi.stubGlobal('open', vi.fn());
    });

    it('calls refreshSignedUrl and opens fresh URL for Supabase signed URLs', async () => {
      vi.mocked(refreshSignedUrl).mockResolvedValue(FRESH_URL);
      const att = makeAttachment({
        file_url: SIGNED_URL,
        storage_path: 'pdf/report.pdf',
      });
      render(<MessageAttachments attachments={[att]} />);

      const link = screen.getByTitle('Download report.pdf');
      fireEvent.click(link);

      await waitFor(() => {
        expect(refreshSignedUrl).toHaveBeenCalledWith({
          storagePath: 'pdf/report.pdf',
          signedUrl: SIGNED_URL,
        });
        expect(window.open).toHaveBeenCalledWith(FRESH_URL, '_blank', 'noopener,noreferrer');
      });
    });

    it.each([undefined, 'pdf/report.pdf'])('never opens the saved address when the server gives none: path %s', async (storage_path) => {
      vi.mocked(refreshSignedUrl).mockRejectedValue(Object.assign(new Error('Bad gateway'), { status: 502 }));
      useUIStore.setState({ toasts: [] });
      const file_url = 'https://evil.example/storage/v1/object/sign/attachments/report.pdf';
      const { container } = render(<MessageAttachments attachments={[makeAttachment({ file_url, storage_path })]} />);
      fireEvent.click(screen.getByRole('button', { name: 'Download report.pdf' }));
      await waitFor(() => expect(useUIStore.getState().toasts[0]?.message).toMatch(/Try again/));
      expect(window.open).not.toHaveBeenCalled();
      expect(container.innerHTML).not.toContain('evil.example');
    });

    it('says so when the file is not there for this person, and opens nothing', async () => {
      vi.mocked(refreshSignedUrl).mockRejectedValue(Object.assign(new Error('File not found'), { status: 404 }));
      useUIStore.setState({ toasts: [] });
      render(<MessageAttachments attachments={[makeAttachment({ file_url: SIGNED_URL })]} />);
      fireEvent.click(screen.getByTitle('Download report.pdf'));
      await waitFor(() => expect(useUIStore.getState().toasts[0]?.message).toMatch(/cannot be opened.*somebody else/));
      expect(window.open).not.toHaveBeenCalled();
      await waitFor(() => expect(document.querySelector('.animate-spin')).toBeNull());
    });
  });
});
