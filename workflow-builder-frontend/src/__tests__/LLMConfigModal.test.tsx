import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import LLMConfigModal from '../components/modals/LLMConfigModal';
import * as vendorsApi from '../api/llmVendors';
import { asRole } from './asRole';
import { CHAT_INFO, IMAGE_INFO, VIDEO_INFO, VIDEO_INFO_NO_SOUND } from './modelInfo';
import { useLLMStore } from '../stores/llmStore';
import { useLLMVendorsStore } from '../stores/llmVendorsStore';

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
const mockOnSelect = vi.fn();
const mockOnClose = vi.fn();
const mockFetchVendors = vi.fn().mockResolvedValue(undefined);

describe('LLMConfigModal', () => {
  beforeEach(() => {
    asRole('Builder');
    vi.clearAllMocks();
    useLLMStore.setState({
      configs: [],
      loading: false,
      error: null,
      fetchConfigs: mockFetchConfigs,
      createConfig: mockCreateConfig,
      updateConfig: vi.fn(),
      testConnection: vi.fn(),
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
  });

  it('resets model options when the vendor changes in create mode', async () => {
    const user = userEvent.setup();
    render(
      <LLMConfigModal
        open
        onClose={mockOnClose}
        onSelect={mockOnSelect}
      />,
    );

    await user.click(screen.getByText('Create New'));
    const vendorSelect = screen.getByLabelText('Vendor Name');
    const modelSelect = screen.getByLabelText('Model Name') as HTMLSelectElement;

    await user.selectOptions(vendorSelect, 'openai');

    await waitFor(() => {
      expect(modelSelect.value).toBe('gpt-4o');
    });

    await user.selectOptions(vendorSelect, 'anthropic');

    await waitFor(() => {
      expect(modelSelect.value).toBe('claude-3-5-sonnet');
    });
  });

  it('preserves a legacy vendor/model pair that is no longer in the catalog', async () => {
    const user = userEvent.setup();
    render(
      <LLMConfigModal
        open
        onClose={mockOnClose}
        onSelect={mockOnSelect}
        current={{
          llm: { vendor_name: 'legacy-vendor', name: 'legacy-model' },
          max_tokens: 2048,
          temperature: 0.2,
        }}
      />,
    );

    await user.click(screen.getByText('Create New'));

    expect((screen.getByLabelText('Vendor Name') as HTMLSelectElement).value).toBe('legacy-vendor');
    expect((screen.getByLabelText('Model Name') as HTMLSelectElement).value).toBe('legacy-model');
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
      updateConfig: vi.fn(),
      testConnection: vi.fn(),
    });

    render(
      <LLMConfigModal
        open
        onClose={mockOnClose}
        onSelect={mockOnSelect}
      />,
    );

    await user.click(screen.getByText('Create New'));
    await user.selectOptions(screen.getByLabelText('Vendor Name'), 'openai');

    expect(screen.getByLabelText('Copy credentials from existing config')).toBeInTheDocument();
  });

  it('sends copy_credentials_from_config_id when source selected', async () => {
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
      updateConfig: vi.fn(),
      testConnection: vi.fn(),
    });

    render(
      <LLMConfigModal
        open
        onClose={mockOnClose}
        onSelect={mockOnSelect}
      />,
    );

    await user.click(screen.getByText('Create New'));
    await user.selectOptions(screen.getByLabelText('Vendor Name'), 'openai');

    const copySelect = screen.getByLabelText('Copy credentials from existing config');
    await user.selectOptions(copySelect, 'cfg-source');

    const apiKeyInput = screen.getByLabelText('API Key (optional)') as HTMLInputElement;
    expect(apiKeyInput.disabled).toBe(true);

    await user.click(screen.getByText('Create & Use'));

    await waitFor(() => {
      expect(mockCreateConfig).toHaveBeenCalledWith(
        expect.objectContaining({
          copy_credentials_from_config_id: 'cfg-source',
        }),
      );
    });
  });

  it('creates a config from the selected vendor/model pair', async () => {
    const user = userEvent.setup();
    render(
      <LLMConfigModal
        open
        onClose={mockOnClose}
        onSelect={mockOnSelect}
      />,
    );

    await user.click(screen.getByText('Create New'));
    await user.selectOptions(screen.getByLabelText('Vendor Name'), 'anthropic');
    await user.click(screen.getByText('Create & Use'));

    await waitFor(() => {
      expect(mockCreateConfig).toHaveBeenCalledWith({
        vendor_name: 'anthropic',
        name: 'claude-3-5-sonnet',
        type: 'read_only',
        status: 'production',
        api_key: null,
        base_url: null,
        notes: null,
        max_tokens: 4096,
        temperature: 0,
      });
      expect(mockOnSelect).toHaveBeenCalled();
      expect(mockOnClose).toHaveBeenCalled();
    });
  });

  it('keeps what was chosen when the list of vendors arrives late', async () => {
    const user = userEvent.setup();
    const { vendors } = useLLMVendorsStore.getState();
    useLLMVendorsStore.setState({ vendors: [] });
    useLLMStore.setState({ configs: [{
      id: 'cfg-9', vendor_name: 'openai', name: 'gpt-4o', type: 'read_only', status: 'production',
      max_tokens: 4096, temperature: 0, has_api_key: true, base_url: null, notes: null,
    }] as never });
    render(<LLMConfigModal open onClose={mockOnClose} onSelect={mockOnSelect} />);
    await user.selectOptions(screen.getByRole('combobox', { name: 'LLM Configuration' }), 'cfg-9');

    act(() => useLLMVendorsStore.setState({ vendors }));

    await user.click(screen.getByRole('button', { name: 'Use Config' }));
    expect(mockOnSelect).toHaveBeenCalledWith(expect.objectContaining({ config_id: 'cfg-9' }));
  });

  describe('with an image or video model', () => {
    const modelInfo = vi.spyOn(vendorsApi, 'getModelInfo');
    const IMAGE_CONFIG = {
      id: 'cfg-i', vendor_name: 'openrouter', name: 'maker/image', type: 'image_generation' as const, status: 'production' as const,
      max_tokens: 4096, temperature: 0, has_api_key: true, base_url: null, notes: null,
    };
    const VIDEO_CONFIG = { ...IMAGE_CONFIG, id: 'cfg-v', name: 'maker/video', type: 'video' as const };
    const LLM = { llm: { vendor_name: 'openrouter', name: 'maker/image' }, max_tokens: 4096, temperature: 0, config_id: 'cfg-i' };
    const configField = () => screen.getByRole('combobox', { name: 'LLM Configuration' });
    const use = () => screen.getByRole('button', { name: 'Use Config' });
    const field = (name: string) => screen.findByRole('combobox', { name }, { timeout: 2000 });

    beforeEach(() => {
      modelInfo.mockImplementation(async (_vendor, modality) => (modality === 'video' ? VIDEO_INFO : IMAGE_INFO));
      const costs = { vendor_name: 'openrouter', input_cost_per_million_tokens: 0, output_cost_per_million_tokens: 0 };
      useLLMStore.setState({ configs: [IMAGE_CONFIG, VIDEO_CONFIG] });
      useLLMVendorsStore.setState({
        vendors: [
          { ...costs, id: 'v-i', model_name: 'maker/image', modality: 'image', allowed_types: ['image_generation'] },
          { ...costs, id: 'v-v', model_name: 'maker/video', modality: 'video', allowed_types: ['video'] },
        ],
      });
    });

    const show = (props: object = {}) => {
      render(<LLMConfigModal open onClose={mockOnClose} onSelect={mockOnSelect} {...props} />);
      return userEvent.setup();
    };

    it('starts with the cheapest options, shows the price live, and saves them', async () => {
      const user = show();
      await user.selectOptions(configField(), 'cfg-i');
      expect(await field('Resolution')).toHaveValue('1K');
      expect(screen.getByText('About $0.01125 per image')).toBeInTheDocument();

      await user.selectOptions(await field('Resolution'), '2K');
      expect(screen.getByText('About $0.0225 per image')).toBeInTheDocument();
      await user.click(use());
      expect(mockOnSelect).toHaveBeenCalledWith({ ...LLM, media_options: { resolution: '2K' } });
    });

    it('opens with the saved options of the agent', async () => {
      show({ current: { ...LLM, media_options: { resolution: '2K' } } });
      expect(configField()).toHaveValue('cfg-i');
      expect(await field('Resolution')).toHaveValue('2K');
    });

    it('asks to choose again when the model no longer offers a saved value', async () => {
      const user = show({ current: { ...LLM, media_options: { resolution: '8K' } } });
      const resolution = await field('Resolution');
      expect(resolution).toBeInvalid();
      expect(resolution).toHaveAccessibleDescription('8K is not offered any more. Choose another one.');
      expect(use()).toBeDisabled();
      await user.selectOptions(resolution, '1K');
      expect(resolution).toBeValid();
      await user.click(use());
      expect(mockOnSelect).toHaveBeenCalledWith(expect.objectContaining({ media_options: {} }));
    });

    it('still marks it after another config was looked at', async () => {
      const user = show({ current: { ...LLM, media_options: { resolution: '8K' } } });
      await user.selectOptions(await field('Resolution'), '1K');
      await user.selectOptions(configField(), 'cfg-v');
      await field('Sound');
      await user.selectOptions(configField(), 'cfg-i');
      expect(use()).toBeDisabled();
      expect(await field('Resolution')).toBeInvalid();
      expect(use()).toBeDisabled();
    });

    it('does not bring saved options back when another config was looked at and they cannot be checked', async () => {
      const user = show({ current: { ...LLM, media_options: { resolution: '8K' } } });
      await field('Resolution');
      await user.selectOptions(configField(), 'cfg-v');
      await field('Sound');
      modelInfo.mockRejectedValue(new Error('offline'));
      await user.selectOptions(configField(), 'cfg-i');
      expect(await screen.findByText(/could not be loaded/i, {}, { timeout: 2000 })).toBeInTheDocument();
      expect(screen.queryByText('Resolution: 8K')).not.toBeInTheDocument();
      await user.click(use());
      expect(mockOnSelect).toHaveBeenCalledWith({ ...LLM, media_options: {} });
    });

    it('has nothing to choose, and lets go of old options, for a vendor without a list', async () => {
      modelInfo.mockResolvedValue({ ...IMAGE_INFO, found: null, has_list: false, options: [], prices: [] });
      const user = show({ current: { ...LLM, media_options: { resolution: '8K' } } });
      expect(await screen.findByText('This vendor has no options to choose.', {}, { timeout: 2000 })).toBeInTheDocument();
      expect(screen.queryByRole('button', { name: 'Try again' })).not.toBeInTheDocument();
      expect(screen.queryByText('Resolution: 8K')).not.toBeInTheDocument();
      await user.click(use());
      expect(mockOnSelect).toHaveBeenCalledWith({ ...LLM, media_options: {} });
    });

    it('does not offer to try again for a model that the vendor does not list', async () => {
      modelInfo.mockResolvedValue({ ...IMAGE_INFO, found: false, options: [], prices: [] });
      show({ current: LLM });
      expect(await screen.findByText(/does not list this model/, {}, { timeout: 2000 })).toBeInTheDocument();
      expect(screen.queryByRole('button', { name: 'Try again' })).not.toBeInTheDocument();
    });

    it('says that each message draws a new picture, for an image model only', async () => {
      const NOTE = 'Each message draws a new picture. Earlier pictures are not edited.';
      const user = show({ current: LLM });
      expect(screen.getByText(NOTE)).toBeInTheDocument();
      await user.selectOptions(configField(), 'cfg-v');
      expect(screen.queryByText(NOTE)).not.toBeInTheDocument();
    });

    it('keeps the saved options when they cannot be loaded, and asks again', async () => {
      modelInfo.mockRejectedValueOnce(new Error('offline'));
      const media_options = { resolution: '8K' };
      const user = show({ current: { ...LLM, media_options } });
      expect(await screen.findByText(/options of this model could not be loaded/i, {}, { timeout: 2000 })).toBeInTheDocument();
      expect(screen.getByText('Resolution: 8K')).toBeInTheDocument();
      await user.click(use());
      expect(mockOnSelect).toHaveBeenCalledWith({ ...LLM, media_options });

      await user.click(screen.getByRole('button', { name: 'Try again' }));
      expect(await field('Resolution')).toBeInvalid();
    });

    it('lets an agent use a video model, with its options, its price, and what to expect', async () => {
      const user = show();
      await user.selectOptions(configField(), 'cfg-v');
      expect(screen.getByText('A video takes a few minutes. Each message makes a new one.')).toBeInTheDocument();
      expect(await field('Length in seconds')).toHaveValue('5');
      expect(screen.getByText('About $0.35 per video')).toBeInTheDocument();
      await user.selectOptions(await field('Sound'), 'On');
      expect(screen.getByText('About $0.50 per video')).toBeInTheDocument();
      await user.click(use());
      expect(mockOnSelect).toHaveBeenCalledWith(expect.objectContaining({
        config_id: 'cfg-v', media_options: { generate_audio: true },
      }));
    });

    it('lets go of a saved sound that the model does not offer, and still shows the price', async () => {
      modelInfo.mockResolvedValue(VIDEO_INFO_NO_SOUND);
      const user = show({ current: { ...LLM, config_id: 'cfg-v', media_options: { duration: 6, generate_audio: true } } });
      expect(await field('Length in seconds')).toHaveValue('6');
      expect(screen.queryByText(/Sound/)).not.toBeInTheDocument();
      expect(screen.getByText('About $0.60 per video')).toBeInTheDocument();
      await user.click(use());
      expect(mockOnSelect).toHaveBeenCalledWith(expect.objectContaining({ config_id: 'cfg-v', media_options: { duration: 6 } }));
    });

    it('creates an image config without tokens, and uses it with the chosen options', async () => {
      mockCreateConfig.mockResolvedValueOnce({ ...IMAGE_CONFIG, id: 'cfg-new' });
      const user = show();
      await user.click(screen.getByText('Create New'));
      expect(screen.getByLabelText('Type')).toBeDisabled();
      expect(screen.getByLabelText('Type')).toHaveValue('image_generation');
      expect(screen.queryByLabelText('Max Tokens')).not.toBeInTheDocument();
      await user.selectOptions(await field('Resolution'), '2K');
      await user.click(screen.getByText('Create & Use'));
      expect(mockCreateConfig.mock.calls[0][0]).not.toHaveProperty('max_tokens');
      await waitFor(() => expect(mockOnSelect).toHaveBeenCalledWith(expect.objectContaining({
        config_id: 'cfg-new', media_options: { resolution: '2K' },
      })));
    });

    it.each(['embedding', 'ocr', 'audio', 'decision'] as const)('nor is a model of type %s offered to a step that needs a chat model', async (type) => {
      useLLMStore.setState({ configs: [{ ...IMAGE_CONFIG, type }] });
      useLLMVendorsStore.setState({ vendors: [{ ...useLLMVendorsStore.getState().vendors[0], modality: type, allowed_types: [type] }] });
      const user = show({ chatOnly: true });
      expect(within(configField()).queryByRole('option', { name: /maker/ })).not.toBeInTheDocument();
      await user.click(screen.getByText('Create New'));
      expect(screen.getByText('This step needs a chat model.')).toBeInTheDocument();
      expect(screen.getByText('Create & Use')).toBeDisabled();
    });

    it('is not offered to a step that needs a chat model', async () => {
      show({ chatOnly: true });
      expect(within(configField()).queryByRole('option', { name: /maker/ })).not.toBeInTheDocument();
      await userEvent.click(screen.getByText('Create New'));
      expect(screen.getByText('This step needs a chat model.')).toBeInTheDocument();
      expect(screen.getByText('Create & Use')).toBeDisabled();
    });
  });
});
