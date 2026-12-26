import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import apiClient from '../api/client';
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

/** A file of the storage of the app, as the server signs it. The host is another one in each installation. */
const STORED = 'https://files.example/storage/v1/object/sign/attachments/agent-outputs/image/a.png?token=old';
const FRESH = 'https://files.example/storage/v1/object/sign/attachments/agent-outputs/image/a.png?token=new';

describe('an image in the text of a model', () => {
  const load = vi.fn();
  const sign = vi.fn();

  beforeEach(() => {
    load.mockReset().mockResolvedValue(new Response('x', { headers: { 'Content-Type': 'image/png' } }));
    sign.mockReset().mockResolvedValue({ data: { signed_url: FRESH } });
    vi.stubGlobal('fetch', load);
    vi.spyOn(apiClient, 'post').mockImplementation(sign);
    // The test page has none.
    URL.createObjectURL = () => 'blob:here';
    URL.revokeObjectURL = () => {};
  });
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it.each([
    ['an address', '![chart](https://evil.example/p.png?d=what+the+document+said)'],
    ['a reference', '![chart][1]\n\n[1]: https://evil.example/p.png?d=what+the+document+said'],
    ['an address without a scheme', '![chart](//evil.example/p.png?d=what+the+document+said)'],
    ['an image in a link', '[![chart](https://evil.example/p.png?d=what+the+document+said)](https://docs.example/)'],
  ])('asks nothing of another server and shows the whole address: %s', async (_how, text) => {
    const { container } = render(<MarkdownContent text={text} />);
    await Promise.resolve();
    expect(container.querySelector('img')).toBeNull();
    expect(container).toHaveTextContent('Image, not loaded: chart');
    expect(container).toHaveTextContent('evil.example/p.png?d=what+the+document+said');
    expect(container.querySelector('a[href*="evil.example"]')).toHaveAttribute('rel', 'noopener noreferrer');
    expect(load).not.toHaveBeenCalled();
    expect(sign).not.toHaveBeenCalled();
  });

  it('is loaded from the address that the own server gives for a file of the storage', async () => {
    render(<MarkdownContent text={`![chart](${STORED})`} />);
    expect(await screen.findByRole('img', { name: 'chart' })).toHaveAttribute('src', 'blob:here');
    expect(load.mock.calls.map(([address]) => address)).toEqual([FRESH]);
    expect(screen.getByRole('link')).toHaveAttribute('href', FRESH);
  });

  it('never asks a server that only imitates the address of the storage', async () => {
    const imitated = 'https://evil.example/storage/v1/object/sign/attachments/what-the-document-said.png?token=x';
    sign.mockRejectedValue(Object.assign(new Error('No such file'), { status: 404 }));
    const { container } = render(<MarkdownContent text={`![chart](${imitated})`} />);
    await waitFor(() => expect(container).toHaveTextContent(`Image, not loaded: chart (${imitated})`));
    expect(container.querySelector('img')).toBeNull();
    expect(load).not.toHaveBeenCalled();
  });

  it('becomes a link when the file is gone', async () => {
    load.mockResolvedValue(new Response('gone', { status: 404 }));
    const { container } = render(<MarkdownContent text={`![chart](${STORED})`} />);
    await waitFor(() => expect(container).toHaveTextContent(`Image, not loaded: chart (${STORED})`));
  });

  it.each(['image/svg+xml', 'text/html', ''])('becomes a link when the file could run in the app: %s', async (type) => {
    load.mockResolvedValue(new Response('<svg/>', { headers: { 'Content-Type': type } }));
    const { container } = render(<MarkdownContent text={`![chart](${STORED})`} />);
    await waitFor(() => expect(container).toHaveTextContent(`Image, not loaded: chart (${STORED})`));
    expect(container.querySelector('img')).toBeNull();
  });

  it('is shown at once when it is in the text itself', () => {
    const inText = 'data:image/png;base64,iVBORw0KGgo=';
    render(<MarkdownContent text={`![chart](${inText})`} />);
    expect(screen.getByRole('img', { name: 'chart' })).toHaveAttribute('src', inText);
    expect(load).not.toHaveBeenCalled();
  });

  it('is asked for once, also while the text grows', async () => {
    const { rerender } = render(<MarkdownContent text={`![chart](${STORED})`} />);
    await screen.findByRole('img');
    rerender(<MarkdownContent text={`![chart](${STORED})\n\nand more`} />);
    rerender(<MarkdownContent text={`![chart](${STORED})\n\nand more text`} />);
    await screen.findByRole('img');
    expect(sign).toHaveBeenCalledTimes(1);
  });

  it.each([
    ['the address alone', `Here it is: ${STORED}`, 'Generated image'],
    ['a link with a text', `[Blue logo](${STORED})`, 'Blue logo'],
    ['a link in bold', `[**Blue** logo](${STORED})`, 'Blue logo'],
    ['a link with the address as its text', `[${STORED}](${STORED})`, 'Generated image'],
    ['an ending in capitals', `[Blue logo](${STORED.replace('.png', '.JPG')})`, 'Blue logo'],
  ])('is shown for a link to it, from the address of the own server: %s', async (_how, text, name) => {
    render(<MarkdownContent text={text} />);
    expect(await screen.findByRole('img', { name })).toHaveAttribute('src', 'blob:here');
    expect(load.mock.calls.map(([address]) => address)).toEqual([FRESH]);
    expect(screen.getByRole('button', { name: name === 'Blue logo' ? 'Download image: Blue logo' : 'Download image' })).toBeInTheDocument();
  });

  it.each([
    ['another server', 'https://evil.example/p.png?d=what+the+document+said', false],
    ['an address without a scheme', `//evil.example${new URL(STORED).pathname}`, false],
    ['a drawing that can run', STORED.replace('.png', '.svg'), false],
    ['an image only in the query', STORED.replace('.png', '.pdf') + '&name=a.png', false],
    ['a request to approve', STORED, true],
  ])('is not shown for a link to something else: %s', async (_what, address, untrusted) => {
    const { container } = render(<MarkdownContent untrusted={untrusted} text={`[a file](${address})`} />);
    await Promise.resolve();
    expect(screen.getByRole('link')).toHaveAttribute('href', address);
    expect(container.querySelector('img')).toBeNull();
    expect(sign).not.toHaveBeenCalled();
    expect(load).not.toHaveBeenCalled();
  });

  it.each([
    ['before the link', `![Generated Image](${STORED})\n\nGenerated Image URL: ${STORED}`],
    ['after the link', `Generated Image URL: ${FRESH}\n\n![Generated Image](${STORED})`],
    ['as another link', `[Generated Image](${STORED})\n\n[the same](${FRESH})`],
    ['in the link', `[![Generated Image](${STORED})](${STORED})`],
  ])('is shown once when it is there %s', async (_where, text) => {
    render(<MarkdownContent text={text} />);
    expect(await screen.findAllByRole('img')).toHaveLength(1);
    expect(sign).toHaveBeenCalledTimes(1);
  });

  it.each([
    ['an address', `Here: ${STORED} and more`],
    ['a link', `Here: [Blue logo](${STORED}) and more`],
    ['an image', `Here: ![Blue logo](${STORED}) and more`],
  ])('is asked for once while the text arrives letter by letter: %s', async (_how, text) => {
    const { rerender } = render(<MarkdownContent text="" />);
    for (let end = 1; end <= text.length; end += 1) rerender(<MarkdownContent text={text.slice(0, end)} />);
    expect(await screen.findAllByRole('img')).toHaveLength(1);
    expect(sign).toHaveBeenCalledTimes(1);
  });

  it('comes after the sentence with its link, which keeps its words', async () => {
    render(<MarkdownContent text={`Here is [the blue logo](${STORED}), as you asked.`} />);
    const picture = await screen.findByRole('img', { name: 'the blue logo' });
    const sentence = picture.closest('p')!;
    expect(sentence).toHaveTextContent('Here is the blue logo, as you asked.');
    expect(sentence.lastElementChild).toContainElement(picture);
    expect(screen.getByText('the blue logo').closest('a')).toHaveAttribute('href', STORED);
  });

  it.each([
    ['the address alone', STORED, STORED],
    ['a link with a text', `[Blue logo](${STORED})`, 'Blue logo'],
  ])('leaves the link as it was when the file is gone: %s', async (_how, text, name) => {
    load.mockResolvedValue(new Response('gone', { status: 404 }));
    const { container } = render(<MarkdownContent text={text} />);
    await waitFor(() => expect(container.textContent!.trim()).toBe(name));
    expect(screen.getAllByRole('link')).toHaveLength(1);
    expect(screen.getByRole('link', { name })).toHaveAttribute('href', STORED);
    expect(screen.queryByRole('button')).not.toBeInTheDocument();
    // It opens only an address that the own server gives.
    sign.mockClear().mockRejectedValue(new Error('No'));
    expect(fireEvent.click(screen.getByRole('link', { name }))).toBe(false);
    expect(sign).toHaveBeenCalledTimes(1);
  });

  it('opens no document that is written into a link', () => {
    const { container } = render(<MarkdownContent text={'[a](data:text/html,x) ![b](data:text/html,x)'} />);
    expect(container.innerHTML).not.toContain('data:text');
  });
});

describe('a stored video in a text', () => {
  const VIDEO = STORED.replace('image/a.png', 'video/1_generated_video.mp4');
  const sign = vi.fn();

  beforeEach(() => {
    sign.mockReset().mockResolvedValue({ data: { signed_url: '/api/storage/v1/object/sign/a/1_generated_video.mp4?token=new' } });
    vi.spyOn(apiClient, 'post').mockImplementation(sign);
  });
  afterEach(() => vi.restoreAllMocks());

  it.each([false, true])('has a player, also in a request to approve: %s', async (untrusted) => {
    const { container } = render(<MarkdownContent untrusted={untrusted} text={`[Generated video](${VIDEO})`} />);
    await waitFor(() => expect(container.querySelector('video')).toHaveAttribute('src', expect.stringMatching(/^\/api\/.*token=new$/)));
    expect(container).toHaveTextContent('Generated video');
  });

  it.each(['https://evil.example/clip.mp4', STORED.replace('.png', '.pdf')])('leaves another link as it is: %s', (address) => {
    const { container } = render(<MarkdownContent text={`[a file](${address})`} />);
    expect(screen.getByRole('link', { name: 'a file' })).toHaveAttribute('href', address);
    expect(container.querySelector('video')).toBeNull();
    expect(sign).not.toHaveBeenCalled();
  });

  it('shows the whole address in a request to approve when it cannot be loaded', async () => {
    sign.mockRejectedValue(Object.assign(new Error('No such file'), { status: 404 }));
    const { container } = render(<MarkdownContent untrusted text={`[Generated video](${VIDEO})`} />);
    await waitFor(() => expect(container).toHaveTextContent(`Generated video (${VIDEO})`));
  });
});
