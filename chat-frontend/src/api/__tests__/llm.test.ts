import { listLLMConfigs } from '../llm';
import apiClient from '../client';

vi.mock('../client', () => ({
  default: { get: vi.fn() },
}));

const mockedGet = vi.mocked(apiClient.get);

describe('listLLMConfigs', () => {
  afterEach(() => vi.resetAllMocks());

  it('calls GET /llm/configs', async () => {
    mockedGet.mockResolvedValue({ data: [] });

    await listLLMConfigs();

    expect(mockedGet).toHaveBeenCalledWith('/llm/configs');
  });

  it('maps backend response to frontend LLMConfig shape', async () => {
    mockedGet.mockResolvedValue({
      data: [
        {
          id: 'cfg-1',
          vendor_name: 'openai',
          name: 'gpt-4o',
          type: 'read_only',
          status: 'production',
          max_tokens: 4096,
          temperature: 0.0,
          has_api_key: true,
          base_url: null,
          notes: 'Primary stack',
        },
        {
          id: 'cfg-2',
          vendor_name: 'anthropic',
          name: 'claude-3-opus',
          type: 'read_only',
          status: 'production',
          max_tokens: 8192,
          temperature: 0.5,
          has_api_key: false,
          base_url: 'https://custom.api',
        },
      ],
    });

    const configs = await listLLMConfigs();

    expect(configs).toEqual([
      { id: 'cfg-1', name: 'openai', provider: 'openai', model: 'gpt-4o' },
      { id: 'cfg-2', name: 'anthropic', provider: 'anthropic', model: 'claude-3-opus' },
    ]);
  });

  it('returns empty array when backend returns no configs', async () => {
    mockedGet.mockResolvedValue({ data: [] });

    const configs = await listLLMConfigs();

    expect(configs).toEqual([]);
  });
});
