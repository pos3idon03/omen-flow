import { describe, it, expect, vi, beforeEach } from 'vitest';
import { pollEvaluation } from '../api/evaluations';
import apiClient from '../api/client';

vi.mock('../api/client', () => ({
  default: {
    get: vi.fn(),
  },
}));

const mockGet = apiClient.get as ReturnType<typeof vi.fn>;

describe('pollEvaluation', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('returns completed evaluation immediately', async () => {
    const evaluation = {
      thread_id: 't1',
      trace_id: 'abc',
      overall_score: 0.9,
      dimensions: [{ name: 'Accuracy', score: 0.9, explanation: 'Good' }],
      path_taken: ['a', 'b'],
      status: 'completed' as const,
    };
    mockGet.mockResolvedValueOnce({ data: evaluation });

    const result = await pollEvaluation('t1', 1, 10);

    expect(result).not.toBeNull();
    expect(result!.status).toBe('completed');
    expect(result!.overallScore).toBe(0.9);
  });

  it('polls until evaluation completes', async () => {
    const pending = {
      thread_id: 't1',
      trace_id: null,
      overall_score: null,
      dimensions: [],
      path_taken: ['a'],
      status: 'pending' as const,
    };
    const completed = {
      ...pending,
      overall_score: 0.85,
      status: 'completed' as const,
    };

    mockGet
      .mockResolvedValueOnce({ data: pending })
      .mockResolvedValueOnce({ data: completed });

    const result = await pollEvaluation('t1', 3, 10);

    expect(result).not.toBeNull();
    expect(result!.status).toBe('completed');
    expect(mockGet).toHaveBeenCalledTimes(2);
  });

  it('returns null after max attempts', async () => {
    const pending = {
      thread_id: 't1',
      trace_id: null,
      overall_score: null,
      dimensions: [],
      path_taken: [],
      status: 'pending' as const,
    };

    mockGet.mockResolvedValue({ data: pending });

    const result = await pollEvaluation('t1', 2, 10);

    expect(result).toBeNull();
  });

  it('returns failed evaluation', async () => {
    const failed = {
      thread_id: 't1',
      trace_id: 'abc',
      overall_score: null,
      dimensions: [],
      path_taken: ['a'],
      status: 'failed' as const,
    };
    mockGet.mockResolvedValueOnce({ data: failed });

    const result = await pollEvaluation('t1', 1, 10);

    expect(result).not.toBeNull();
    expect(result!.status).toBe('failed');
  });
});
