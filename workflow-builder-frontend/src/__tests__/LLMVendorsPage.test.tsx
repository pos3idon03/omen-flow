import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import LLMVendorsPage from '../pages/LLMVendorsPage';
import { useLLMVendorsStore } from '../stores/llmVendorsStore';
import { useUIStore } from '../stores/uiStore';
import { asRole } from './asRole';
import { askFirst } from '../components/shared/askFirst';

vi.mock('../components/shared/askFirst', () => ({ askFirst: vi.fn() }));

vi.mock('../api/llmVendors', () => ({
  getModelInfo: () => Promise.resolve({ found: null, input_cost_per_million_tokens: null, output_cost_per_million_tokens: null, options: [], prices: [] }),
}));

const mockFetchVendors = vi.fn().mockResolvedValue(undefined);
const mockCreateVendor = vi.fn().mockResolvedValue(undefined);
const mockUpdateVendor = vi.fn().mockResolvedValue(undefined);
const mockDeleteVendor = vi.fn().mockResolvedValue(undefined);
const mockAddToast = vi.fn();

const MOCK_VENDOR = {
  id: 'vendor-1',
  vendor_name: 'openai',
  model_name: 'gpt-4o',
  modality: 'chat' as const,
  allowed_types: [],
  input_cost_per_million_tokens: 2.5,
  output_cost_per_million_tokens: 10,
  created_at: null,
  updated_at: null,
};

function renderPage() {
  return render(
    <MemoryRouter initialEntries={['/llm-vendors']}>
      <Routes>
        <Route path="/llm-vendors" element={<LLMVendorsPage />} />
      </Routes>
    </MemoryRouter>,
  );
}

beforeEach(() => asRole('Builder'));

describe('LLMVendorsPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    useLLMVendorsStore.setState({
      vendors: [MOCK_VENDOR],
      loading: false,
      error: null,
      fetchVendors: mockFetchVendors,
      createVendor: mockCreateVendor,
      updateVendor: mockUpdateVendor,
      deleteVendor: mockDeleteVendor,
    });
    useUIStore.setState({
      addToast: mockAddToast,
    });
    vi.mocked(askFirst).mockReset().mockResolvedValue(true);
  });

  it('loads and renders vendor pricing rows', async () => {
    renderPage();

    await waitFor(() => {
      expect(mockFetchVendors).toHaveBeenCalledTimes(1);
    });

    expect(screen.getByText('LLM Vendors')).toBeInTheDocument();
    expect(screen.getByText('openai')).toBeInTheDocument();
    expect(screen.getByText('gpt-4o')).toBeInTheDocument();
  });

  it('creates a new vendor row from the modal', async () => {
    const user = userEvent.setup();
    useLLMVendorsStore.setState({ vendors: [] });
    renderPage();

    await user.click(screen.getByText('Add Vendor'));
    await user.selectOptions(screen.getByLabelText('Vendor'), 'anthropic');
    await user.type(screen.getByLabelText('Model'), 'claude-3-5-sonnet');
    await user.clear(screen.getByLabelText('Input Cost / 1M Tokens'));
    await user.type(screen.getByLabelText('Input Cost / 1M Tokens'), '3');
    await user.clear(screen.getByLabelText('Output Cost / 1M Tokens'));
    await user.type(screen.getByLabelText('Output Cost / 1M Tokens'), '15');
    await user.click(screen.getByText('Create'));

    await waitFor(() => {
      expect(mockCreateVendor).toHaveBeenCalledWith({
        vendor_name: 'anthropic',
        model_name: 'claude-3-5-sonnet',
        modality: 'chat',
        input_cost_per_million_tokens: 3,
        output_cost_per_million_tokens: 15,
        cached_input_cost_per_million_tokens: null,
      });
      expect(mockAddToast).toHaveBeenCalledWith('LLM vendor created', 'success');
    });
  });

  it('updates an existing vendor row', async () => {
    const user = userEvent.setup();
    renderPage();

    await user.click(screen.getByLabelText('Edit openai gpt-4o'));
    const modelInput = screen.getByLabelText('Model');
    await user.clear(modelInput);
    await user.type(modelInput, 'gpt-4.1');
    await user.click(screen.getByText('Update'));

    await waitFor(() => {
      expect(mockUpdateVendor).toHaveBeenCalledWith('vendor-1', {
        vendor_name: 'openai',
        model_name: 'gpt-4.1',
        modality: 'chat',
        input_cost_per_million_tokens: 2.5,
        output_cost_per_million_tokens: 10,
        cached_input_cost_per_million_tokens: null,
      });
      expect(mockAddToast).toHaveBeenCalledWith('LLM vendor updated', 'success');
    });
  });

  it('lowercases model names on create', async () => {
    const user = userEvent.setup();
    useLLMVendorsStore.setState({ vendors: [] });
    renderPage();

    await user.click(screen.getByText('Add Vendor'));
    await user.selectOptions(screen.getByLabelText('Vendor'), 'openai');
    await user.type(screen.getByLabelText('Model'), 'GPT-4o');
    await user.clear(screen.getByLabelText('Input Cost / 1M Tokens'));
    await user.type(screen.getByLabelText('Input Cost / 1M Tokens'), '2.5');
    await user.clear(screen.getByLabelText('Output Cost / 1M Tokens'));
    await user.type(screen.getByLabelText('Output Cost / 1M Tokens'), '10');
    await user.click(screen.getByText('Create'));

    await waitFor(() => {
      expect(mockCreateVendor).toHaveBeenCalledWith({
        vendor_name: 'openai',
        model_name: 'gpt-4o',
        modality: 'chat',
        input_cost_per_million_tokens: 2.5,
        output_cost_per_million_tokens: 10,
        cached_input_cost_per_million_tokens: null,
      });
    });
  });

  it('offers LiteLLM providers in the vendor dropdown and keeps unlisted ones on edit', async () => {
    const user = userEvent.setup();
    useLLMVendorsStore.setState({
      vendors: [
        {
          id: 'vendor-legacy',
          vendor_name: 'google',
          model_name: 'legacy-model',
          modality: 'chat' as const,
          allowed_types: [],
          input_cost_per_million_tokens: 1,
          output_cost_per_million_tokens: 2,
        },
      ],
    });
    renderPage();

    await user.click(screen.getByLabelText('Edit google legacy-model'));
    const vendorSelect = screen.getByLabelText('Vendor') as HTMLSelectElement;
    const values = Array.from(vendorSelect.options).map((o) => o.value);

    expect(values).toEqual(expect.arrayContaining(['anthropic', 'openai', 'openrouter']));
    expect(vendorSelect.value).toBe('google');
  });

  it('deletes an existing vendor row after confirmation', async () => {
    const user = userEvent.setup();
    renderPage();

    await user.click(screen.getByLabelText('Delete openai gpt-4o'));

    await waitFor(() => {
      expect(askFirst).toHaveBeenCalled();
      expect(mockDeleteVendor).toHaveBeenCalledWith('vendor-1');
      expect(mockAddToast).toHaveBeenCalledWith('LLM vendor deleted', 'success');
    });
  });
});

describe('the vendors to choose from', () => {
  it('include TypeSafe, whose System One API answers decisions', async () => {
    const { getLiteLLMProviderOptions } = await import('../types/litellmProviders');
    expect(getLiteLLMProviderOptions()).toContainEqual({ value: 'typesafe', label: 'TypeSafe (Jev, System One API)' });
  });
});
