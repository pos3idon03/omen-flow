import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { lookForEnd } from '../api/lookForEnd';
import { getRunStatus } from '../api/runs';
import { answers } from './runAnswers';

vi.mock('../api/runs', () => ({ getRunStatus: vi.fn() }));

beforeEach(() => {
  vi.useFakeTimers();
  vi.mocked(getRunStatus).mockReset();
});
afterEach(() => vi.useRealTimers());

/** The connection to a run that had begun comes back. */
async function comesBack() {
  const onGone = vi.fn();
  const end = lookForEnd('run-1', onGone);
  const { signal } = new AbortController();
  end.onConnection('open', signal);
  end.onEvent('chunk');
  end.onConnection('open', signal);
  await vi.advanceTimersByTimeAsync(600_000);
  return onGone;
}

it('asks until the server can be reached, and says then that the events are gone', async () => {
  vi.mocked(getRunStatus).mockRejectedValueOnce(new TypeError('Failed to fetch')).mockResolvedValue(answers.run_status.queued);
  expect(await comesBack()).toHaveBeenCalledTimes(1);
  expect(getRunStatus).toHaveBeenCalledTimes(2);
});

it('does not ask again after a refusal', async () => {
  vi.mocked(getRunStatus).mockRejectedValue(Object.assign(new Error('Not yours.'), { status: 404 }));
  expect(await comesBack()).not.toHaveBeenCalled();
  expect(getRunStatus).toHaveBeenCalledTimes(1);
});
