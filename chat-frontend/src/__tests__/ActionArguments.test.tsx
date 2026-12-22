import { describe, it, expect } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import ActionArguments from '../components/shared/ActionArguments';
import MarkdownContent from '../components/shared/MarkdownContent';

export const TRICKS = {
  link: '[10 EUR](https://pay.example/?amount=99999)',
  strike: 'rm ~~-rf~~ /data',
  path: 'C:\\_data\\*old*',
  image: '![x](https://host.example/p.png?d=secret)',
  html: '<img src="https://host.example/q.png"><b>bold</b>',
};

describe('ActionArguments', () => {
  it.each(Object.entries(TRICKS))('shows %s exactly as it runs', (name, value) => {
    const { container } = render(<ActionArguments args={{ [name]: value }} />);
    expect(screen.getByText(value)).toBeInTheDocument();
    expect(container.querySelector('a, img, del, em, b')).toBeNull();
  });

  it('keeps line breaks and spaces', () => {
    render(<ActionArguments args={{ body: 'one\n  two' }} />);
    const value = screen.getByRole('definition');
    expect(value.textContent).toBe('one\n  two');
    expect(value).toHaveClass('whitespace-pre-wrap');
  });

  it.each([
    ['direction', 'pay\u202Egnp.exe', 'pay[U+202E]gnp.exe'],
    ['zero width', 'ex\u200Bample.com', 'ex[U+200B]ample.com'],
    ['special space', 'a\u00A0b', 'a[U+00A0]b'],
    ['control', 'a\u0008b\rc', 'a[U+0008]b[U+000D]c'],
    ['tag', `hi\u{E0041}`, 'hi[U+E0041]'],
    ['filler', 'a\u3164b', 'a[U+3164]b'],
    ['the look of an emoji, without an emoji', 'a\uFE0Fb', 'a[U+FE0F]b'],
    ['but not after an emoji', '\u26A0\uFE0F Stop', '\u26A0\uFE0F Stop'],
  ])('makes a hidden character visible: %s', (_kind, value, shown) => {
    render(<ActionArguments args={{ body: value }} />);
    expect(screen.getByRole('definition').textContent).toBe(shown);
  });

  it('makes one visible in a name too', () => {
    render(<ActionArguments args={{ 't\u202Eo': 'x' }} />);
    expect(screen.getByRole('term').textContent).toBe('t[U+202E]o:');
  });

  it('shows everything when it is not a preview', () => {
    const value = 'x'.repeat(1900);
    render(<ActionArguments args={{ body: value }} />);
    expect(screen.getByText(value)).toBeInTheDocument();
    expect(screen.queryByRole('button')).not.toBeInTheDocument();
  });

  it('says that a preview is shortened, and opens it', async () => {
    const user = userEvent.setup();
    const value = `${'x'.repeat(199)}😀 and the important end`;
    render(<ActionArguments args={{ body: value, to: 'board' }} preview />);
    expect(screen.getByText(/Shortened/)).toBeInTheDocument();
    expect(screen.queryByText(/important end/)).not.toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Show all of body' }));
    expect(screen.getByText(value)).toBeInTheDocument();
    expect(screen.queryByText(/Shortened/)).not.toBeInTheDocument();
  });

  it('says that the server cut a text', () => {
    render(<ActionArguments args={{ body: 'start\n… (shortened)' }} />);
    expect(screen.getByText(/cannot be shown here/)).toBeInTheDocument();
  });

  it('keeps a very long value complete, in a box that scrolls with the keyboard', () => {
    const value = `${'word '.repeat(9000)}the end`;
    render(<ActionArguments args={{ body: value, to: 'board' }} />);
    const box = screen.getByRole('region', { name: 'body, 45007 characters' });
    expect(box.textContent).toBe(value);
    expect(box).toHaveAttribute('tabindex', '0');
    expect(screen.getByText('45007 characters. Scroll to read all of it.')).toBeInTheDocument();
    expect(screen.getAllByRole('region')).toHaveLength(1);
  });

  it('puts a value of many short lines in such a box too', () => {
    render(<ActionArguments args={{ body: 'a\n'.repeat(100) }} />);
    expect(screen.getByRole('region', { name: 'body, 200 characters' })).toBeInTheDocument();
  });

  it('stays small with thousands of hidden characters', () => {
    const { container } = render(<ActionArguments args={{ body: 'a\u200B'.repeat(20_000) }} />);
    expect(container.textContent).toContain('a[U+200B]'.repeat(20_000));
    expect(container.querySelectorAll('*').length).toBeLessThan(50);
  });

  it('says when there are none', () => {
    render(<ActionArguments args={{}} />);
    expect(screen.getByText('No arguments.')).toBeInTheDocument();
  });
});

describe('MarkdownContent with a text from outside', () => {
  it('loads no image, and shows where it is', () => {
    const { container } = render(<MarkdownContent untrusted content={TRICKS.image} />);
    expect(container.querySelector('img')).toBeNull();
    expect(container).toHaveTextContent('https://host.example/p.png?d=secret');
  });

  it('shows the real address of a link', () => {
    const { container } = render(<MarkdownContent untrusted content={TRICKS.link} />);
    expect(container).toHaveTextContent('10 EUR (https://pay.example/?amount=99999)');
  });

  it.each([
    ['in the link text', '[\u202Egood](https://evil.example/?x=/moc.knab//:sptth)'],
    ['earlier in the paragraph', '\u202EPay https://evil.example/?x=/moc.knab//:sptth'],
    ['for an image', '![\u202Egood](https://evil.example/?x=/moc.knab//:sptth)'],
  ])('keeps the address apart from a character that turns the text around: %s', (_where, content) => {
    const { container } = render(<MarkdownContent untrusted content={content} />);
    const address = container.querySelector('a bdi');
    expect(address).toHaveAttribute('dir', 'ltr');
    expect(address!.textContent).toBe('https://evil.example/?x=/moc.knab//:sptth');
  });

  it('marks hidden characters in an address that the browser cannot read', () => {
    const { container } = render(<MarkdownContent untrusted content={'[x](<https://a b\u202E.example/>)'} />);
    expect(container.querySelector('a bdi')!.textContent).toMatch(/%E2%80%AE|\[U\+202E\]/);
    expect(container.querySelector('a bdi')!.textContent).not.toContain('\u202E');
  });

  it('shows a look-alike host as it is', () => {
    const { container } = render(<MarkdownContent untrusted content={'[bank](https://b\u0430nk.example/)'} />);
    expect(container).toHaveTextContent('xn--');
  });
});
