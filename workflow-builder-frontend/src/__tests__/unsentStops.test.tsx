import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, renderHook, screen } from '@testing-library/react';
import UnsentStops from '../components/shared/UnsentStops';
import { useStop } from '../hooks/useStop';
import { useAuthStore } from '../stores/authStore';
import { sendStop, stopAsked, stopBehind, useUnsentStops } from '../stores/unsentStops';

const ENDED = { outcome: 'ended' as const, message: '' };
const offline = () => new TypeError('Failed to fetch');
const refused = () => Object.assign(new Error('You may not stop this.'), { status: 403 });
const later = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms));
const MAY_GO_ON = /has not confirmed your stop yet, so the work may still go on/;

beforeEach(() => {
  vi.useFakeTimers();
  useUnsentStops.setState({ waiting: 0, failure: '' });
  useAuthStore.setState({ user: { id: 'u1' } as never });
  render(<UnsentStops />);
});
afterEach(() => vi.useRealTimers());

describe('a stop', () => {
  it('is sent until the server answers, and says meanwhile that the work may go on', async () => {
    const request = vi.fn().mockRejectedValueOnce(offline()).mockRejectedValueOnce(offline()).mockRejectedValueOnce(offline()).mockResolvedValue(ENDED);
    const answer = sendStop(request);
    await later(100);
    expect(screen.queryByText(MAY_GO_ON)).not.toBeInTheDocument();
    await later(2000);
    expect(screen.getByRole('status')).toHaveTextContent(MAY_GO_ON);
    await later(60_000);
    expect(await answer).toEqual(ENDED);
    expect(request).toHaveBeenCalledTimes(4);
    expect(screen.queryByText(MAY_GO_ON)).not.toBeInTheDocument();
  });

  it('says so also when the server does not answer at all', async () => {
    void sendStop(() => new Promise(() => {}));
    await later(2000);
    expect(screen.getByText(MAY_GO_ON)).toBeInTheDocument();
  });

  it('is not sent again after a refusal, which is said until it is read', async () => {
    const request = vi.fn().mockRejectedValue(refused());
    void stopBehind(sendStop(request));
    await later(60_000);
    expect(request).toHaveBeenCalledTimes(1);
    expect(screen.getByRole('alert')).toHaveTextContent('may still go on. You may not stop this.');
    fireEvent.click(screen.getByRole('button', { name: 'Dismiss' }));
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('is not sent for somebody else after a sign-out', async () => {
    const request = vi.fn().mockRejectedValue(offline());
    const answer = sendStop(request);
    await later(0);
    useAuthStore.setState({ user: null });
    await later(60_000);
    expect(await answer).toBeNull();
    expect(request).toHaveBeenCalledTimes(1);
  });
});

describe('a stop of a run that has no id yet', () => {
  it('waits for it', async () => {
    let start!: (run: { run_id: string }) => void;
    const terminate = vi.fn().mockRejectedValueOnce(offline()).mockResolvedValue(ENDED);
    const answer = stopAsked(new Promise((r) => { start = r; }), terminate);
    await later(2000);
    expect(screen.getByText(MAY_GO_ON)).toBeInTheDocument();
    start({ run_id: 'r1' });
    await later(60_000);
    expect(await answer).toEqual(ENDED);
    expect(terminate.mock.calls).toEqual([['r1'], ['r1']]);
  });

  it('has nothing to stop when the server has refused the run', async () => {
    const terminate = vi.fn();
    expect(await stopAsked(Promise.reject(refused()), terminate)).toBeNull();
    expect(terminate).not.toHaveBeenCalled();
  });

  it('says it when nobody knows whether the run has begun', async () => {
    void stopBehind(stopAsked(Promise.reject(offline()), vi.fn()));
    await later(0);
    expect(screen.getByRole('alert')).toHaveTextContent('The server may have received this');
  });
});

describe('the Stop button', () => {
  const screenOf = () => ({ isWaiting: () => false, onStopped: vi.fn(), onLeave: vi.fn(), onMessage: vi.fn() });

  it.each([
    ['a refusal', () => Promise.reject(refused()), 'You may not stop this.'],
    ['an answer that nothing is known', async () => ({ outcome: 'failed' as const, message: 'Could not find out.' }), 'Could not find out.'],
  ])('leaves %s to the app when its page is gone', async (_what, reply, text) => {
    const { result, unmount } = renderHook(() => useStop(screenOf()));
    let go!: () => void;
    const gate = new Promise<void>((r) => { go = r; });
    act(() => void result.current.stop(() => gate.then(reply)));
    unmount();
    go();
    await later(0);
    expect(screen.getByRole('alert')).toHaveTextContent(text);
  });

  it('can be pressed again when there was nothing to stop, without a message', async () => {
    const page = screenOf();
    const { result } = renderHook(() => useStop(page));
    await act(() => result.current.stop(async () => null));
    expect(result.current.stopping).toBe(false);
    expect(page.onMessage).not.toHaveBeenCalled();
  });
});
