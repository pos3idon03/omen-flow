import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { waitForReviewer } from '../api/waitForReviewer';
import { listApprovals } from '../api/approvals';
import { followRun, getRunStatus, type RunEvent } from '../api/runs';
import { approvalRow, RUN_OF_ROW, timedOutRow } from './approvalRow';
import type { Approval } from '../types/approval';

vi.mock('../api/approvals', () => ({ listApprovals: vi.fn() }));
vi.mock('../api/runs', () => ({ followRun: vi.fn(), getRunStatus: vi.fn() }));

const seen = { onEvent: vi.fn(), onError: vi.fn(), onClosed: vi.fn(), onState: vi.fn() };
let send: (event: RunEvent) => void;
let reconnect: () => void;
let followed: AbortController;
let hidden = false;

const list = (where: 'to_give' | 'to_receive' | 'done' | null, row: Partial<Approval> = {}) =>
  vi.mocked(listApprovals).mockResolvedValue({
    to_give: [], to_receive: [], done: [], ...(where ? { [where]: [approvalRow(row)] } : {}),
  });
const closed = (closed_by: string, closed_reason?: string): Partial<Approval> => ({
  status: 'superseded', metadata: { ...approvalRow().metadata, closed_by, ...(closed_reason ? { closed_reason } : {}) },
});
const pass = (ms: number) => vi.advanceTimersByTimeAsync(ms);

describe('waitForReviewer', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.clearAllMocks();
    hidden = false;
    vi.spyOn(document, 'hidden', 'get').mockImplementation(() => hidden);
    vi.mocked(followRun).mockImplementation((_id, onEvent, _onError, _ms, onReconnect) => {
      [send, reconnect, followed] = [onEvent, onReconnect!, new AbortController()];
      return followed;
    });
  });
  afterEach(() => {
    followed.abort();
    vi.useRealTimers();
  });

  it('asks at once, after a reconnect and once a minute', async () => {
    list('to_receive');
    waitForReviewer(RUN_OF_ROW, seen);
    await pass(0);
    expect(listApprovals).toHaveBeenCalledTimes(1);
    reconnect();
    await pass(0);
    expect(listApprovals).toHaveBeenCalledTimes(2);
    await pass(60_000);
    expect(listApprovals).toHaveBeenCalledTimes(3);
    expect(seen.onClosed).not.toHaveBeenCalled();
    expect(seen.onState).toHaveBeenLastCalledWith('waiting');
  });

  it('does not ask while the page is hidden, and asks when it is back', async () => {
    list('to_receive');
    waitForReviewer(RUN_OF_ROW, seen);
    await pass(0);
    hidden = true;
    await pass(180_000);
    expect(listApprovals).toHaveBeenCalledTimes(1);
    hidden = false;
    document.dispatchEvent(new Event('visibilitychange'));
    await pass(0);
    expect(listApprovals).toHaveBeenCalledTimes(2);
  });

  it.each(['new_pause', 'answered_elsewhere', 'out_of_date', 'plan_went_on'])(
    'says that the question was closed, not that the run was stopped: %s', async (why) => {
      list('done', closed(why, 'This run was stopped.'));
      waitForReviewer(RUN_OF_ROW, seen);
      await pass(0);
      expect(seen.onClosed).toHaveBeenCalledTimes(1);
      expect(seen.onClosed.mock.calls[0][0]).toMatch(/question was (closed|replaced)/);
      expect(seen.onClosed.mock.calls[0][0]).not.toMatch(/stopped/);
      expect(followed.signal.aborted).toBe(true);
      await pass(120_000);
      expect(listApprovals).toHaveBeenCalledTimes(1);
    },
  );

  it.each([
    ['plan_stopped', undefined, 'The run was stopped.'],
    ['plan_ended', undefined, 'The run has ended.'],
    ['plan_ended', 'The plan failed.', 'The plan failed.'],
  ])('says that the run ended: %s %s', async (why, reason, shown) => {
    list('done', closed(why, reason));
    waitForReviewer(RUN_OF_ROW, seen);
    await pass(0);
    expect(seen.onClosed).toHaveBeenCalledWith(shown);
  });

  it('goes on when the row is missing, and says so', async () => {
    list(null);
    waitForReviewer(RUN_OF_ROW, seen);
    await pass(0);
    expect(seen.onState).toHaveBeenLastCalledWith('missing');
    expect(seen.onClosed).not.toHaveBeenCalled();
    expect(followed.signal.aborted).toBe(false);
  });

  describe('after the answer', () => {
    const ago = (minutes: number) => new Date(Date.now() - minutes * 60_000).toISOString();
    const status = (value: string) => vi.mocked(getRunStatus).mockResolvedValue({ run_id: RUN_OF_ROW, status: value });

    it.each([
      ['is in the queue', 'pending', 5, 'answered'],
      ['is at work', 'running', 200, 'answered'],
      ['has just ended', 'done', 200, 'answered'],
      ['is gone', 'pending', 61, 'expired'],
    ])('knows whether the rest can still come: the run %s', async (_what, value, minutes, state) => {
      status(value);
      list('done', { status: 'approved', resolved_at: ago(minutes) });
      waitForReviewer(RUN_OF_ROW, seen);
      await pass(0);
      expect(getRunStatus).toHaveBeenCalledWith(RUN_OF_ROW);
      expect(seen.onState).toHaveBeenLastCalledWith(state);
      expect(followed.signal.aborted).toBe(false);
    });

    it.each([
      ['can still come', 'running', 5, 'timed_out'],
      ['is gone', 'pending', 61, 'timed_out_gone'],
    ])('does not say that somebody answered when the time was over: the rest %s', async (_what, value, minutes, state) => {
      status(value);
      list('done', timedOutRow({ resolved_at: ago(minutes) }));
      waitForReviewer(RUN_OF_ROW, seen);
      await pass(0);
      expect(seen.onState).toHaveBeenLastCalledWith(state);
      expect(seen.onClosed).not.toHaveBeenCalled();
      expect(followed.signal.aborted).toBe(false);
    });

    it('says only that it was answered when the state cannot be asked for', async () => {
      vi.mocked(getRunStatus).mockRejectedValue(new Error('offline'));
      list('done', { status: 'rejected', resolved_at: ago(200) });
      waitForReviewer(RUN_OF_ROW, seen);
      await pass(0);
      expect(seen.onState).toHaveBeenLastCalledWith('answered');
    });

    it('says nothing when the first event comes before the state', async () => {
      let reply!: (value: Awaited<ReturnType<typeof getRunStatus>>) => void;
      vi.mocked(getRunStatus).mockReturnValue(new Promise((r) => { reply = r; }));
      list('done', { status: 'approved', resolved_at: ago(200) });
      waitForReviewer(RUN_OF_ROW, seen);
      await pass(0);
      send({ type: 'chunk' });
      reply({ run_id: RUN_OF_ROW, status: 'pending' });
      await pass(0);
      expect(seen.onState).not.toHaveBeenCalled();
    });
  });

  it('goes on when the list cannot be read', async () => {
    vi.mocked(listApprovals).mockRejectedValue(new Error('offline'));
    waitForReviewer(RUN_OF_ROW, seen);
    await pass(60_000);
    expect(listApprovals).toHaveBeenCalledTimes(2);
    expect(seen.onClosed).not.toHaveBeenCalled();
    expect(seen.onState).not.toHaveBeenCalled();
  });

  it('stops asking with the first event, also when an answer is on its way', async () => {
    let reply!: (lists: Awaited<ReturnType<typeof listApprovals>>) => void;
    vi.mocked(listApprovals).mockReturnValue(new Promise((r) => { reply = r; }));
    waitForReviewer(RUN_OF_ROW, seen);
    send({ type: 'chunk' });
    reply({ to_give: [], to_receive: [], done: [approvalRow(closed('out_of_date'))] });
    await pass(120_000);
    expect(seen.onEvent).toHaveBeenCalledWith({ type: 'chunk' });
    expect(seen.onClosed).not.toHaveBeenCalled();
    expect(listApprovals).toHaveBeenCalledTimes(1);
  });

  it('stops everything when it is aborted', async () => {
    list('to_receive');
    waitForReviewer(RUN_OF_ROW, seen).abort();
    await pass(120_000);
    expect(followed.signal.aborted).toBe(true);
    expect(seen.onState).not.toHaveBeenCalled();
    expect(listApprovals).toHaveBeenCalledTimes(1);
  });
});
