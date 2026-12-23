import { describe, expect, it, vi, beforeEach } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import LLMVendorsTable from '../components/llm-vendors/LLMVendorsTable';
import { asRole } from './asRole';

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

beforeEach(() => asRole('Builder'));

describe('LLMVendorsTable', () => {
  it('renders vendor pricing values', () => {
    render(
      <LLMVendorsTable
        vendors={[MOCK_VENDOR]}
        onEdit={vi.fn()}
        onDelete={vi.fn()}
      />,
    );

    expect(screen.getByText('openai')).toBeInTheDocument();
    expect(screen.getByText('gpt-4o')).toBeInTheDocument();
    expect(screen.getByText('$2.500000')).toBeInTheDocument();
    expect(screen.getByText('$10.000000')).toBeInTheDocument();
  });

  it('calls edit and delete handlers for row actions', async () => {
    const user = userEvent.setup();
    const onEdit = vi.fn();
    const onDelete = vi.fn();

    render(
      <LLMVendorsTable
        vendors={[MOCK_VENDOR]}
        onEdit={onEdit}
        onDelete={onDelete}
      />,
    );

    await user.click(screen.getByLabelText('Edit openai gpt-4o'));
    await user.click(screen.getByLabelText('Delete openai gpt-4o'));

    expect(onEdit).toHaveBeenCalledWith(MOCK_VENDOR);
    expect(onDelete).toHaveBeenCalledWith(MOCK_VENDOR);
  });

  it('shows a free cached input cost as 0, and an unknown one as the input price', () => {
    render(
      <LLMVendorsTable
        vendors={[
          { ...MOCK_VENDOR, cached_input_cost_per_million_tokens: 0 },
          { ...MOCK_VENDOR, id: 'vendor-2', cached_input_cost_per_million_tokens: null },
        ]}
        onEdit={vi.fn()}
        onDelete={vi.fn()}
        sortKey="vendor_name"
        sortDirection="asc"
        onSort={vi.fn()}
      />,
    );
    expect(screen.getByText('$0.000000')).toBeInTheDocument();
    expect(screen.getAllByText('Same as input')).toHaveLength(1);
  });

  it('shows what an image or video costs per piece, and no token costs', () => {
    render(
      <LLMVendorsTable
        vendors={[
          { ...MOCK_VENDOR, modality: 'image', price_per_unit: 0.04 },
          { ...MOCK_VENDOR, id: 'vendor-2', modality: 'video', price_per_unit: null, free_test: true },
          { ...MOCK_VENDOR, id: 'vendor-3', modality: 'video', price_per_unit: null },
        ]}
        onEdit={vi.fn()}
        onDelete={vi.fn()}
        sortKey="vendor_name"
        sortDirection="asc"
        onSort={vi.fn()}
      />,
    );
    expect(screen.getByRole('columnheader', { name: /Modality/ })).toBeInTheDocument();
    expect(screen.getByText('Image')).toBeInTheDocument();
    expect(screen.getByText('$0.04 / image')).toBeInTheDocument();
    expect(screen.getByText('Set by provider')).toBeInTheDocument();
    expect(screen.getByText('Not known')).toBeInTheDocument();
    expect(screen.queryByText('$2.500000')).not.toBeInTheDocument();
  });
});
