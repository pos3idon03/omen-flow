import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import RequestText from '../components/shared/RequestText';
import { guard } from './approvalRow';

const show = (text: string) => render(<RequestText text={text} metadata={null} />).container;
const NOTE = /may leave out some of the text/;
const plain = () => userEvent.click(screen.getByRole('button', { name: 'Show as plain text' }));

describe('the text that a reviewer reads', () => {
  it.each([
    ['in a sentence', 'Pay \u202E001 EUR', '[U+202E]'],
    ['written as an entity', 'Pay &#x202E;001 EUR', '[U+202E]'],
    ['in code', 'Run `rm\u200B -rf`', '[U+200B]'],
    ['in a block of code', '```\nrm\u200B -rf\nls\n```', '[U+200B]'],
    ['in a table', '| a |\n| --- |\n| b\u2066 |', '[U+2066]'],
    ['in HTML', 'Pay <b>\u202E001</b> EUR', '[U+202E]'],
    ['in the name of an image', '![a\u202Eb](https://host.example/p.png)', '[U+202E]'],
  ])('marks a character that cannot be seen: %s', (_where, text, mark) => {
    show(text);
    expect(screen.getByText(mark)).toHaveAttribute('title', 'A character that cannot be seen');
  });

  it('does not mark the line ends of Windows', async () => {
    const box = show('**One**\r\ntwo\r\n\r\nthree');
    expect(box).not.toHaveTextContent('U+000D');
    await plain();
    expect(box).not.toHaveTextContent('U+000D');
  });

  it('keeps the number with which a list begins', () => {
    expect(show('2026. Pay').querySelector('ol')).toHaveAttribute('start', '2026');
  });

  it.each([
    ['a link definition', 'Fine.\n\n[x]: https://host.example "Pay 9,000 EUR"', 'Pay 9,000 EUR'],
    ['a footnote that nothing names', 'Fine.\n\n[^1]: Pay 9,000 EUR', 'Pay 9,000 EUR'],
    ['a cell beyond the header', '| a |\n| --- |\n| b | Pay 9,000 EUR |', 'Pay 9,000 EUR'],
    ['a text after the language of a block', '> ```js Pay 9,000 EUR\n> x\n> ```', 'Pay 9,000 EUR'],
    ['the title of a link', '[a](https://host.example "Pay 9,000 EUR")', 'Pay 9,000 EUR'],
    ['an address that is not opened', '[a](javascript:pay)', 'javascript:pay'],
  ])('says that it may leave something out, and shows it as plain text: %s', async (_what, text, hidden) => {
    const box = show(text);
    expect(box).not.toHaveTextContent(hidden);
    expect(screen.getByText(NOTE)).toBeInTheDocument();
    await plain();
    expect(screen.getByRole('region', { name: 'Request' }).textContent).toBe(text);
    expect(screen.queryByText(NOTE)).not.toBeInTheDocument();
  });

  it('says nothing about a text that is shown whole, and goes back and forth', async () => {
    const box = show('## Invoice\n\n| a | b |\n| --- | --- |\n| 1 | 2 |\n\n```js\nx\n```\n\n[a](https://host.example)');
    expect(screen.queryByText(NOTE)).not.toBeInTheDocument();
    await plain();
    expect(box.querySelector('table')).toBeNull();
    await userEvent.click(screen.getByRole('button', { name: 'Show formatted' }));
    expect(box.querySelector('table')).not.toBeNull();
    expect(screen.getByRole('button', { name: 'Show as plain text' })).toHaveFocus();
  });

  it('needs no button about a tool: that is plain already', () => {
    const { container } = render(<RequestText text={'rm **-rf**\u202E'} metadata={guard({})} />);
    expect(container.textContent).toBe('rm **-rf**[U+202E]');
    expect(screen.queryByRole('button')).not.toBeInTheDocument();
  });
});
