import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { askForRun } from '../api/askForRun';
import { withdrawRequest } from '../api/runs';

vi.mock('../api/runs', () => ({ withdrawRequest: vi.fn() }));

const RUN = { run_id: 'r1', thread_id: 't1', status: 'queued' };
const lost = () => Promise.reject(new TypeError('Failed to fetch'));
const refused = (status: number, more = {}) => Promise.reject(Object.assign(new Error('No.'), { status, ...more }));
const withdraws = vi.mocked(withdrawRequest);
const onLost = vi.fn();

beforeEach(() => {
  vi.useFakeTimers();
  withdraws.mockReset();
  onLost.mockReset();
});
afterEach(() => { vi.useRealTimers(); });

describe('a request for a run', () => {
  it('has an id of its own each time, and gives the reply', async () => {
    const request = vi.fn(async () => RUN);
    expect(await askForRun(request, () => true, onLost)).toBe(RUN);
    await askForRun(request, () => true, onLost);
    const [[first], [second]] = request.mock.calls as unknown as string[][];
    expect(first).toMatch(/^[\da-f]{8}-[\da-f]{4}-4[\da-f]{3}-[89ab][\da-f]{3}-[\da-f]{12}$/);
    expect(second).not.toBe(first);
    expect(withdraws).not.toHaveBeenCalled();
  });

  it.each([[422, {}], [503, { refused: true }], [502, { refused: true }]])('is not withdrawn when the server refuses it: %s %j', async (status, more) => {
    await expect(askForRun(() => refused(status, more), () => true, onLost)).rejects.toMatchObject({ status });
    expect(withdraws).not.toHaveBeenCalled();
    expect(onLost).not.toHaveBeenCalled();
  });

  it('gives the run that had begun, with the row it is kept in and also without a thread', async () => {
    let id = '';
    const request = (requestId: string) => { id = requestId; return lost(); };
    const taken = { run_id: 'r1', thread_id: null, message_id: 'm1' } as never;
    withdraws.mockImplementationOnce(lost).mockImplementationOnce(() => refused(401)).mockResolvedValueOnce(taken);
    const run = askForRun(request, () => true, onLost);
    await vi.runAllTimersAsync();
    expect(await run).toEqual(taken);
    expect(withdraws.mock.calls).toEqual([[id], [id], [id]]);
    expect(onLost).toHaveBeenCalledTimes(1);
  });

  it.each([[503, { code: 'request_being_started' }], [500, {}], [502, {}], [504, {}]])(
    'may have begun when the server failed with %s %j: it is withdrawn until that works, and goes on', async (status, more) => {
      withdraws.mockImplementationOnce(() => refused(503)).mockResolvedValueOnce({ run_id: 'r1' } as never);
      const run = askForRun(() => refused(status, more), () => true, onLost);
      await vi.runAllTimersAsync();
      expect(await run).toEqual({ run_id: 'r1' });
      expect(onLost).toHaveBeenCalledTimes(1);
      expect(withdraws).toHaveBeenCalledTimes(2);
    },
  );

  it('does not speak of a lost connection when the server failed and nothing began', async () => {
    withdraws.mockResolvedValue({ run_id: null } as never);
    await expect(askForRun(() => refused(500), () => true, onLost))
      .rejects.toMatchObject({ code: 'request_withdrawn', message: expect.not.stringMatching(/connection/) });
  });

  it('says that nothing began', async () => {
    withdraws.mockResolvedValue({ run_id: null, thread_id: null } as never);
    await expect(askForRun(lost, () => true, onLost)).rejects.toMatchObject({ code: 'request_withdrawn' });
  });

  it('does not know how it stands when it may not be withdrawn', async () => {
    withdraws.mockImplementation(() => refused(404));
    await expect(askForRun(lost, () => true, onLost)).rejects.toBeInstanceOf(TypeError);
  });

  it('is left when nobody waits for it', async () => {
    expect(await askForRun(lost, () => false, onLost)).toBeNull();
    expect(onLost).not.toHaveBeenCalled();
    expect(withdraws).not.toHaveBeenCalled();
  });
});
