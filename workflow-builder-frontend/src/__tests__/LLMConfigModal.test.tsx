import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import LLMConfigModal from '../components/modals/LLMConfigModal';
import { asRole } from './asRole';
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
          input_cost_per_million_tokens: 2.5,
          output_cost_per_million_tokens: 10,
        },
        {
          id: 'vendor-2',
          vendor_name: 'anthropic',
          model_name: 'claude-3-5-sonnet',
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
});
