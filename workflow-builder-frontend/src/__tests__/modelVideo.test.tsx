import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import apiClient from '../api/client';
import ModelVideo, { isStoredVideo } from '../components/shared/ModelVideo';

const FILE = '/api/storage/v1/object/sign/attachments/agent-outputs/video/1_generated_video.mp4';
const SAVED = `https://builder.example${FILE}?token=old`;
const MINUTE = 60_000;

const sign = vi.fn();
const player = () => document.querySelector('video')!;
const show = () => render(<ModelVideo src={SAVED} link={<a href={SAVED}>the link</a>}>Generated video</ModelVideo>);
const refused = (status: number) => Object.assign(new Error('No'), { status });

beforeEach(() => {
  let count = 0;
  sign.mockReset().mockImplementation(async () => ({ data: { signed_url: `${FILE}?token=new${++count}` } }));
  vi.spyOn(apiClient, 'post').mockImplementation(sign);
});
afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe('which links are a video', () => {
  it.each([
    [SAVED, true],
    [`${FILE}?token=x`, true],
    [SAVED.replace('.mp4', '.MP4'), true],
    [SAVED.replace('.mp4', '.png'), false],
    ['https://evil.example/clip.mp4', false],
    [`https://evil.example/storage/v1/object/sign/a.png?name=clip.mp4`, false],
    [`//evil.example${FILE}`, false],
    [undefined, false],
  ])('%s: %s', (href, expected) => expect(isStoredVideo(href)).toBe(expected));
});

describe('the player of a stored video', () => {
  it('plays from the address that the own server gives, and never by itself', async () => {
    show();
    expect(screen.getByRole('status')).toHaveTextContent('Loading the video...');
    await waitFor(() => expect(player()).toHaveAttribute('src', `${FILE}?token=new1`));
    expect(sign).toHaveBeenCalledWith('/attachments/refresh-url', { storage_path: undefined, signed_url: SAVED });
    expect(player()).toHaveAttribute('controls');
    expect(player()).toHaveAttribute('preload', 'metadata');
    expect(player()).toHaveAttribute('playsinline');
    expect(player()).not.toHaveAttribute('autoplay');
    expect(player()).toHaveAccessibleName('Generated video');
  });

  it('stays a link when the file is gone or belongs to somebody else', async () => {
    sign.mockRejectedValue(refused(404));
    show();
    expect(await screen.findByRole('alert')).toHaveTextContent('it is not there any more, or you may not open it');
    expect(screen.getByRole('link', { name: 'the link' })).toHaveAttribute('href', SAVED);
    expect(player()).toBeNull();
    expect(screen.queryByRole('button')).not.toBeInTheDocument();
  });

  it('can be tried again when it could not be loaded', async () => {
    sign.mockRejectedValueOnce(refused(502));
    show();
    await userEvent.click(await screen.findByRole('button', { name: 'Try again' }));
    await waitFor(() => expect(player()).toHaveAttribute('src', `${FILE}?token=new1`));
  });

  it('says so when the browser cannot play it, and still offers the file', async () => {
    show();
    await waitFor(() => expect(player()).not.toBeNull());
    fireEvent.error(player());
    expect(screen.getByRole('alert')).toHaveTextContent('could not be loaded');
    expect(screen.getByRole('button', { name: 'Download Generated video' })).toBeEnabled();
    expect(sign).toHaveBeenCalledTimes(1);
  });

  it('goes on at the same place with a new address when the old one has ended', async () => {
    const now = vi.spyOn(Date, 'now').mockReturnValue(0);
    show();
    await waitFor(() => expect(player()).not.toBeNull());
    const shown = player();
    const play = vi.fn(async () => {});
    Object.defineProperties(shown, {
      currentTime: { value: 7, writable: true }, paused: { value: false }, play: { value: play },
    });
    now.mockReturnValue(61 * MINUTE);
    fireEvent.error(shown);
    await waitFor(() => expect(player()).toHaveAttribute('src', `${FILE}?token=new2`));
    expect(player()).toBe(shown);
    shown.currentTime = 0; // what a browser does with a new address
    fireEvent.loadedMetadata(shown);
    expect(shown.currentTime).toBe(7);
    expect(play).toHaveBeenCalledTimes(1);
    // The next one is not about the address: it does not ask for ever.
    fireEvent.error(shown);
    expect(screen.getByRole('alert')).toHaveTextContent('could not be loaded');
    expect(sign).toHaveBeenCalledTimes(2);
  });

  it('is saved from a new address, with one press', async () => {
    const saved: string[] = [];
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function click(this: HTMLAnchorElement) {
      saved.push(`${this.getAttribute('href')} as ${this.download}`);
    });
    show();
    await waitFor(() => expect(player()).not.toBeNull());
    const download = screen.getByRole('button', { name: 'Download Generated video' });
    fireEvent.click(download);
    fireEvent.click(download);
    await waitFor(() => expect(saved).toEqual([`${FILE}?token=new2 as generated_video.mp4`]));
  });

  it('says when it could not be saved', async () => {
    show();
    await waitFor(() => expect(player()).not.toBeNull());
    sign.mockRejectedValue(refused(502));
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Download Generated video' })); });
    expect(screen.getByRole('alert')).toHaveTextContent('could not be downloaded');
    expect(player()).not.toBeNull();
  });
});
