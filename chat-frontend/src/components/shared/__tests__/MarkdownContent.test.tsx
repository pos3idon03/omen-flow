import React from 'react';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { describe, expect, it, vi, beforeEach } from 'vitest';
import MarkdownContent from '../MarkdownContent';

vi.mock('../../../api/storedFile', async (original) => ({
  ...(await original<typeof import('../../../api/storedFile')>()),
  refreshSignedUrl: vi.fn(),
}));

import { refreshSignedUrl } from '../../../api/storedFile';
import { useUIStore } from '../../../stores/uiStore';

describe('MarkdownContent', () => {
  beforeEach(() => {
    vi.resetAllMocks();
    vi.stubGlobal('open', vi.fn());
  });

  it('renders headings, blockquote, and task list semantics', () => {
    const text = [
      '# Heading One',
      '## Heading Two',
      '',
      '> quoted text',
      '',
      '- [x] done',
      '- [ ] todo',
    ].join('\n');

    const { container } = render(<MarkdownContent text={text} />);
    expect(container.querySelector('h1')?.textContent).toBe('Heading One');
    expect(container.querySelector('h2')?.textContent).toBe('Heading Two');
    expect(container.querySelector('blockquote')?.textContent).toContain('quoted text');
    expect(container.querySelectorAll('input[type="checkbox"]').length).toBe(2);
  });

  it('renders code blocks and table structure', () => {
    const text = [
      '```ts',
      'const x = 1;',
      '```',
      '',
      '| A | B |',
      '| - | - |',
      '| 1 | 2 |',
    ].join('\n');

    const { container } = render(<MarkdownContent text={text} />);
    expect(container.querySelector('pre code')?.textContent).toContain('const x = 1;');
    expect(container.querySelector('table')).toBeTruthy();
    expect(container.querySelectorAll('th').length).toBe(2);
    expect(container.querySelectorAll('td').length).toBe(2);
  });

  it('supports content prop alias and compact variant', () => {
    const { container } = render(<MarkdownContent content="**Compact** text" variant="compact" />);
    expect(container.textContent).toContain('Compact');
    expect(container.firstElementChild?.className).toContain('text-xs');
  });

  it('renders a link to a PDF with download filename and title', () => {
    const href = 'https://storage.example.com/bucket/quarter.pdf';
    render(<MarkdownContent text={`[Get the report](${href})`} />);
    const link = screen.getByRole('link', { name: 'Get the report' });
    expect(link.getAttribute('href')).toBe(href);
    expect(link.getAttribute('download')).toBe('quarter.pdf');
    expect(link.getAttribute('title')).toBe('Download file');
  });

  it('renders a normal link without download attribute', () => {
    render(<MarkdownContent text="[Docs](https://example.com/docs)" />);
    const link = screen.getByRole('link', { name: 'Docs' });
    expect(link.getAttribute('download')).toBeNull();
    expect(link.getAttribute('title')).toBeNull();
  });

  describe('Supabase signed URL refresh', () => {
    const SIGNED_HREF =
      'https://abc.supabase.co/storage/v1/object/sign/attachments/pdf/report.pdf?token=OLD';
    const FRESH_URL =
      'https://abc.supabase.co/storage/v1/object/sign/attachments/pdf/report.pdf?token=FRESH';

    it('intercepts click on Supabase signed link and opens refreshed URL', async () => {
      vi.mocked(refreshSignedUrl).mockResolvedValue(FRESH_URL);
      render(<MarkdownContent text={`[Download report](${SIGNED_HREF})`} />);

      const link = screen.getByRole('link', { name: 'Download report' });
      fireEvent.click(link);

      await waitFor(() => {
        expect(refreshSignedUrl).toHaveBeenCalledWith({ signedUrl: SIGNED_HREF });
        expect(window.open).toHaveBeenCalledWith(FRESH_URL, '_blank', 'noopener,noreferrer');
      });
    });

    it('opens nothing when the server gives no address, and says so', async () => {
      vi.mocked(refreshSignedUrl).mockRejectedValue(new Error('fail'));
      useUIStore.setState({ toasts: [] });
      render(<MarkdownContent text={`[Get file](${SIGNED_HREF})`} />);

      fireEvent.click(screen.getByRole('link', { name: 'Get file' }));

      await waitFor(() => expect(useUIStore.getState().toasts[0]?.message).toMatch(/Try again/));
      expect(window.open).not.toHaveBeenCalled();
    });

    it('says so when the file is not there for this person, and opens nothing', async () => {
      vi.mocked(refreshSignedUrl).mockRejectedValue(Object.assign(new Error('File not found'), { status: 404 }));
      useUIStore.setState({ toasts: [] });
      render(<MarkdownContent text={`[Get file](${SIGNED_HREF})`} />);
      fireEvent.click(screen.getByRole('link', { name: 'Get file' }));
      await waitFor(() => expect(useUIStore.getState().toasts[0]?.message).toMatch(/cannot be opened.*somebody else/));
      expect(window.open).not.toHaveBeenCalled();
    });

    it('does not intercept non-Supabase links', () => {
      render(<MarkdownContent text="[Docs](https://example.com/docs)" />);
      const link = screen.getByRole('link', { name: 'Docs' });
      expect(link.getAttribute('target')).toBe('_blank');
      fireEvent.click(link);
      expect(refreshSignedUrl).not.toHaveBeenCalled();
    });
  });
});
