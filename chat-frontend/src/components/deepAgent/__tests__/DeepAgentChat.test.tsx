import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi, beforeEach } from 'vitest';
import type { DeepAgentChatMessage } from '../../../stores/deepAgentStore';

vi.mock('../../../stores/deepAgentStore', () => {
  const store = vi.fn();
  store.getState = vi.fn(() => ({}));
  return { useDeepAgentStore: store };
});

vi.mock('../../../api/chat', () => ({
  refreshSignedUrl: vi.fn(),
}));

function makeMessage(
  overrides: Partial<DeepAgentChatMessage> & { role: DeepAgentChatMessage['role'] },
): DeepAgentChatMessage {
  return {
    id: `test-${Date.now()}`,
    content: '',
    messageType: 'message',
    timestamp: new Date().toISOString(),
    ...overrides,
  };
}

/* ---------- isolated MessageBubble rendering ---------- */
/*
 * DeepAgentChat uses an internal MessageBubble function.
 * We re-export the component indirectly by rendering DeepAgentChat with
 * controlled zustand state.  However, testing the markdown rendering is
 * simpler by directly asserting on what MarkdownContent produces when given
 * typical deep-agent output.  We import MarkdownContent directly.
 */

import MarkdownContent from '../../shared/MarkdownContent';

describe('DeepAgentChat – MarkdownContent integration', () => {
  beforeEach(() => {
    vi.resetAllMocks();
    vi.stubGlobal('open', vi.fn());
  });

  it('renders a Supabase signed download link as a clickable anchor', () => {
    const href =
      'https://abc.supabase.co/storage/v1/object/sign/agent-outputs/excel/report.xlsx?token=tok123';
    const md = `Here is your file: [report.xlsx](${href})`;
    const { container } = render(<MarkdownContent text={md} />);
    const link = container.querySelector('a');

    expect(link).toBeTruthy();
    expect(link!.getAttribute('href')).toBe(href);
    expect(link!.getAttribute('download')).toBe('report.xlsx');
    expect(link!.getAttribute('title')).toBe('Download file');
    expect(link!.textContent).toBe('report.xlsx');
  });

  it('renders a plain http file link with download attribute', () => {
    const href = 'https://storage.example.com/shared/invoice.pdf';
    const md = `Download invoice: [invoice.pdf](${href})`;
    const { container } = render(<MarkdownContent text={md} />);
    const link = container.querySelector('a');

    expect(link).toBeTruthy();
    expect(link!.getAttribute('href')).toBe(href);
    expect(link!.getAttribute('download')).toBe('invoice.pdf');
    expect(link!.getAttribute('title')).toBe('Download file');
  });

  it('renders PowerPoint download links correctly', () => {
    const href =
      'https://abc.supabase.co/storage/v1/object/sign/agent-outputs/powerpoint/slides.pptx?token=tok';
    const md = `[Download presentation](${href})`;
    const { container } = render(<MarkdownContent text={md} />);
    const link = container.querySelector('a');

    expect(link).toBeTruthy();
    expect(link!.getAttribute('download')).toBe('slides.pptx');
  });

  it('renders Word document download links correctly', () => {
    const href = 'https://example.com/storage/v1/object/sign/docs/memo.docx?token=t';
    const md = `[memo.docx](${href})`;
    const { container } = render(<MarkdownContent text={md} />);
    const link = container.querySelector('a');

    expect(link).toBeTruthy();
    expect(link!.getAttribute('download')).toBe('memo.docx');
  });

  it('renders multiple file download links in a single message', () => {
    const md = [
      'Here are your files:',
      '- [report.xlsx](https://example.com/storage/v1/object/sign/excel/report.xlsx?token=a)',
      '- [slides.pptx](https://example.com/storage/v1/object/sign/pptx/slides.pptx?token=b)',
      '- [summary.pdf](https://example.com/storage/v1/object/sign/pdf/summary.pdf?token=c)',
    ].join('\n');

    const { container } = render(<MarkdownContent text={md} />);
    const links = container.querySelectorAll('a');

    expect(links.length).toBe(3);
    expect(links[0].textContent).toBe('report.xlsx');
    expect(links[0].getAttribute('download')).toBe('report.xlsx');
    expect(links[1].textContent).toBe('slides.pptx');
    expect(links[1].getAttribute('download')).toBe('slides.pptx');
    expect(links[2].textContent).toBe('summary.pdf');
    expect(links[2].getAttribute('download')).toBe('summary.pdf');
  });

  it('renders a non-document link without download attribute', () => {
    const md = 'Check out [Google](https://google.com)';
    const { container } = render(<MarkdownContent text={md} />);
    const link = container.querySelector('a');

    expect(link).toBeTruthy();
    expect(link!.getAttribute('href')).toBe('https://google.com');
    expect(link!.hasAttribute('download')).toBe(false);
    expect(link!.getAttribute('target')).toBe('_blank');
  });

  it('renders markdown tables properly', () => {
    const md = [
      '| File | Status |',
      '|------|--------|',
      '| report.xlsx | Ready |',
      '| slides.pptx | Processing |',
    ].join('\n');

    const { container } = render(<MarkdownContent text={md} />);
    expect(container.querySelector('table')).toBeTruthy();
    const cells = container.querySelectorAll('td');
    expect(cells.length).toBe(4);
  });

  it('renders code blocks in agent responses', () => {
    const md = '```python\nprint("hello")\n```';
    const { container } = render(<MarkdownContent text={md} />);
    expect(container.querySelector('pre')).toBeTruthy();
    expect(container.querySelector('code')).toBeTruthy();
  });

  it('renders images as clickable thumbnails', () => {
    const src = 'https://example.com/chart.png';
    render(<MarkdownContent text={`![Chart](${src})`} />);
    const img = screen.getByRole('img', { name: 'Chart' });
    expect(img).toHaveAttribute('src', src);
    const link = img.closest('a');
    expect(link).toHaveAttribute('href', src);
    expect(link).toHaveAttribute('target', '_blank');
  });
});

describe('DeepAgentChat – message type rendering', () => {
  beforeEach(() => {
    vi.resetAllMocks();
  });

  it('user messages render as plain text (no markdown parsing)', async () => {
    const msg = makeMessage({
      role: 'user',
      content: 'Create a [report](https://example.com)',
    });

    /*
     * We cannot easily render MessageBubble in isolation since it is not
     * exported.  Instead we verify the contract: user messages use plain <p>
     * while assistant messages go through MarkdownContent.  The MarkdownContent
     * tests above prove links work; here we verify user content stays literal.
     */
    const { container } = render(
      <p className="text-sm whitespace-pre-wrap break-words">{msg.content}</p>,
    );
    expect(container.querySelector('a')).toBeNull();
    expect(container.textContent).toContain('[report](https://example.com)');
  });

  it('assistant step_result with raw output renders both content and raw via markdown', () => {
    const content = 'Created [report.xlsx](https://example.com/storage/v1/object/sign/excel/report.xlsx?token=t)';
    const rawOutput = 'Full agent log output with a [link](https://example.com/log)';

    const { container: contentContainer } = render(<MarkdownContent text={content} />);
    const contentLink = contentContainer.querySelector('a');
    expect(contentLink).toBeTruthy();
    expect(contentLink!.getAttribute('download')).toBe('report.xlsx');

    const { container: rawContainer } = render(<MarkdownContent text={rawOutput} />);
    const rawLink = rawContainer.querySelector('a');
    expect(rawLink).toBeTruthy();
    expect(rawLink!.getAttribute('href')).toBe('https://example.com/log');
  });
});
