import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import LLMVendorsPage from '../pages/LLMVendorsPage';
import apiClient from '../api/client';
import { useLLMVendorsStore } from '../stores/llmVendorsStore';
import { asRole } from './asRole';

const createVendor = vi.fn().mockResolvedValue(undefined);
const updateVendor = vi.fn().mockResolvedValue(undefined);
const get = vi.spyOn(apiClient, 'get');

const SAVED = {
  id: 'vendor-1',
  vendor_name: 'openai',
  model_name: 'gpt-4o',
  input_cost_per_million_tokens: 2,
  output_cost_per_million_tokens: 8,
};

const price = (input: number | null, output: number | null) => ({
  data: { input_cost_per_million_tokens: input, output_cost_per_million_tokens: output },
});

/** The answer per model. A model that is not in here has no known price. */
function listPrices(prices: Record<string, unknown>) {
  get.mockImplementation(async (_url, config) => prices[config?.params.model_name] ?? price(null, null));
}

const inputCost = () => screen.getByLabelText('Input Cost / 1M Tokens');
const outputCost = () => screen.getByLabelText('Output Cost / 1M Tokens');
const useButton = () => screen.queryByRole('button', { name: /^Use/ });

async function hintSays(text: RegExp) {
  await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent(text), { timeout: 2000 });
}

async function typeCost(user: ReturnType<typeof userEvent.setup>, field: HTMLElement, cost: string) {
  await user.clear(field);
  await user.type(field, cost);
}

async function openNew(model: string) {
  const user = userEvent.setup();
  render(<MemoryRouter><LLMVendorsPage /></MemoryRouter>);
  await user.click(screen.getByText('New Vendor'));
  await user.selectOptions(screen.getByLabelText('Vendor'), 'openai');
  await user.type(screen.getByLabelText('Model'), model);
  return user;
}

async function openSaved() {
  const user = userEvent.setup();
  render(<MemoryRouter><LLMVendorsPage /></MemoryRouter>);
  await user.click(screen.getByLabelText('Edit openai gpt-4o'));
  return user;
}

describe('the price in the LLM vendor form', () => {
  beforeEach(() => {
    asRole('Builder');
    vi.clearAllMocks();
    listPrices({ 'gpt-4o': price(2.5, 10), 'gpt-4.1': price(3, 12) });
    useLLMVendorsStore.setState({
      vendors: [SAVED],
      loading: false,
      error: null,
      fetchVendors: vi.fn().mockResolvedValue(undefined),
      createVendor,
      updateVendor,
    });
  });

  it('fills both costs of a new entry, with one request for the typed model', async () => {
    const user = await openNew('gpt-4o');
    await hintSays(/Price from LiteLLM's list/);

    expect(inputCost()).toHaveValue(2.5);
    expect(outputCost()).toHaveValue(10);
    expect(get).toHaveBeenCalledTimes(1);
    expect(get).toHaveBeenCalledWith('/llm/vendors/price', {
      params: { vendor_name: 'openai', model_name: 'gpt-4o' },
    });

    await user.click(screen.getByText('Create'));
    expect(createVendor).toHaveBeenCalledWith({
      vendor_name: 'openai',
      model_name: 'gpt-4o',
      input_cost_per_million_tokens: 2.5,
      output_cost_per_million_tokens: 10,
    });
  });

  it('does not ask before both vendor and model are set', async () => {
    const user = userEvent.setup();
    render(<MemoryRouter><LLMVendorsPage /></MemoryRouter>);
    await user.click(screen.getByText('New Vendor'));
    await user.type(screen.getByLabelText('Model'), 'gpt-4o');
    await act(() => new Promise((r) => setTimeout(r, 600)));

    expect(get).not.toHaveBeenCalled();
    expect(screen.getByRole('status')).toHaveTextContent(/Choose a vendor and a model/);
  });

  it('keeps a cost the person typed, also a typed 0, and fills the other', async () => {
    const user = await openNew('gpt-4o');
    await typeCost(user, inputCost(), '0');
    await hintSays(/LiteLLM lists/);

    expect(inputCost()).toHaveValue(0);
    expect(outputCost()).toHaveValue(10);
  });

  it('offers the known price next to typed costs, and takes it on Use', async () => {
    const user = await openNew('gpt-4o');
    await typeCost(user, inputCost(), '7');
    await typeCost(user, outputCost(), '9');
    await hintSays(/LiteLLM lists \$2\.5 input, \$10 output/);

    await user.click(useButton()!);

    expect(inputCost()).toHaveValue(2.5);
    expect(outputCost()).toHaveValue(10);
    expect(useButton()).not.toBeInTheDocument();
    expect(screen.getByRole('status')).toHaveFocus();
  });

  it('keeps typed costs when the model changes', async () => {
    const user = await openNew('gpt-4o');
    await typeCost(user, inputCost(), '7');
    await typeCost(user, outputCost(), '9');

    await user.clear(screen.getByLabelText('Model'));
    await user.type(screen.getByLabelText('Model'), 'gpt-4.1');
    await hintSays(/LiteLLM lists \$3 input, \$12 output/);

    expect(inputCost()).toHaveValue(7);
    expect(outputCost()).toHaveValue(9);
  });

  it('replaces a filled price when the model changes, and never leaves the previous one', async () => {
    const user = await openNew('gpt-4o');
    await hintSays(/Price from LiteLLM's list/);

    await user.clear(screen.getByLabelText('Model'));
    expect(inputCost()).toHaveValue(null);
    expect(outputCost()).toHaveValue(null);

    await user.type(screen.getByLabelText('Model'), 'gpt-4.1');
    await hintSays(/Price from LiteLLM's list/);
    expect(inputCost()).toHaveValue(3);
    expect(outputCost()).toHaveValue(12);
  });

  it('goes back to empty when the new model has no known price, and asks for the costs until they are typed', async () => {
    const user = await openNew('gpt-4o');
    await hintSays(/Price from LiteLLM's list/);

    await user.type(screen.getByLabelText('Model'), '-own');
    await hintSays(/No known price for this model\. Enter both costs to save, or 0 if it is free\./);
    expect(screen.getByRole('status')).toHaveClass('text-spotify-yellow');
    expect(inputCost()).toHaveValue(null);
    expect(outputCost()).toHaveValue(null);
    expect(useButton()).not.toBeInTheDocument();
    expect(screen.getByText('Create')).toBeDisabled();

    await user.type(inputCost(), '0');
    expect(screen.getByRole('status')).toHaveTextContent(/Enter the output cost to save/);
    expect(screen.getByText('Create')).toBeDisabled();

    await user.type(outputCost(), '0');
    expect(screen.getByRole('status')).toHaveTextContent(/^No known price for this model\.$/);
    expect(screen.getByRole('status')).not.toHaveClass('text-spotify-yellow');
    await user.click(screen.getByText('Create'));
    expect(createVendor).toHaveBeenCalledWith({
      vendor_name: 'openai',
      model_name: 'gpt-4o-own',
      input_cost_per_million_tokens: 0,
      output_cost_per_million_tokens: 0,
    });
  });

  it('saves nothing before the answer, unless both costs are typed', async () => {
    get.mockImplementation(() => new Promise(() => {}));
    const user = await openNew('gpt-4o');
    await user.click(screen.getByText('Create'));
    await waitFor(() => expect(get).toHaveBeenCalledTimes(1));
    await user.click(screen.getByText('Create'));
    expect(createVendor).not.toHaveBeenCalled();
    expect(screen.getByRole('status')).toHaveTextContent(/Looking up the price\.\.\. You can also enter it yourself\./);

    await user.type(inputCost(), '0.5');
    await user.type(outputCost(), '2');
    await user.click(screen.getByText('Create'));
    expect(createVendor).toHaveBeenCalledWith({
      vendor_name: 'openai',
      model_name: 'gpt-4o',
      input_cost_per_million_tokens: 0.5,
      output_cost_per_million_tokens: 2,
    });
  });

  it('leaves a cleared cost empty until the model changes', async () => {
    const user = await openNew('gpt-4o');
    await hintSays(/Price from LiteLLM's list/);

    await user.clear(inputCost());
    expect(inputCost()).toHaveValue(null);
    expect(screen.getByText('Create')).toBeDisabled();
    expect(screen.getByRole('status')).toHaveTextContent(/LiteLLM lists .* Enter the input cost to save/);
    expect(useButton()).toBeInTheDocument();

    await user.clear(screen.getByLabelText('Model'));
    await user.type(screen.getByLabelText('Model'), 'gpt-4.1');
    await hintSays(/Price from LiteLLM's list/);
    expect(inputCost()).toHaveValue(3);
    expect(screen.getByText('Create')).toBeEnabled();
  });

  it('asks for a cleared cost of a saved entry, and fills it only on Use', async () => {
    const user = await openSaved();
    await hintSays(/LiteLLM lists/);
    await user.clear(outputCost());
    expect(screen.getByText('Update')).toBeDisabled();
    expect(screen.getByRole('status')).toHaveTextContent(/Enter the output cost to save/);

    await user.clear(screen.getByLabelText('Model'));
    await user.type(screen.getByLabelText('Model'), 'gpt-4.1');
    await hintSays(/LiteLLM lists \$3 input, \$12 output/);
    expect(outputCost()).toHaveValue(null);

    await user.click(useButton()!);
    expect(outputCost()).toHaveValue(12);
    expect(screen.getByText('Update')).toBeEnabled();
  });

  it('only notes an unknown price of a saved entry that has its own costs', async () => {
    listPrices({});
    await openSaved();
    await hintSays(/^No known price for this model\.$/);
    expect(screen.getByRole('status')).not.toHaveClass('text-spotify-yellow');
    expect(screen.getByText('Update')).toBeEnabled();
  });

  it('closes an untouched new form without asking', async () => {
    const confirm = vi.fn(() => false);
    vi.stubGlobal('confirm', confirm);
    const user = userEvent.setup();
    render(<MemoryRouter><LLMVendorsPage /></MemoryRouter>);
    await user.click(screen.getByText('New Vendor'));
    await user.keyboard('{Escape}');
    expect(confirm).not.toHaveBeenCalled();
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('fills only the known one of the two', async () => {
    listPrices({ embed: price(0.02, null) });
    await openNew('embed');
    await hintSays(/No output price is known/);

    expect(inputCost()).toHaveValue(0.02);
    expect(outputCost()).toHaveValue(null);
    expect(screen.getByText('Create')).toBeDisabled();
  });

  it('takes 0 as a known price: free', async () => {
    listPrices({ free: price(0, 0) });
    await openNew('free');
    await hintSays(/Price from LiteLLM's list/);
    expect(inputCost()).toHaveValue(0);
    expect(screen.getByText('Create')).toBeEnabled();
  });

  it('never changes a saved entry by itself, and offers the known price', async () => {
    const user = await openSaved();
    await hintSays(/LiteLLM lists \$2\.5 input, \$10 output/);
    expect(inputCost()).toHaveValue(2);
    expect(outputCost()).toHaveValue(8);

    await user.click(useButton()!);
    expect(inputCost()).toHaveValue(2.5);
    expect(outputCost()).toHaveValue(10);

    // Taken into a saved entry, the price is the entry's own: another model does not change it.
    await user.type(screen.getByLabelText('Model'), '-own');
    await hintSays(/No known price for this model/);
    await user.click(screen.getByText('Update'));
    expect(updateVendor).toHaveBeenCalledWith('vendor-1', {
      vendor_name: 'openai',
      model_name: 'gpt-4o-own',
      input_cost_per_million_tokens: 2.5,
      output_cost_per_million_tokens: 10,
    });
  });

  it('offers nothing when the saved costs are the known price', async () => {
    listPrices({ 'gpt-4o': price(2, 8) });
    await openSaved();
    await hintSays(/Price from LiteLLM's list/);
    expect(useButton()).not.toBeInTheDocument();
  });

  it('says quietly that the lookup failed, and still saves', async () => {
    get.mockRejectedValue(new Error('Bad gateway'));
    const user = await openNew('gpt-4o');
    await hintSays(/The price could not be looked up\. Enter both costs to save/);
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(screen.queryByText(/Bad gateway/)).not.toBeInTheDocument();
    expect(screen.getByText('Create')).toBeDisabled();

    await typeCost(user, inputCost(), '4');
    await typeCost(user, outputCost(), '6');
    expect(screen.getByRole('status')).toHaveTextContent(/^The price could not be looked up\.$/);
    await user.click(screen.getByText('Create'));
    expect(createVendor).toHaveBeenCalledWith({
      vendor_name: 'openai',
      model_name: 'gpt-4o',
      input_cost_per_million_tokens: 4,
      output_cost_per_million_tokens: 6,
    });
  });

  it('ignores a late answer for the previous model', async () => {
    let answerLate = (_: unknown) => {};
    get.mockImplementation((_url, config) => (
      config?.params.model_name === 'gpt-4o'
        ? new Promise((resolve) => { answerLate = resolve; })
        : Promise.resolve(price(3, 12))
    ));
    const user = await openNew('gpt-4o');
    await waitFor(() => expect(get).toHaveBeenCalledTimes(1));
    await user.type(screen.getByLabelText('Model'), '-mini');
    await hintSays(/Price from LiteLLM's list/);

    await act(async () => answerLate(price(2.5, 10)));
    expect(inputCost()).toHaveValue(3);
    expect(outputCost()).toHaveValue(12);
  });

  it('ignores an answer that arrives after the form was closed and opened again', async () => {
    let answerLate = (_: unknown) => {};
    get.mockImplementation(() => new Promise((resolve) => { answerLate = resolve; }));
    const user = await openNew('gpt-4o');
    await waitFor(() => expect(get).toHaveBeenCalledTimes(1));
    await user.click(screen.getByText('Cancel'));
    await user.click(screen.getByText('New Vendor'));

    await act(async () => answerLate(price(2.5, 10)));
    expect(inputCost()).toHaveValue(null);
    expect(outputCost()).toHaveValue(null);
    expect(screen.getByRole('status')).toHaveTextContent(/Choose a vendor and a model/);
  });
});
