import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import MarkdownContent from '../components/shared/MarkdownContent';

// The text comes from a model, a tool or a file that somebody sent.
const HOSTILE = [
  '<script>window.ran = true</script>',
  "<img src=x onerror=\"window.ran = true\">",
  "<iframe src=\"javascript:window.ran = true\"></iframe>",
  '[press me](javascript:window.ran=true)',
  '![](javascript:window.ran=true)',
].join('\n\n');

describe('a text from a model or a tool', () => {
  it.each([['trusted', false], ['untrusted', true]])('runs no HTML and no script address (%s)', (_name, untrusted) => {
    const { container } = render(<MarkdownContent untrusted={untrusted} text={HOSTILE} />);
    expect(container.querySelector('script, iframe, [onerror]')).toBeNull();
    const addresses = [...container.querySelectorAll('a, img')].map((e) => e.getAttribute('href') ?? e.getAttribute('src') ?? '');
    expect(addresses.join(' ')).not.toContain('javascript:');
    expect((window as { ran?: boolean }).ran).toBeUndefined();
  });

  it('keeps the lines of a code block that names no language', () => {
    const { container } = render(<MarkdownContent text={"```\nfirst line\nsecond line\n```"} />);
    expect(container.querySelector('pre')).toHaveTextContent('first line second line');
    expect(container.querySelector('pre')!.textContent).toContain('first line\nsecond line');
  });

  it('keeps a word of code in its sentence', () => {
    const { container } = render(<MarkdownContent text={"Use `npm test` here."} />);
    expect(container.querySelector('pre')).toBeNull();
    expect(screen.getByText('npm test').closest('p')).toHaveTextContent('Use npm test here.');
  });

  it.each(['', '   \n  ', 'x'.repeat(50_000)])('shows also nothing, only spaces and a very long word', (text) => {
    const { container } = render(<MarkdownContent text={text} />);
    expect(container.textContent!.trim()).toBe(text.trim());
  });
});
