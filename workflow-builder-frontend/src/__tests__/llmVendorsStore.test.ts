import { beforeEach, describe, expect, it, vi } from 'vitest';
import { useLLMVendorsStore } from '../stores/llmVendorsStore';
import * as llmVendorsApi from '../api/llmVendors';

vi.mock('../api/llmVendors');

const MOCK_VENDOR = {
  id: 'vendor-1',
  vendor_name: 'openai',
  model_name: 'gpt-4o',
  input_cost_per_million_tokens: 2.5,
  output_cost_per_million_tokens: 10,
  created_at: null,
  updated_at: null,
};

describe('llmVendorsStore', () => {
  beforeEach(() => {
    useLLMVendorsStore.setState({
      vendors: [],
      loading: false,
      error: null,
    });
    vi.clearAllMocks();
  });

  it('fetchVendors loads vendor pricing rows', async () => {
    vi.mocked(llmVendorsApi.listLLMVendors).mockResolvedValue([
      MOCK_VENDOR,
    ]);

    await useLLMVendorsStore.getState().fetchVendors();

    expect(useLLMVendorsStore.getState().vendors).toEqual([MOCK_VENDOR]);
    expect(useLLMVendorsStore.getState().loading).toBe(false);
    expect(useLLMVendorsStore.getState().error).toBeNull();
  });

  it('fetchVendors captures request errors', async () => {
    vi.mocked(llmVendorsApi.listLLMVendors).mockRejectedValue(new Error('Network error'));

    await useLLMVendorsStore.getState().fetchVendors();

    expect(useLLMVendorsStore.getState().error).toBe('Network error');
    expect(useLLMVendorsStore.getState().loading).toBe(false);
  });

  it('createVendor, updateVendor, and deleteVendor keep state in sync', async () => {
    vi.mocked(llmVendorsApi.createLLMVendor).mockResolvedValue(MOCK_VENDOR);
    vi.mocked(llmVendorsApi.updateLLMVendor).mockResolvedValue({
      ...MOCK_VENDOR,
      model_name: 'gpt-4.1',
    });
    vi.mocked(llmVendorsApi.deleteLLMVendor).mockResolvedValue();

    await useLLMVendorsStore.getState().createVendor({
      vendor_name: 'openai',
      model_name: 'gpt-4o',
      input_cost_per_million_tokens: 2.5,
      output_cost_per_million_tokens: 10,
    });
    expect(useLLMVendorsStore.getState().vendors[0].model_name).toBe('gpt-4o');

    await useLLMVendorsStore.getState().updateVendor('vendor-1', {
      model_name: 'gpt-4.1',
    });
    expect(useLLMVendorsStore.getState().vendors[0].model_name).toBe('gpt-4.1');

    await useLLMVendorsStore.getState().deleteVendor('vendor-1');
    expect(useLLMVendorsStore.getState().vendors).toEqual([]);
  });
});
