import { describe, it, expect, vi, beforeEach } from 'vitest';
import apiClient from '../client';
import { fetchWorkflowAvgDuration } from '../observability';

vi.mock('../client', () => ({
  default: {
    get: vi.fn(),
  },
}));

describe('fetchWorkflowAvgDuration', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('calls the correct endpoint', async () => {
    const mockData = { workflow_id: 'wf-1', avg_duration_ms: 450000, sample_count: 12 };
    (apiClient.get as ReturnType<typeof vi.fn>).mockResolvedValue({ data: mockData });

    const result = await fetchWorkflowAvgDuration('wf-1');

    expect(apiClient.get).toHaveBeenCalledWith(
      '/observability/workflows/wf-1/avg-duration',
      { params: { days: 7 } },
    );
    expect(result.avg_duration_ms).toBe(450000);
    expect(result.sample_count).toBe(12);
  });

  it('supports custom days parameter', async () => {
    const mockData = { workflow_id: 'wf-2', avg_duration_ms: null, sample_count: 0 };
    (apiClient.get as ReturnType<typeof vi.fn>).mockResolvedValue({ data: mockData });

    await fetchWorkflowAvgDuration('wf-2', 30);

    expect(apiClient.get).toHaveBeenCalledWith(
      '/observability/workflows/wf-2/avg-duration',
      { params: { days: 30 } },
    );
  });
});
