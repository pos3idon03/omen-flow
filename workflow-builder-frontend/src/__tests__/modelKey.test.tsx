import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import LLMConfigsPage from '../pages/LLMConfigsPage';
import LLMComparePage from '../pages/LLMComparePage';
import LLMConfigModal from '../components/modals/LLMConfigModal';
import * as llmApi from '../api/llm';
import type { LLMConfigResponse } from '../types/llm';
import { asRole } from './asRole';

vi.mock('../api/llm');
vi.mock('../api/llmVendors', () => ({
  listLLMVendors: vi.fn().mockResolvedValue([
    { id: 'v1', vendor_name: 'ollama', model_name: 'llama3' },
    { id: 'v2', vendor_name: 'openai', model_name: 'gpt-4o' },
  ]),
}));
vi.mock('../api/prompts', () => ({ listPrompts: vi.fn().mockResolvedValue({ prompts: [], total: 0 }) }));
vi.mock('../api/tools', () => ({ listTools: vi.fn().mockResolvedValue({ tools: [], total: 0 }) }));

const config = (id: string, over: Partial<LLMConfigResponse> = {}): LLMConfigResponse => ({
  id, vendor_name: 'ollama', name: 'llama3', type: 'read_only', status: 'production', max_tokens: 4096,
  temperature: 0, has_api_key: true, base_url: 'http://one:11434', notes: id, ...over,
});
const refused = (status: number, text: string) => Object.assign(new Error(text), { status });
const keyField = () => screen.getByLabelText(/^API Key/);
const addressField = () => screen.getByLabelText(/^Base URL/);
const sent = () => vi.mocked(llmApi.updateLLMConfig).mock.calls[0][1];
const COPY = 'Copy credentials from existing config';
const user = userEvent.setup();

beforeEach(() => {
  vi.clearAllMocks();
  asRole('Builder');
  vi.mocked(llmApi.updateLLMConfig).mockResolvedValue(config('a'));
});

async function edit(...configs: LLMConfigResponse[]) {
  vi.mocked(llmApi.listLLMConfigs).mockResolvedValue(configs);
  render(<LLMConfigsPage />);
  await user.click(await screen.findByRole('button', { name: `Edit ${configs[0].vendor_name} / ${configs[0].name}` }));
  await screen.findByRole('option', { name: 'openai' });
}
const save = () => user.click(screen.getByRole('button', { name: 'Update' }));

describe('the saved key of a model', () => {
  it('is kept when nothing is said about it', async () => {
    await edit(config('a'));
    await user.type(screen.getByLabelText('Notes (optional)'), '!');
    await save();
    expect(sent()).toMatchObject({ notes: 'a!' });
    expect(sent()).not.toHaveProperty('api_key');
  });

  it('is replaced by a new one', async () => {
    await edit(config('a'));
    await user.type(keyField(), ' new-key ');
    await save();
    expect(sent()).toMatchObject({ api_key: 'new-key' });
  });

  it('is removed only when asked', async () => {
    await edit(config('a'));
    await user.click(screen.getByRole('checkbox', { name: 'Remove the saved key' }));
    expect(keyField()).toBeDisabled();
    await save();
    expect(sent()).toMatchObject({ api_key: '' });
  });

  it('is asked for again when the address changes', async () => {
    await edit(config('a'));
    await user.type(addressField(), '/');
    expect(screen.getByRole('button', { name: 'Update' })).toBeEnabled();

    await user.type(addressField(), 'v2');
    expect(screen.getByRole('button', { name: 'Update' })).toBeDisabled();
    expect(keyField()).toHaveAccessibleDescription(/The saved key belongs to ollama at http:\/\/one:11434/);
    await user.type(keyField(), 'new-key');
    await save();
    expect(sent()).toMatchObject({ base_url: 'http://one:11434/v2', api_key: 'new-key' });
  });

  it('is asked for again when the vendor changes, and the address stays in sight', async () => {
    await edit(config('a'));
    await user.selectOptions(screen.getByLabelText('Vendor Name'), 'openai');
    expect(addressField()).toHaveValue('http://one:11434');
    expect(screen.getByRole('button', { name: 'Update' })).toBeDisabled();
    await user.click(screen.getByRole('checkbox', { name: 'Remove the saved key' }));
    await save();
    expect(sent()).toMatchObject({ vendor_name: 'openai', api_key: '' });
  });

  it('is not asked for when there is none', async () => {
    await edit(config('a', { has_api_key: false }));
    await user.type(addressField(), '/v2');
    expect(screen.queryByRole('checkbox', { name: 'Remove the saved key' })).not.toBeInTheDocument();
    await save();
    expect(sent()).toMatchObject({ base_url: 'http://one:11434/v2' });
  });

  it('stays typed, with the reason at the field, when the server refuses', async () => {
    vi.mocked(llmApi.updateLLMConfig).mockRejectedValueOnce(refused(422, 'Please enter the API key for the new base URL.'));
    await edit(config('a'));
    await user.type(keyField(), 'k');
    await save();
    expect(await screen.findByRole('alert')).toHaveTextContent('Please enter the API key for the new base URL.');
    expect(keyField()).toHaveAccessibleDescription(/Please enter the API key for the new base URL/);
    expect(keyField()).toHaveValue('k');
  });

  it('can be copied only from a model with the same vendor and address', async () => {
    await edit(
      config('a', { has_api_key: false }), config('same', { base_url: 'http://one:11434/' }),
      config('other-address', { base_url: null }), config('other-vendor', { vendor_name: 'openai' }),
      config('no-key', { has_api_key: false }),
    );
    const names = () => Array.from((screen.getByLabelText(COPY) as HTMLSelectElement).options, (o) => o.value);
    expect(names()).toEqual(['', 'same']);
    await user.selectOptions(screen.getByLabelText(COPY), 'same');
    await user.clear(addressField());
    expect(names()).toEqual(['', 'other-address']);
    expect(screen.getByLabelText(COPY)).toHaveValue('');
    await save();
    expect(sent()).not.toHaveProperty('copy_credentials_from_config_id');
  });
});

describe('the form inside an agent', () => {
  const open = async (current?: object) => {
    vi.mocked(llmApi.listLLMConfigs).mockResolvedValue([config('one'), config('two', { base_url: null })]);
    render(<LLMConfigModal open onClose={vi.fn()} onSelect={vi.fn()} current={current as never} />);
    await waitFor(() => expect(screen.getByRole('option', { name: /one/ })).toBeInTheDocument());
  };

  it('offers only keys that fit, and shows why nothing was saved', async () => {
    vi.mocked(llmApi.createLLMConfig).mockRejectedValueOnce(refused(422, 'An API key can only be copied.'));
    await open();
    await user.click(screen.getByRole('button', { name: 'Create New' }));
    expect(screen.queryByRole('option', { name: /one/ })).not.toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText(COPY), 'two');
    await user.click(screen.getByRole('button', { name: 'Create & Use' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('An API key can only be copied.');
  });

  it('offers no new model to who may not build', async () => {
    asRole('Viewer');
    await open();
    expect(screen.queryByRole('button', { name: 'Create New' })).not.toBeInTheDocument();
  });
});

describe('who may not build', () => {
  beforeEach(() => asRole('Viewer'));

  it('sees the models without their buttons', async () => {
    vi.mocked(llmApi.listLLMConfigs).mockResolvedValue([config('a')]);
    render(<LLMConfigsPage />);
    expect(await screen.findByText('llama3')).toBeInTheDocument();
    for (const name of [/New Config/, /^Edit/, /Test/, /^Delete/]) {
      expect(screen.queryByRole('button', { name })).not.toBeInTheDocument();
    }
  });

  it('reads that comparing needs the Builder role', () => {
    vi.mocked(llmApi.listLLMConfigs).mockResolvedValue([]);
    render(<LLMComparePage />);
    expect(screen.getByText('Comparing models needs the Builder role.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Send/ })).not.toBeInTheDocument();
  });
});
