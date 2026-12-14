import { describe, it, expect } from 'vitest';
import { render, screen } from '@testing-library/react';
import MessageAttachments, { truncateName } from '../components/shared/MessageAttachments';
import type { Attachment } from '../types/execution';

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
});
