import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import LLMConfigsPage from '../pages/LLMConfigsPage';
import { asRole } from './asRole';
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
          input_cost_per_million_tokens: 2.5,
          output_cost_per_million_tokens: 10,
        },
        {
          id: 'vendor-2',
          vendor_name: 'openai',
          model_name: 'gpt-4.1',
          input_cost_per_million_tokens: 3,
          output_cost_per_million_tokens: 12,
        },
        {
          id: 'vendor-3',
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
        { id: 'vendor-4', vendor_name: 'typesafe', model_name: 'jev-latest', input_cost_per_million_tokens: 0, output_cost_per_million_tokens: 0 },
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
});
