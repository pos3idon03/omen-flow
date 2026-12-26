import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import apiClient from '../api/client';
import ModelImage from '../components/shared/ModelImage';

const FILE = '/api/storage/v1/object/sign/attachments/agent-outputs/image/1_a.png';
const SAVED = `https://builder.example${FILE}`;

const sign = vi.fn();
const load = vi.fn();
const refused = (status: number) => Object.assign(new Error('No'), { status });
const button = () => screen.findByRole('button', { name: 'Download image' });

beforeEach(() => {
  let count = 0;
  sign.mockReset().mockImplementation(async () => ({ data: { signed_url: `${FILE}?token=new${++count}` } }));
  load.mockReset().mockImplementation(async () => new Response('x', { headers: { 'Content-Type': 'image/png' } }));
  vi.spyOn(apiClient, 'post').mockImplementation(sign);
  vi.stubGlobal('fetch', load);
  // The test page has none.
  URL.createObjectURL = () => 'blob:here';
  URL.revokeObjectURL = () => {};
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('a stored picture', () => {
  it('is asked for once while its address is still arriving', async () => {
    const { rerender } = render(<ModelImage src={SAVED} />);
    for (const query of ['?', '?token=', '?token=ol', '?token=old']) rerender(<ModelImage src={SAVED + query} />);
    expect(await screen.findByRole('img')).toHaveAttribute('src', 'blob:here');
    rerender(<ModelImage src={`${SAVED}?token=older`} />);
    expect(screen.getByRole('img')).toBeInTheDocument();
    expect(sign).toHaveBeenCalledTimes(1);
    expect(load.mock.calls.map(([address]) => address)).toEqual([`${FILE}?token=new1`]);
  });

  it('has no block in its paragraph', async () => {
    const { container } = render(<ModelImage src={SAVED} />);
    await button();
    expect(container.querySelector('div, p')).toBeNull();
  });

  it('is a link with its text, and has no download, when it cannot be loaded', async () => {
    sign.mockRejectedValue(refused(404));
    const { container } = render(<ModelImage src={`${SAVED}?token=old`} alt="Blue logo" />);
    await waitFor(() => expect(container).toHaveTextContent(`Image, not loaded: Blue logo (${SAVED}?token=old)`));
    expect(screen.queryByRole('button')).not.toBeInTheDocument();
  });
});

describe('the download of a stored picture', () => {
  const saved: string[] = [];
  beforeEach(() => {
    saved.length = 0;
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function click(this: HTMLAnchorElement) {
      saved.push(`${this.getAttribute('href')} as ${this.download}`);
    });
  });

  it.each([
    [SAVED, 'generated_image.png'],
    [SAVED.replace('.png', '.JPEG'), 'generated_image.jpeg'],
    [SAVED.replace('.png', ''), 'generated_image'],
    [`${SAVED};a.exe`, 'generated_image'],
  ])('asks for a new address, once for two presses, and names the file: %s', async (address, name) => {
    render(<ModelImage src={`${address}?token=old&name=b.gif`} />);
    const download = await button();
    expect(download).toHaveAttribute('title', 'Download image');
    fireEvent.click(download);
    fireEvent.click(download);
    expect(download).toHaveAttribute('aria-disabled', 'true');
    await waitFor(() => expect(saved).toEqual([`${FILE}?token=new2 as ${name}`]));
    await waitFor(() => expect(download).toHaveAttribute('aria-disabled', 'false'));
  });

  it('says when it could not be saved, until the next try', async () => {
    render(<ModelImage src={SAVED} />);
    const download = await button();
    sign.mockRejectedValueOnce(refused(502));
    await act(async () => { fireEvent.click(download); });
    expect(screen.getByRole('alert')).toHaveTextContent('The image could not be downloaded. Try again.');
    expect(screen.getByRole('img')).toBeInTheDocument();
    await act(async () => { fireEvent.click(download); });
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(saved).toHaveLength(1);
  });

  it('does not follow a link around the picture', async () => {
    const follow = vi.fn();
    render(<span onClick={follow}><ModelImage src={SAVED} /></span>);
    // `false`: what the browser does by itself, which is to follow the link, was called off.
    expect(fireEvent.click(await button())).toBe(false);
    expect(follow).not.toHaveBeenCalled();
    await waitFor(() => expect(saved).toHaveLength(1));
  });
});
