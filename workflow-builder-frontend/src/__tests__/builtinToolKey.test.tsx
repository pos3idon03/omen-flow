import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import ToolsPage from '../pages/ToolsPage';
import apiClient from '../api/client';
import { useToolStore } from '../stores/toolStore';
import { useUIStore } from '../stores/uiStore';
import type { ToolResponse } from '../types/tool';
import { asRole } from './asRole';
import { askFirst } from '../components/shared/askFirst';

vi.mock('../components/shared/askFirst', () => ({ askFirst: vi.fn() }));

const tool = (name: string, source_tool: string, has_api_key = false): ToolResponse => ({
  id: source_tool, name, description: '', instructions: '', source_tool, url: '', transport: 'http',
  has_api_key, tool_type: 'mcp', is_builtin: true, auth_method: 'api_key_query',
});
const maps = (hasKey: boolean) => tool('Google Maps', 'google_maps_toolkit', hasKey);

const updateTool = vi.fn().mockResolvedValue(undefined);
const row = (name: string) => screen.getByText(name).closest('tr')!;
const show = (...tools: ToolResponse[]) => {
  useToolStore.setState({ tools, loading: false, error: null, fetchTools: vi.fn(), updateTool });
  render(<MemoryRouter><ToolsPage /></MemoryRouter>);
};
const edit = (name: string) => userEvent.click(within(row(name)).getByRole('button', { name: 'Edit tool' }));
const save = () => userEvent.click(screen.getByRole('button', { name: 'Update' }));

describe('the key of a built-in tool', () => {
  beforeEach(() => {
    asRole('Builder');
    vi.clearAllMocks();
  });

  it('is shown as missing in the list, next to a tool that needs none', () => {
    show(maps(false), tool('Web Search', 'searxng_search'));
    expect(within(row('Google Maps')).getByText('Needs a key')).toBeInTheDocument();
    expect(within(row('Google Maps')).getByText('Not Authorized')).toBeInTheDocument();
    expect(within(row('Web Search')).getByText('No Auth')).toBeInTheDocument();
    expect(screen.getByTestId('category-search')).toHaveTextContent('Search1/2');
  });

  it('is shown as set in the list', () => {
    show(maps(true));
    expect(within(row('Google Maps')).getByText('Key set')).toBeInTheDocument();
    expect(within(row('Google Maps')).getByText('Authorized')).toBeInTheDocument();
    expect(screen.queryByText('Needs a key')).not.toBeInTheDocument();
  });

  it('is asked for with what it must allow and what it costs', async () => {
    show(maps(false));
    await edit('Google Maps');
    const key = screen.getByLabelText('API Key');
    expect(key).toHaveAttribute('type', 'password');
    expect(key).toHaveAttribute('placeholder', 'Enter API key');
    expect(key).toHaveAccessibleDescription(/Maps Experience agent tools.*mapstools\.googleapis\.com.*daily quota/);
    expect(screen.queryByText(/needs no key/)).not.toBeInTheDocument();
    expect(screen.queryByLabelText('MCP Server URL')).not.toBeInTheDocument();
  });

  it('is saved when typed, without the spaces of a paste', async () => {
    show(maps(false));
    await edit('Google Maps');
    await userEvent.type(screen.getByLabelText('API Key'), ' new-key ');
    await save();
    expect(updateTool).toHaveBeenCalledWith('google_maps_toolkit', expect.objectContaining({ api_key: 'new-key' }));
  });

  it('is kept when left empty', async () => {
    show(maps(true));
    await edit('Google Maps');
    expect(screen.getByLabelText('API Key')).toHaveAttribute('placeholder', '********');
    await save();
    expect(updateTool.mock.calls[0][1]).not.toHaveProperty('api_key');
  });

  it('is not asked for on the other built-in tools', async () => {
    show(tool('Web Search', 'searxng_search'));
    await edit('Web Search');
    expect(screen.getByText(/needs no key/)).toBeInTheDocument();
    expect(screen.queryByLabelText('API Key')).not.toBeInTheDocument();
  });
});

const realStore = useToolStore.getState();
const REFUSED = 'The url of a built-in tool cannot be changed.';

describe('a built-in tool at the server', () => {
  let saved: ToolResponse;
  const put = vi.spyOn(apiClient, 'put');
  const ask = vi.mocked(askFirst);
  const open = async (stored: ToolResponse) => {
    saved = stored;
    useToolStore.setState({ ...realStore, tools: [saved] });
    render(<MemoryRouter><ToolsPage /></MemoryRouter>);
    await edit(stored.name);
  };
  const remove = () => userEvent.click(screen.getByRole('button', { name: 'Remove key' }));

  beforeEach(() => {
    asRole('Builder');
    useUIStore.setState({ toasts: [] });
    vi.spyOn(apiClient, 'get').mockImplementation(() => Promise.resolve({ data: { tools: [saved] } }));
    ask.mockReset().mockResolvedValue(true);
    put.mockReset().mockImplementation((_url, body) => {
      const { api_key } = body as { api_key?: string };
      if (api_key !== undefined) saved = { ...saved, has_api_key: !!api_key };
      return Promise.resolve({ data: saved });
    });
  });

  it('loses its key after a question that says what follows, and the list shows it as missing', async () => {
    await open(maps(true));
    await userEvent.type(screen.getByLabelText('Description'), 'typed before');
    await remove();
    expect(ask).toHaveBeenCalledWith(expect.objectContaining({
      text: expect.stringMatching(/cannot use Google Maps until.*new key.*valid at Google until/),
    }));
    expect(put.mock.calls).toEqual([['/tools/google_maps_toolkit', { api_key: '' }]]);
    expect(await within(row('Google Maps')).findByText('Needs a key')).toBeInTheDocument();
    // The form stays, with what was typed, ready for a new key.
    expect(screen.getByLabelText('Description')).toHaveValue('typed before');
    expect(screen.queryByRole('button', { name: 'Remove key' })).not.toBeInTheDocument();
    expect(screen.getByLabelText('API Key')).toHaveAttribute('placeholder', 'Enter API key');
    expect(screen.getByLabelText('API Key')).toHaveFocus();
  });

  it('keeps its key when the question is answered with no', async () => {
    ask.mockResolvedValue(false);
    await open(maps(true));
    await remove();
    expect(put).not.toHaveBeenCalled();
    expect(within(row('Google Maps')).getByText('Key set')).toBeInTheDocument();
  });

  it('offers no removal where no key is saved', async () => {
    await open(maps(false));
    expect(screen.queryByRole('button', { name: 'Remove key' })).not.toBeInTheDocument();
  });

  it('offers no removal on an external tool', async () => {
    await open({ ...maps(true), is_builtin: false });
    expect(screen.queryByRole('button', { name: 'Remove key' })).not.toBeInTheDocument();
  });

  it('says at the form why a key was not removed, and can be asked again', async () => {
    put.mockRejectedValueOnce(Object.assign(new Error('Not now.'), { status: 503 }));
    await open(maps(true));
    await remove();
    expect(await screen.findByRole('alert')).toHaveTextContent('Not now.');
    expect(within(row('Google Maps')).getByText('Key set')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Remove key' })).toBeEnabled();
  });

  it.each([maps(true), tool('Web Search', 'searxng_search')])(
    'is saved without its name, address, source or auth method: $name', async (stored) => {
      await open({ ...stored, url: 'http://searxng:8080' });
      await save();
      expect(put.mock.calls).toEqual([[`/tools/${stored.source_tool}`, { description: '', instructions: '' }]]);
    },
  );

  it('shows at the form why a save was refused', async () => {
    put.mockRejectedValueOnce(Object.assign(new Error(REFUSED), { status: 422 }));
    await open(maps(true));
    await save();
    expect(await screen.findByRole('alert')).toHaveTextContent(REFUSED);
    expect(screen.getByRole('dialog')).toBeInTheDocument();
  });

  it('never shows the key: the field is empty again after a save', async () => {
    await open(maps(false));
    await userEvent.type(screen.getByLabelText('API Key'), 'new-key');
    await save();
    expect(await within(row('Google Maps')).findByText('Key set')).toBeInTheDocument();
    await edit('Google Maps');
    expect(screen.getByLabelText('API Key')).toHaveValue('');
    expect(document.body.innerHTML).not.toContain('new-key');
  });
});
