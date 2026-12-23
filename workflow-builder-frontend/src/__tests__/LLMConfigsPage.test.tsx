import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import LLMConfigsPage from '../pages/LLMConfigsPage';
import * as llmApi from '../api/llm';
import * as vendorsApi from '../api/llmVendors';
import { asRole } from './asRole';
import { CHAT_INFO, IMAGE_INFO } from './modelInfo';
import { useLLMStore } from '../stores/llmStore';
import { useLLMVendorsStore } from '../stores/llmVendorsStore';
import { useUIStore } from '../stores/uiStore';

const mockFetchConfigs = vi.fn().mockResolvedValue(undefined);
const mockCreateConfig = vi.fn().mockResolvedValue({
  id: 'cfg-1',
  vendor_name: 'anthropic',
  name: 'claude-3-5-sonnet',
  type: 'read_only',
  status: 'production',
  max_tokens: 4096,
  temperature: 0,
  has_api_key: false,
  base_url: null,
  notes: null,
});
const mockUpdateConfig = vi.fn().mockResolvedValue(undefined);
const mockDeleteConfig = vi.fn().mockResolvedValue(undefined);
const mockTestConnection = vi.fn();
const mockFetchVendors = vi.fn().mockResolvedValue(undefined);
const mockAddToast = vi.fn();

describe('LLMConfigsPage', () => {
  beforeEach(() => {
    asRole('Builder');
    vi.clearAllMocks();
    useLLMStore.setState({
      configs: [],
      loading: false,
      error: null,
      fetchConfigs: mockFetchConfigs,
      createConfig: mockCreateConfig,
      updateConfig: mockUpdateConfig,
      deleteConfig: mockDeleteConfig,
      testConnection: mockTestConnection,
    });
    useLLMVendorsStore.setState({
      vendors: [
        {
          id: 'vendor-1',
          vendor_name: 'openai',
          model_name: 'gpt-4o',
          modality: 'chat',
          allowed_types: CHAT_INFO.allowed_types,
          input_cost_per_million_tokens: 2.5,
          output_cost_per_million_tokens: 10,
        },
        {
          id: 'vendor-2',
          vendor_name: 'openai',
          model_name: 'gpt-4.1',
          modality: 'chat',
          allowed_types: CHAT_INFO.allowed_types,
          input_cost_per_million_tokens: 3,
          output_cost_per_million_tokens: 12,
        },
        {
          id: 'vendor-3',
          vendor_name: 'anthropic',
          model_name: 'claude-3-5-sonnet',
          modality: 'chat',
          allowed_types: CHAT_INFO.allowed_types,
          input_cost_per_million_tokens: 3,
          output_cost_per_million_tokens: 15,
        },
      ],
      loading: false,
      error: null,
      fetchVendors: mockFetchVendors,
    });
    useUIStore.setState({
      addToast: mockAddToast,
    });
  });

  it('filters model options by selected vendor when creating a config', async () => {
    const user = userEvent.setup();
    render(<LLMConfigsPage />);

    await user.click(screen.getByText('New Config'));

    const vendorSelect = screen.getByLabelText('Vendor Name');
    const modelSelect = screen.getByLabelText('Model Name') as HTMLSelectElement;

    expect((vendorSelect as HTMLSelectElement).value).toBe('anthropic');
    expect(modelSelect.value).toBe('claude-3-5-sonnet');

    await user.selectOptions(vendorSelect, 'openai');

    await waitFor(() => {
      expect(modelSelect.value).toBe('gpt-4.1');
    });
  });

  it('sets up Jev of TypeSafe as a decision model, at TypeSafe or another host of its API', async () => {
    useLLMVendorsStore.setState({
      vendors: [
        ...useLLMVendorsStore.getState().vendors,
        { id: 'vendor-4', vendor_name: 'typesafe', model_name: 'jev-latest', modality: 'decision', allowed_types: ['decision'], input_cost_per_million_tokens: 0, output_cost_per_million_tokens: 0 },
      ],
    });
    const user = userEvent.setup();
    render(<LLMConfigsPage />);
    await user.click(screen.getByText('New Config'));

    await user.selectOptions(screen.getByLabelText('Vendor Name'), 'typesafe');

    expect((screen.getByLabelText('Type') as HTMLSelectElement).value).toBe('decision');
    const baseUrl = screen.getByLabelText('Base URL');
    expect(baseUrl).toHaveAttribute('placeholder', 'Empty for api.typesafe.ai');
    expect(screen.getByText(/another host of the System One API, such as Azure AI Foundry/)).toBeInTheDocument();

    await user.type(baseUrl, 'https://my-foundry.example.com/typesafe');
    await user.click(screen.getByRole('button', { name: 'Create' }));

    await waitFor(() => expect(mockCreateConfig).toHaveBeenCalledWith(expect.objectContaining({
      vendor_name: 'typesafe', name: 'jev-latest', type: 'decision', base_url: 'https://my-foundry.example.com/typesafe',
    })));
  });

  it('shows a passed connection test as a success', async () => {
    useLLMStore.setState({ configs: [await mockCreateConfig()] });
    mockTestConnection.mockResolvedValue({ status: 'ok', message: 'Connection successful', latency_ms: 12 });
    render(<LLMConfigsPage />);

    await userEvent.setup().click(screen.getByRole('button', { name: 'Test' }));

    await waitFor(() => expect(mockAddToast).toHaveBeenCalledWith('ok: Connection successful (12ms)', 'success'));
  });

  it('disables creation when the vendor catalog is empty', async () => {
    const user = userEvent.setup();
    useLLMVendorsStore.setState({ vendors: [] });
    render(<LLMConfigsPage />);

    await user.click(screen.getByText('New Config'));

    expect(
      screen.getByText(/Add at least one entry in `LLM Vendors` before creating an LLM config\./),
    ).toBeInTheDocument();
    expect(screen.getByText('Create')).toBeDisabled();
  });

  it('shows confirmation modal and deletes config when confirmed', async () => {
    const user = userEvent.setup();
    useLLMStore.setState({
      configs: [
        {
          id: 'cfg-1',
          vendor_name: 'openai',
          name: 'gpt-4o',
          type: 'read_only',
          status: 'production',
          max_tokens: 4096,
          temperature: 0,
          has_api_key: true,
          base_url: null,
          notes: null,
        },
      ],
      loading: false,
      error: null,
      fetchConfigs: mockFetchConfigs,
      createConfig: mockCreateConfig,
      updateConfig: mockUpdateConfig,
      deleteConfig: mockDeleteConfig,
      testConnection: mockTestConnection,
    });

    render(<LLMConfigsPage />);

    const deleteButtons = screen.getAllByRole('button').filter(
      (btn) => btn.querySelector('svg.lucide-trash-2') || btn.innerHTML.includes('trash'),
    );
    expect(deleteButtons.length).toBeGreaterThan(0);
    await user.click(deleteButtons[0]);

    expect(screen.getByText('Delete LLM Config')).toBeInTheDocument();
    expect(screen.getByText(/Are you sure you want to delete/)).toBeInTheDocument();

    await user.click(screen.getByText('Delete'));

    await waitFor(() => {
      expect(mockDeleteConfig).toHaveBeenCalledWith('cfg-1');
    });
    expect(mockAddToast).toHaveBeenCalledWith('LLM config deleted', 'success');
  });

  it('closes delete confirmation modal on cancel', async () => {
    const user = userEvent.setup();
    useLLMStore.setState({
      configs: [
        {
          id: 'cfg-1',
          vendor_name: 'openai',
          name: 'gpt-4o',
          type: 'read_only',
          status: 'production',
          max_tokens: 4096,
          temperature: 0,
          has_api_key: true,
          base_url: null,
          notes: null,
        },
      ],
      loading: false,
      error: null,
      fetchConfigs: mockFetchConfigs,
      createConfig: mockCreateConfig,
      updateConfig: mockUpdateConfig,
      deleteConfig: mockDeleteConfig,
      testConnection: mockTestConnection,
    });

    render(<LLMConfigsPage />);

    const deleteButtons = screen.getAllByRole('button').filter(
      (btn) => btn.querySelector('svg.lucide-trash-2') || btn.innerHTML.includes('trash'),
    );
    await user.click(deleteButtons[0]);

    expect(screen.getByText('Delete LLM Config')).toBeInTheDocument();

    await user.click(screen.getByText('Cancel'));

    await waitFor(() => {
      expect(screen.queryByText('Delete LLM Config')).not.toBeInTheDocument();
    });
    expect(mockDeleteConfig).not.toHaveBeenCalled();
  });

  it('shows standard API key input for vertex_ai vendor', async () => {
    const user = userEvent.setup();
    useLLMVendorsStore.setState({
      vendors: [
        {
          id: 'vendor-v1',
          vendor_name: 'vertex_ai',
          model_name: 'gemini-2.5-flash',
          modality: 'chat',
          allowed_types: CHAT_INFO.allowed_types,
          input_cost_per_million_tokens: 0,
          output_cost_per_million_tokens: 0,
        },
      ],
      loading: false,
      error: null,
      fetchVendors: mockFetchVendors,
    });

    render(<LLMConfigsPage />);
    await user.click(screen.getByText('New Config'));

    expect(screen.getByLabelText('API Key (optional)')).toBeInTheDocument();
  });

  it('shows copy credentials dropdown when configs with keys exist', async () => {
    const user = userEvent.setup();
    useLLMStore.setState({
      configs: [
        {
          id: 'cfg-with-key',
          vendor_name: 'openai',
          name: 'gpt-4o',
          type: 'read_only',
          status: 'production',
          max_tokens: 4096,
          temperature: 0,
          has_api_key: true,
          base_url: null,
          notes: null,
        },
      ],
      loading: false,
      error: null,
      fetchConfigs: mockFetchConfigs,
      createConfig: mockCreateConfig,
      updateConfig: mockUpdateConfig,
      deleteConfig: mockDeleteConfig,
      testConnection: mockTestConnection,
    });

    render(<LLMConfigsPage />);
    await user.click(screen.getByText('New Config'));
    await user.selectOptions(screen.getByLabelText('Vendor Name'), 'openai');

    expect(screen.getByLabelText('Copy credentials from existing config')).toBeInTheDocument();
  });

  it('does not show copy credentials dropdown when no configs have keys', async () => {
    const user = userEvent.setup();
    useLLMStore.setState({
      configs: [
        {
          id: 'cfg-no-key',
          vendor_name: 'openai',
          name: 'gpt-4o',
          type: 'read_only',
          status: 'production',
          max_tokens: 4096,
          temperature: 0,
          has_api_key: false,
          base_url: null,
          notes: null,
        },
      ],
      loading: false,
      error: null,
      fetchConfigs: mockFetchConfigs,
      createConfig: mockCreateConfig,
      updateConfig: mockUpdateConfig,
      deleteConfig: mockDeleteConfig,
      testConnection: mockTestConnection,
    });

    render(<LLMConfigsPage />);
    await user.click(screen.getByText('New Config'));

    expect(screen.queryByLabelText('Copy credentials from existing config')).not.toBeInTheDocument();
  });

  it('sends copy_credentials_from_config_id when source config selected', async () => {
    const user = userEvent.setup();
    useLLMStore.setState({
      configs: [
        {
          id: 'cfg-source',
          vendor_name: 'openai',
          name: 'gpt-4o',
          type: 'read_only',
          status: 'production',
          max_tokens: 4096,
          temperature: 0,
          has_api_key: true,
          base_url: null,
          notes: null,
        },
      ],
      loading: false,
      error: null,
      fetchConfigs: mockFetchConfigs,
      createConfig: mockCreateConfig,
      updateConfig: mockUpdateConfig,
      deleteConfig: mockDeleteConfig,
      testConnection: mockTestConnection,
    });

    render(<LLMConfigsPage />);
    await user.click(screen.getByText('New Config'));
    await user.selectOptions(screen.getByLabelText('Vendor Name'), 'openai');

    const copySelect = screen.getByLabelText('Copy credentials from existing config');
    await user.selectOptions(copySelect, 'cfg-source');

    const apiKeyInput = screen.getByLabelText('API Key (optional)') as HTMLInputElement;
    expect(apiKeyInput.disabled).toBe(true);

    await user.click(screen.getByText('Create'));

    await waitFor(() => {
      expect(mockCreateConfig).toHaveBeenCalledWith(
        expect.objectContaining({
          copy_credentials_from_config_id: 'cfg-source',
        }),
      );
    });
  });

  it('submits api_key for vertex_ai create', async () => {
    const user = userEvent.setup();
    useLLMVendorsStore.setState({
      vendors: [
        {
          id: 'vendor-v2',
          vendor_name: 'vertex_ai',
          model_name: 'gemini-2.5-flash',
          modality: 'chat',
          allowed_types: CHAT_INFO.allowed_types,
          input_cost_per_million_tokens: 0,
          output_cost_per_million_tokens: 0,
        },
      ],
      loading: false,
      error: null,
      fetchVendors: mockFetchVendors,
    });

    render(<LLMConfigsPage />);
    await user.click(screen.getByText('New Config'));

    const apiKeyValue = 'AIzaSyVertex_test_key_12345';
    fireEvent.change(screen.getByLabelText('API Key (optional)'), {
      target: { value: apiKeyValue },
    });
    await user.click(screen.getByText('Create'));

    await waitFor(() => {
      expect(mockCreateConfig).toHaveBeenCalledWith(
        expect.objectContaining({
          vendor_name: 'vertex_ai',
          api_key: apiKeyValue,
        }),
      );
    });
  });

  describe('the type of a config', () => {
    const VIDEO_CONFIG = {
      id: 'cfg-v', vendor_name: 'openrouter', name: 'maker/video', type: 'video' as const, status: 'production' as const,
      max_tokens: 4096, temperature: 0, has_api_key: true, base_url: null, notes: null,
    };
    const IMAGE_CONFIG = { ...VIDEO_CONFIG, id: 'cfg-i', name: 'maker/image', type: 'image_generation' as const };
    const typeField = () => screen.getByLabelText('Type');
    const offered = () => within(typeField()).getAllByRole('option').map((o) => (o as HTMLOptionElement).value);

    beforeEach(() => {
      const costs = { vendor_name: 'openrouter', input_cost_per_million_tokens: 0, output_cost_per_million_tokens: 0 };
      useLLMVendorsStore.setState({
        vendors: [
          { ...costs, id: 'v-chat', model_name: 'maker/chat', modality: 'chat', allowed_types: CHAT_INFO.allowed_types },
          { ...costs, id: 'v-image', model_name: 'maker/image', modality: 'image', allowed_types: ['image_generation'], free_test: true },
          { ...costs, id: 'v-video', model_name: 'maker/video', modality: 'video', allowed_types: ['video'], free_test: true },
        ],
      });
    });

    async function openNew(model: string) {
      const user = userEvent.setup();
      render(<LLMConfigsPage />);
      await user.click(screen.getByText('New Config'));
      await user.selectOptions(screen.getByLabelText('Model Name'), model);
      return user;
    }

    it('is only one that the vendor entry allows, and starts as the first', async () => {
      const user = await openNew('maker/chat');
      expect(offered()).toEqual(['read_only', 'reasoning', 'vision', 'code', 'action']);
      expect(typeField()).toHaveAccessibleDescription('The types follow the modality in LLM Vendors.');
      await user.selectOptions(typeField(), 'vision');
      await user.click(screen.getByRole('button', { name: 'Create' }));
      expect(mockCreateConfig).toHaveBeenCalledWith(expect.objectContaining({ type: 'vision', max_tokens: 4096, temperature: 0 }));
    });

    it('of a video model is fixed, says why, and asks for no tokens or temperature', async () => {
      const user = await openNew('maker/video');
      expect(typeField()).toHaveValue('video');
      expect(typeField()).toBeDisabled();
      expect(typeField()).toHaveAccessibleDescription('Set by the vendor entry: this is a video model.');
      expect(screen.queryByLabelText('Max Tokens')).not.toBeInTheDocument();
      expect(screen.queryByLabelText('Temperature')).not.toBeInTheDocument();

      await user.click(screen.getByRole('button', { name: 'Create' }));
      const sent = mockCreateConfig.mock.calls[0][0];
      expect(sent).toMatchObject({ name: 'maker/video', type: 'video' });
      expect(sent).not.toHaveProperty('max_tokens');
      expect(sent).not.toHaveProperty('temperature');
    });

    it('that is no longer allowed is kept until the person changes it', async () => {
      useLLMStore.setState({ configs: [{ ...VIDEO_CONFIG, type: 'read_only' }] });
      const user = userEvent.setup();
      render(<LLMConfigsPage />);
      await user.click(screen.getByLabelText('Edit openrouter / maker/video'));
      expect(typeField()).toHaveValue('read_only');
      expect(typeField()).toBeEnabled();
      expect(typeField()).toHaveAccessibleDescription(/no longer allows this type/);
      expect(offered()).toEqual(['read_only', 'video']);

      await user.selectOptions(typeField(), 'video');
      await user.click(screen.getByRole('button', { name: 'Update' }));
      expect(mockUpdateConfig).toHaveBeenCalledWith('cfg-v', expect.objectContaining({ type: 'video' }));
    });

    it('shows no temperature or tokens of an image or video config in the table', () => {
      useLLMStore.setState({ configs: [VIDEO_CONFIG] });
      render(<LLMConfigsPage />);
      const row = screen.getByRole('row', { name: /maker\/video/ });
      expect(within(row).getAllByRole('cell', { name: '-' })).toHaveLength(2);
      expect(within(row).queryByText('4096')).not.toBeInTheDocument();
    });

    it('says that the test of an image model costs an image when its entry has no free test', () => {
      useLLMStore.setState({ configs: [IMAGE_CONFIG] });
      useLLMVendorsStore.setState({ vendors: useLLMVendorsStore.getState().vendors.map((v) => ({ ...v, free_test: undefined })) });
      render(<LLMConfigsPage />);
      expect(screen.getByRole('button', { name: 'Test' }))
        .toHaveAccessibleDescription('Makes one image, which the provider charges for.');
    });

    it('says that the test of an image or video config is free when its entry says so', () => {
      useLLMStore.setState({ configs: [VIDEO_CONFIG] });
      render(<LLMConfigsPage />);
      expect(screen.getByRole('button', { name: 'Test (free)' }))
        .toHaveAccessibleDescription('Checks the key and the model. Nothing is generated.');
      expect(screen.queryByRole('button', { name: 'Make a sample' })).not.toBeInTheDocument();
    });

    describe('Make a sample', () => {
      const modelInfo = vi.spyOn(vendorsApi, 'getModelInfo');
      const sample = vi.spyOn(llmApi, 'makeSampleImage');
      const PIXEL = 'data:image/png;base64,iVBORw0KGgo=';

      async function ask() {
        useLLMStore.setState({ configs: [IMAGE_CONFIG] });
        const user = userEvent.setup();
        render(<LLMConfigsPage />);
        await user.click(screen.getByRole('button', { name: 'Make a sample' }));
        return user;
      }

      it('shows the price first, and makes the image only when it is confirmed', async () => {
        modelInfo.mockResolvedValue(IMAGE_INFO);
        sample.mockResolvedValue({ image: PIXEL, cost_usd: 0.0112, latency_ms: 2100 });
        const user = await ask();
        expect(await screen.findByText(/About \$0\.01125 per image/, {}, { timeout: 2000 })).toBeInTheDocument();
        expect(sample).not.toHaveBeenCalled();

        await user.click(screen.getByRole('button', { name: 'Make one image' }));
        expect(await screen.findByRole('img', { name: /sample/i })).toHaveAttribute('src', PIXEL);
        expect(screen.getByText(/It cost \$0\.0112/)).toBeInTheDocument();
        expect(sample).toHaveBeenCalledTimes(1);
        expect(sample).toHaveBeenCalledWith('cfg-i');
      });

      it('says when the price is not known, and makes nothing on Cancel', async () => {
        modelInfo.mockRejectedValue(new Error('offline'));
        const user = await ask();
        expect(await screen.findByText(/The price is not known/, {}, { timeout: 2000 })).toBeInTheDocument();
        await user.click(screen.getByRole('button', { name: 'Cancel' }));
        expect(sample).not.toHaveBeenCalled();
      });

      it('shows why it failed, and what a lost connection may mean', async () => {
        modelInfo.mockResolvedValue(IMAGE_INFO);
        sample.mockRejectedValueOnce(Object.assign(new Error('The key is wrong.'), { status: 422 }));
        const user = await ask();
        const make = () => screen.getByRole('button', { name: 'Make one image' });
        await waitFor(() => expect(make()).toBeEnabled(), { timeout: 2000 });
        await user.click(make());
        expect(await screen.findByRole('alert')).toHaveTextContent('The key is wrong.');

        sample.mockRejectedValueOnce(Object.assign(new Error('Network Error'), { code: 'ERR_NETWORK' }));
        await user.click(make());
        await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent(/may still be at work/));
      });
    });
  });
});
