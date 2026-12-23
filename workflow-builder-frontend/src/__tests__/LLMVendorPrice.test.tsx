import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import LLMVendorsPage from '../pages/LLMVendorsPage';
import apiClient from '../api/client';
import { useLLMVendorsStore } from '../stores/llmVendorsStore';
import { asRole } from './asRole';
import { CHAT_INFO, IMAGE_INFO, VIDEO_INFO } from './modelInfo';
import { askFirst } from '../components/shared/askFirst';

vi.mock('../components/shared/askFirst', () => ({ askFirst: vi.fn() }));

const createVendor = vi.fn().mockResolvedValue(undefined);
const updateVendor = vi.fn().mockResolvedValue(undefined);
const get = vi.spyOn(apiClient, 'get');

const SAVED = {
  id: 'vendor-1',
  vendor_name: 'openai',
  model_name: 'gpt-4o',
  modality: 'chat' as const,
  allowed_types: CHAT_INFO.allowed_types,
  input_cost_per_million_tokens: 2,
  output_cost_per_million_tokens: 8,
};

const price = (input: number | null, output: number | null, cached: number | null = null) => ({
  data: {
    ...CHAT_INFO,
    input_cost_per_million_tokens: input,
    output_cost_per_million_tokens: output,
    cached_input_cost_per_million_tokens: cached,
  },
});

/** The answer per model. A model that is not in here has no known price. */
function listPrices(prices: Record<string, unknown>) {
  get.mockImplementation(async (_url, config) => prices[config?.params.model_name] ?? price(null, null));
}

const inputCost = () => screen.getByLabelText('Input Cost / 1M Tokens');
const outputCost = () => screen.getByLabelText('Output Cost / 1M Tokens');
const cachedCost = () => screen.getByLabelText('Cached Input Cost / 1M Tokens');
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

  describe('a name that is very like a known one', () => {
    const meant = (name: string | null) => ({ data: { ...price(null, null).data, suggested_model: name } });
    const nameButton = () => screen.queryByRole('button', { name: 'Use name gpt-4.1' });

    beforeEach(() => listPrices({ 'gpt-4-1': meant('gpt-4.1'), 'gpt-4o': meant('gpt-4.1'), 'gpt-4.1': price(3, 12) }));

    it('is asked about, and the press takes the other name and its price', async () => {
      const user = await openNew('gpt-4-1');
      await hintSays(
        /^No known price for this model\. Did you mean gpt-4\.1\? If not, enter both costs to save, or 0 if it is free\.$/,
      );

      await user.click(nameButton()!);
      expect(screen.getByLabelText('Model')).toHaveValue('gpt-4.1');
      expect(nameButton()).not.toBeInTheDocument();
      expect(screen.getByRole('status')).toHaveFocus();

      await hintSays(/^List price, in USD\. You can change it\./);
      expect(inputCost()).toHaveValue(3);
      expect(outputCost()).toHaveValue(12);
    });

    it('changes only the model of a saved entry, and saves nothing yet', async () => {
      const user = await openSaved();
      await hintSays(/^No known price for this model\. Did you mean gpt-4\.1\?$/);

      await user.click(nameButton()!);
      await hintSays(/^The list price is \$3 input, \$12 output/);
      expect(screen.getByLabelText('Model')).toHaveValue('gpt-4.1');
      expect(inputCost()).toHaveValue(2);
      expect(outputCost()).toHaveValue(8);
      expect(updateVendor).not.toHaveBeenCalled();
    });

    it('can be kept, with typed costs', async () => {
      const user = await openNew('gpt-4-1');
      await hintSays(/Did you mean/);
      await user.type(inputCost(), '7');
      await user.type(outputCost(), '9');
      await user.click(screen.getByText('Create'));
      expect(createVendor).toHaveBeenCalledWith({
        vendor_name: 'openai',
        model_name: 'gpt-4-1',
        modality: 'chat',
        input_cost_per_million_tokens: 7,
        output_cost_per_million_tokens: 9,
        cached_input_cost_per_million_tokens: null,
      });
    });

    it('keeps typed costs when the other name is taken', async () => {
      const user = await openNew('gpt-4-1');
      await hintSays(/Did you mean/);
      await user.type(inputCost(), '7');
      await user.type(outputCost(), '9');
      await user.click(nameButton()!);
      await hintSays(/^The list price is \$3 input, \$12 output/);
      expect(inputCost()).toHaveValue(7);
      expect(outputCost()).toHaveValue(9);
    });

    it('is not asked about any more once the name is typed on', async () => {
      const user = await openNew('gpt-4-1');
      await hintSays(/Did you mean/);
      await user.type(screen.getByLabelText('Model'), '-own');
      expect(nameButton()).not.toBeInTheDocument();
      expect(screen.getByRole('status')).not.toHaveTextContent(/Did you mean/);
    });

    it.each([['null', meant(null)], ['missing', price(null, null)]])('is not asked about when the answer has it %s', async (_kind, answer) => {
      listPrices({ 'gpt-4-1': answer });
      await openNew('gpt-4-1');
      await hintSays(/^No known price for this model\. Enter both costs to save, or 0 if it is free\.$/);
      expect(useButton()).not.toBeInTheDocument();
    });
  });

  it('shows with an example that the names of OpenRouter include the maker', async () => {
    const user = await openNew('gpt-4o');
    expect(screen.getByLabelText('Model')).toHaveAttribute('placeholder', 'gpt-4o');
    await user.selectOptions(screen.getByLabelText('Vendor'), 'openrouter');
    expect(screen.getByLabelText('Model')).toHaveAttribute('placeholder', 'openai/gpt-4o');
  });

  it('warns that OpenRouter may pass data to providers that keep it or train on it, and only for OpenRouter', async () => {
    const user = await openNew('gpt-4o');
    const vendor = screen.getByLabelText('Vendor');
    expect(screen.queryByText(/train on it/)).not.toBeInTheDocument();

    await user.selectOptions(vendor, 'openrouter');
    expect(vendor).toHaveAccessibleDescription(/providers that store it or train on it/);
    expect(screen.getByRole('link', { name: /privacy settings/ })).toHaveAttribute(
      'href', 'https://openrouter.ai/settings/privacy',
    );

    await user.selectOptions(vendor, 'openai');
    expect(screen.queryByText(/train on it/)).not.toBeInTheDocument();
    expect(vendor).not.toHaveAttribute('aria-describedby');
  });

  it('warns about OpenRouter in a saved entry too', async () => {
    useLLMVendorsStore.setState({ vendors: [{ ...SAVED, vendor_name: 'openrouter' }] });
    const user = userEvent.setup();
    render(<MemoryRouter><LLMVendorsPage /></MemoryRouter>);
    await user.click(screen.getByLabelText('Edit openrouter gpt-4o'));
    expect(screen.getByText(/train on it/)).toBeInTheDocument();
  });

  it('fills both costs of a new entry, with one request for the typed model', async () => {
    const user = await openNew('gpt-4o');
    await hintSays(/^List price, in USD\. You can change it\./);

    expect(inputCost()).toHaveValue(2.5);
    expect(outputCost()).toHaveValue(10);
    expect(get).toHaveBeenCalledTimes(1);
    expect(get).toHaveBeenCalledWith('/llm/vendors/model-info', {
      params: { vendor_name: 'openai', modality: 'chat', model_name: 'gpt-4o' },
    });

    await user.click(screen.getByText('Create'));
    expect(createVendor).toHaveBeenCalledWith({
      vendor_name: 'openai',
      model_name: 'gpt-4o',
      modality: 'chat',
      input_cost_per_million_tokens: 2.5,
      output_cost_per_million_tokens: 10,
      cached_input_cost_per_million_tokens: null,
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
    await hintSays(/^The list price is/);

    expect(inputCost()).toHaveValue(0);
    expect(outputCost()).toHaveValue(10);
  });

  it('offers the known price next to typed costs, and takes it on Use', async () => {
    const user = await openNew('gpt-4o');
    await typeCost(user, inputCost(), '7');
    await typeCost(user, outputCost(), '9');
    await hintSays(/^The list price is \$2\.5 input, \$10 output per 1M tokens\.$/);

    await user.click(screen.getByRole('button', { name: 'Use the list price' }));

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
    await hintSays(/^The list price is \$3 input, \$12 output/);

    expect(inputCost()).toHaveValue(7);
    expect(outputCost()).toHaveValue(9);
  });

  it('replaces a filled price when the model changes, and never leaves the previous one', async () => {
    const user = await openNew('gpt-4o');
    await hintSays(/^List price, in USD\. You can change it\./);

    await user.clear(screen.getByLabelText('Model'));
    expect(inputCost()).toHaveValue(null);
    expect(outputCost()).toHaveValue(null);

    await user.type(screen.getByLabelText('Model'), 'gpt-4.1');
    await hintSays(/^List price, in USD\. You can change it\./);
    expect(inputCost()).toHaveValue(3);
    expect(outputCost()).toHaveValue(12);
  });

  it('goes back to empty when the new model has no known price, and asks for the costs until they are typed', async () => {
    const user = await openNew('gpt-4o');
    await hintSays(/^List price, in USD\. You can change it\./);

    await user.type(screen.getByLabelText('Model'), '-own');
    await hintSays(/No known price for this model\. Enter both costs to save, or 0 if it is free\./);
    expect(screen.getByRole('status')).toHaveClass('text-warning');
    expect(inputCost()).toHaveValue(null);
    expect(outputCost()).toHaveValue(null);
    expect(useButton()).not.toBeInTheDocument();
    expect(screen.getByText('Create')).toBeDisabled();

    await user.type(inputCost(), '0');
    expect(screen.getByRole('status')).toHaveTextContent(/Enter the output cost to save/);
    expect(screen.getByText('Create')).toBeDisabled();

    await user.type(outputCost(), '0');
    expect(screen.getByRole('status')).toHaveTextContent(/^No known price for this model\.$/);
    expect(screen.getByRole('status')).not.toHaveClass('text-warning');
    await user.click(screen.getByText('Create'));
    expect(createVendor).toHaveBeenCalledWith({
      vendor_name: 'openai',
      model_name: 'gpt-4o-own',
      modality: 'chat',
      input_cost_per_million_tokens: 0,
      output_cost_per_million_tokens: 0,
      cached_input_cost_per_million_tokens: null,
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
      modality: 'chat',
      input_cost_per_million_tokens: 0.5,
      output_cost_per_million_tokens: 2,
      cached_input_cost_per_million_tokens: null,
    });
  });

  it('leaves a cleared cost empty until the model changes', async () => {
    const user = await openNew('gpt-4o');
    await hintSays(/^List price, in USD\. You can change it\./);

    await user.clear(inputCost());
    expect(inputCost()).toHaveValue(null);
    expect(screen.getByText('Create')).toBeDisabled();
    expect(screen.getByRole('status')).toHaveTextContent(/^The list price is .* Enter the input cost to save/);
    expect(useButton()).toBeInTheDocument();

    await user.clear(screen.getByLabelText('Model'));
    await user.type(screen.getByLabelText('Model'), 'gpt-4.1');
    await hintSays(/^List price, in USD\. You can change it\./);
    expect(inputCost()).toHaveValue(3);
    expect(screen.getByText('Create')).toBeEnabled();
  });

  it('asks for a cleared cost of a saved entry, and fills it only on Use', async () => {
    const user = await openSaved();
    await hintSays(/^The list price is/);
    await user.clear(outputCost());
    expect(screen.getByText('Update')).toBeDisabled();
    expect(screen.getByRole('status')).toHaveTextContent(/Enter the output cost to save/);

    await user.clear(screen.getByLabelText('Model'));
    await user.type(screen.getByLabelText('Model'), 'gpt-4.1');
    await hintSays(/^The list price is \$3 input, \$12 output/);
    expect(outputCost()).toHaveValue(null);

    await user.click(useButton()!);
    expect(outputCost()).toHaveValue(12);
    expect(screen.getByText('Update')).toBeEnabled();
  });

  it('only notes an unknown price of a saved entry that has its own costs', async () => {
    listPrices({});
    await openSaved();
    await hintSays(/^No known price for this model\.$/);
    expect(screen.getByRole('status')).not.toHaveClass('text-warning');
    expect(screen.getByText('Update')).toBeEnabled();
  });

  it('closes an untouched new form without asking', async () => {
    const user = userEvent.setup();
    render(<MemoryRouter><LLMVendorsPage /></MemoryRouter>);
    await user.click(screen.getByText('New Vendor'));
    await user.keyboard('{Escape}');
    expect(askFirst).not.toHaveBeenCalled();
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
    await hintSays(/^List price, in USD\. You can change it\./);
    expect(inputCost()).toHaveValue(0);
    expect(screen.getByText('Create')).toBeEnabled();
  });

  it('never changes a saved entry by itself, and offers the known price', async () => {
    const user = await openSaved();
    await hintSays(/^The list price is \$2\.5 input, \$10 output/);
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
      modality: 'chat',
      input_cost_per_million_tokens: 2.5,
      output_cost_per_million_tokens: 10,
      cached_input_cost_per_million_tokens: null,
    });
  });

  it('offers nothing when the saved costs are the known price', async () => {
    listPrices({ 'gpt-4o': price(2, 8) });
    await openSaved();
    await hintSays(/^List price, in USD\. You can change it\./);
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
      modality: 'chat',
      input_cost_per_million_tokens: 4,
      output_cost_per_million_tokens: 6,
      cached_input_cost_per_million_tokens: null,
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
    await hintSays(/^List price, in USD\. You can change it\./);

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

  describe('the cached input cost', () => {
    const saved = (cached: number | null) => expect.objectContaining({ cached_input_cost_per_million_tokens: cached });

    it('is filled with the list price, and follows the model', async () => {
      listPrices({ 'gpt-4o': price(2.5, 10, 1.25), 'gpt-4.1': price(3, 12) });
      const user = await openNew('gpt-4o');
      await hintSays(/^List price, in USD\. You can change it\./);
      expect(cachedCost()).toHaveValue(1.25);

      await user.clear(screen.getByLabelText('Model'));
      await user.type(screen.getByLabelText('Model'), 'gpt-4.1');
      await hintSays(/^List price, in USD\. You can change it\./);
      expect(cachedCost()).toHaveValue(null);
    });

    it('is optional: cleared, it saves null and not 0', async () => {
      listPrices({ 'gpt-4o': price(2.5, 10, 1.25) });
      const user = await openNew('gpt-4o');
      await hintSays(/^List price/);
      expect(cachedCost()).toHaveAccessibleDescription(/If empty, the normal input price is used\./);
      await user.clear(cachedCost());
      await user.click(screen.getByText('Create'));
      expect(createVendor).toHaveBeenCalledWith(saved(null));
    });

    it.each([['typed', price(2.5, 10, 1.25)], ['listed', price(2.5, 10, 0)]])('saves a %s 0 as 0', async (kind, answer) => {
      listPrices({ 'gpt-4o': answer });
      const user = await openNew('gpt-4o');
      await hintSays(/^List price/);
      if (kind === 'typed') await typeCost(user, cachedCost(), '0');
      expect(cachedCost()).toHaveValue(0);
      await user.click(screen.getByText('Create'));
      expect(createVendor).toHaveBeenCalledWith(saved(0));
    });

    it('is offered to a saved entry without one, and taken only on Use', async () => {
      listPrices({ 'gpt-4o': price(2, 8, 0.5) });
      const user = await openSaved();
      await hintSays(/^The list price is \$2 input, \$8 output, \$0\.5 cached input per 1M tokens\.$/);
      expect(cachedCost()).toHaveValue(null);
      await user.click(useButton()!);
      expect(cachedCost()).toHaveValue(0.5);
      await user.click(screen.getByText('Update'));
      expect(updateVendor).toHaveBeenCalledWith('vendor-1', saved(0.5));
    });

    it('keeps a saved 0', async () => {
      useLLMVendorsStore.setState({ vendors: [{ ...SAVED, cached_input_cost_per_million_tokens: 0 }] });
      const user = await openSaved();
      expect(cachedCost()).toHaveValue(0);
      await user.click(screen.getByText('Update'));
      expect(updateVendor).toHaveBeenCalledWith('vendor-1', saved(0));
    });
  });

  describe('of a model that is not a chat model', () => {
    const modality = () => screen.getByLabelText('Modality');
    const noTokenCosts = () => expect(screen.queryByLabelText(/1M Tokens/)).not.toBeInTheDocument();
    const answers = (infos: Record<string, object>) => get.mockImplementation(async (_url, config) => ({
      data: infos[config?.params.modality],
    }));

    async function openMedia(kind: string, model = 'maker/model') {
      const user = userEvent.setup();
      render(<MemoryRouter><LLMVendorsPage /></MemoryRouter>);
      await user.click(screen.getByText('New Vendor'));
      await user.selectOptions(modality(), kind);
      await user.selectOptions(screen.getByLabelText('Vendor'), 'openrouter');
      await user.type(screen.getByLabelText('Model'), model);
      return user;
    }

    it('asks for the modality first', async () => {
      const user = userEvent.setup();
      render(<MemoryRouter><LLMVendorsPage /></MemoryRouter>);
      await user.click(screen.getByText('New Vendor'));
      expect(screen.getAllByRole('combobox')[0]).toBe(modality());
      expect(modality()).toHaveValue('chat');
    });

    it('shows what an image costs and what it offers, and asks for no price', async () => {
      answers({ image: IMAGE_INFO });
      const user = await openMedia('image');
      noTokenCosts();
      const table = await screen.findByRole('table', { name: /Price per image/ }, { timeout: 2000 });
      expect(within(table).getByRole('columnheader', { name: 'Quality: low' })).toBeInTheDocument();
      expect(within(table).getByRole('row', { name: '2K $0.0225' })).toBeInTheDocument();
      expect(screen.getByText('1K, 2K')).toBeInTheDocument();
      expect(screen.getByText(/What OpenRouter charges is what gets recorded\./)).toBeInTheDocument();
      expect(screen.queryByLabelText(/^Price per/)).not.toBeInTheDocument();
      expect(get).toHaveBeenLastCalledWith('/llm/vendors/model-info', {
        params: { vendor_name: 'openrouter', modality: 'image', model_name: 'maker/model' },
      });

      await user.click(screen.getByText('Create'));
      expect(createVendor).toHaveBeenCalledWith({
        vendor_name: 'openrouter', model_name: 'maker/model', modality: 'image', price_per_unit: null,
      });
    });

    it('shows the price of a video per second', async () => {
      answers({ video: VIDEO_INFO });
      await openMedia('video');
      const table = await screen.findByRole('table', { name: /Price per second/ }, { timeout: 2000 });
      expect(within(table).getByRole('row', { name: 'Sound: On $0.10' })).toBeInTheDocument();
    });

    it('lists the prices in the order of the options', async () => {
      answers({ image: { ...IMAGE_INFO, prices: [...IMAGE_INFO.prices].reverse() } });
      await openMedia('image');
      const table = await screen.findByRole('table', { name: /Price per image/ }, { timeout: 2000 });
      expect(within(table).getAllByRole('rowheader').map((h) => h.textContent)).toEqual(['1K', '2K']);
    });

    it.each([['image', 'Price per image'], ['video', 'Price per second']])('takes an optional price for an %s when none is known', async (kind, label) => {
      answers({ [kind]: { ...IMAGE_INFO, found: null, actual_modality: null, options: [], prices: [] } });
      const user = await openMedia(kind);
      const field = await screen.findByLabelText(`${label} (optional)`, {}, { timeout: 2000 });
      expect(screen.getByText('Create')).toBeEnabled();
      await user.type(field, '0.04');
      await user.click(screen.getByText('Create'));
      expect(createVendor).toHaveBeenCalledWith(expect.objectContaining({ modality: kind, price_per_unit: 0.04 }));
    });

    it('says that the cost is recorded as $0 without a price, for a vendor that publishes none', async () => {
      answers({ image: { ...IMAGE_INFO, found: null, has_list: false, actual_modality: null, options: [], prices: [] } });
      const user = await openMedia('image');
      await user.selectOptions(screen.getByLabelText('Vendor'), 'openai');
      await hintSays(/Without a price, its cost is recorded as \$0\./);
      await user.type(screen.getByLabelText('Price per image (optional)'), '0.04');
      expect(screen.getByRole('status')).not.toHaveTextContent(/recorded as/);
    });

    it('still saves when the lookup failed', async () => {
      get.mockRejectedValue(new Error('Bad gateway'));
      const user = await openMedia('image');
      await hintSays(/could not be looked up/);
      await user.click(screen.getByText('Create'));
      expect(createVendor).toHaveBeenCalledWith(expect.objectContaining({ price_per_unit: null }));
    });

    it('offers the name that was meant', async () => {
      answers({ image: { ...IMAGE_INFO, found: false, actual_modality: null, options: [], prices: [], suggested_model: 'maker/model-2' } });
      const user = await openMedia('image');
      await hintSays(/does not list this model\. Did you mean maker\/model-2\?/);
      await user.click(screen.getByRole('button', { name: 'Use name maker/model-2' }));
      expect(screen.getByLabelText('Model')).toHaveValue('maker/model-2');
    });

    it('says that a video model is no chat model, and switches', async () => {
      answers({ chat: { ...VIDEO_INFO, options: [], prices: [] }, video: VIDEO_INFO });
      const user = await openMedia('chat');
      await hintSays(/^This is a video model\./);
      noTokenCosts();
      expect(screen.getByText('Create')).toBeDisabled();

      await user.click(screen.getByRole('button', { name: 'Switch to Video' }));
      expect(modality()).toHaveValue('video');
      noTokenCosts();
      expect(screen.getByRole('status')).toHaveFocus();
      expect(await screen.findByRole('table', { name: /Price per second/ }, { timeout: 2000 })).toBeInTheDocument();
      expect(screen.getByText('Create')).toBeEnabled();
    });

    it('lets an OCR entry use a model that the provider lists as chat', async () => {
      answers({ ocr: { ...CHAT_INFO, input_cost_per_million_tokens: 1, output_cost_per_million_tokens: 2 } });
      await openMedia('ocr');
      await hintSays(/^This is a chat model\./);
      expect(screen.getByRole('button', { name: 'Switch to Chat' })).toBeInTheDocument();
      expect(screen.getByText('Create')).toBeEnabled();
    });

    it('asks only for the input cost of an embedding model', async () => {
      answers({ embedding: { ...CHAT_INFO, actual_modality: 'embedding', input_cost_per_million_tokens: 0.02 } });
      const user = await openMedia('embedding');
      await hintSays(/^List price, in USD\. You can change it\.$/);
      expect(inputCost()).toHaveValue(0.02);
      expect(screen.queryByLabelText(/Output Cost|Cached/)).not.toBeInTheDocument();
      await user.click(screen.getByText('Create'));
      expect(createVendor).toHaveBeenCalledWith({
        vendor_name: 'openrouter', model_name: 'maker/model', modality: 'embedding',
        input_cost_per_million_tokens: 0.02, output_cost_per_million_tokens: 0, cached_input_cost_per_million_tokens: null,
      });
    });

    it('starts as a decision model for TypeSafe, which cannot chat', async () => {
      const user = userEvent.setup();
      render(<MemoryRouter><LLMVendorsPage /></MemoryRouter>);
      await user.click(screen.getByText('New Vendor'));
      await user.selectOptions(screen.getByLabelText('Vendor'), 'typesafe');
      expect(modality()).toHaveValue('decision');
    });

    it('keeps the modality and the price of a saved image entry', async () => {
      useLLMVendorsStore.setState({ vendors: [{ ...SAVED, modality: 'image', price_per_unit: 0.04 }] });
      answers({ image: { ...IMAGE_INFO, found: null, options: [], prices: [] } });
      const user = await openSaved();
      expect(modality()).toHaveValue('image');
      expect(await screen.findByLabelText('Price per image (optional)', {}, { timeout: 2000 })).toHaveValue(0.04);
      await user.click(screen.getByText('Update'));
      expect(updateVendor).toHaveBeenCalledWith('vendor-1', {
        vendor_name: 'openai', model_name: 'gpt-4o', modality: 'image', price_per_unit: 0.04,
      });
    });
  });
});
