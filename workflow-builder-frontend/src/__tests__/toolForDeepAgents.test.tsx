import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import ToolsPage from '../pages/ToolsPage';
import apiClient from '../api/client';
import { useToolStore } from '../stores/toolStore';
import type { ToolResponse } from '../types/tool';
import { asRole } from './asRole';
import { askFirst } from '../components/shared/askFirst';

vi.mock('../components/shared/askFirst', () => ({ askFirst: vi.fn() }));

const tool = (overrides: Partial<ToolResponse> = {}): ToolResponse => ({
  id: 't1', name: 'My Server', description: '', instructions: '', source_tool: '', url: 'https://mcp.example.com/mcp',
  transport: 'http', has_api_key: false, tool_type: 'mcp', is_builtin: false, auth_method: 'none', ...overrides,
});
const builtin = { name: 'Web Search', source_tool: 'searxng_search', is_builtin: true };

const realStore = useToolStore.getState();
const put = vi.spyOn(apiClient, 'put');
const post = vi.spyOn(apiClient, 'post');
const ask = vi.mocked(askFirst);
let saved: ToolResponse;

const theSwitch = () => screen.getByRole('switch', { name: 'Deep agents may use this tool' });
const edit = () => userEvent.click(screen.getByRole('button', { name: 'Edit tool' }));
const update = () => userEvent.click(screen.getByRole('button', { name: 'Update' }));
const show = (stored: ToolResponse) => {
  saved = stored;
  useToolStore.setState({ ...realStore, tools: [saved] });
  render(<MemoryRouter><ToolsPage /></MemoryRouter>);
};
const open = async (stored: ToolResponse) => {
  show(stored);
  await edit();
};

describe('whether deep agents may use a tool', () => {
  beforeEach(() => {
    asRole('Builder');
    ask.mockReset().mockResolvedValue(false);
    vi.spyOn(apiClient, 'get').mockImplementation(() => Promise.resolve({ data: { tools: [saved] } }));
    put.mockReset().mockImplementation((_url, body) => {
      saved = { ...saved, ...(body as Partial<ToolResponse>) };
      return Promise.resolve({ data: saved });
    });
    post.mockReset().mockImplementation((_url, body) => Promise.resolve({ data: tool(body as Partial<ToolResponse>) }));
  });

  it.each([
    ['on', true, true],
    ['off', false, false],
    ['off when the server does not say', undefined, false],
  ])('is shown as %s', async (_name, deep_agents, checked) => {
    await open(tool({ deep_agents }));
    expect(theSwitch()).toHaveAttribute('aria-checked', String(checked));
    expect(theSwitch()).toHaveAccessibleDescription(/any user's plan.*without a reviewer.*needs a reviewer on any agent is left out/i);
  });

  it.each([
    ['a server, on', {}, false],
    ['a server, off', {}, true],
    ['a built-in tool, on', builtin, false],
    ['a built-in tool, off', builtin, true],
  ])('is saved for %s', async (_name, overrides, before) => {
    await open(tool({ ...overrides, deep_agents: before }));
    await userEvent.click(theSwitch());
    await update();
    expect(put.mock.calls[0][1]).toHaveProperty('deep_agents', !before);
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    await edit();
    expect(theSwitch()).toHaveAttribute('aria-checked', String(!before));
  });

  it('is not sent when it was not changed', async () => {
    await open(tool({ deep_agents: true }));
    await update();
    expect(put.mock.calls[0][1]).not.toHaveProperty('deep_agents');
  });

  it('can be changed with the keyboard', async () => {
    await open(tool());
    theSwitch().focus();
    await userEvent.keyboard(' ');
    expect(theSwitch()).toHaveAttribute('aria-checked', 'true');
  });

  it.each([true, false])('stays as chosen after a failed save, and is sent again (saved: %s)', async (before) => {
    put.mockRejectedValueOnce(new Error('Not now.'));
    await open(tool({ deep_agents: before }));
    await userEvent.type(screen.getByLabelText('Description'), 'typed');
    await userEvent.click(theSwitch());
    await update();
    expect(await screen.findByRole('alert')).toHaveTextContent(/^Not now\.$/);
    expect(theSwitch()).toHaveAttribute('aria-checked', String(!before));
    expect(screen.getByLabelText('Description')).toHaveValue('typed');
    await update();
    expect(put.mock.calls[1][1]).toMatchObject({ description: 'typed', deep_agents: !before });
  });

  it('shows the saved value when the form is opened again after a failed save', async () => {
    put.mockRejectedValueOnce(new Error('Not now.'));
    await open(tool());
    await userEvent.click(theSwitch());
    await update();
    await screen.findByRole('alert');
    await userEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    await edit();
    expect(theSwitch()).toHaveAttribute('aria-checked', 'false');
  });

  it('cannot be changed while it is being saved', async () => {
    put.mockReturnValueOnce(new Promise(() => {}));
    await open(tool());
    await update();
    expect(theSwitch()).toBeDisabled();
  });

  it('is asked about before a change is thrown away', async () => {
    await open(tool());
    await userEvent.click(theSwitch());
    await userEvent.keyboard('{Escape}');
    expect(ask).toHaveBeenCalled();
    expect(screen.getByRole('dialog')).toBeInTheDocument();
  });

  it.each([false, true])('starts off for a new server and is sent as chosen: %s', async (on) => {
    show(tool({ deep_agents: true }));
    await edit();
    await userEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    await userEvent.click(screen.getByRole('button', { name: 'New Tool' }));
    expect(theSwitch()).toHaveAttribute('aria-checked', 'false');
    await userEvent.type(screen.getByLabelText('Name'), 'New');
    await userEvent.type(screen.getByLabelText('MCP Server URL'), 'https://x.test/mcp');
    if (on) await userEvent.click(theSwitch());
    await userEvent.click(screen.getByRole('button', { name: 'Create' }));
    expect(post.mock.calls[0][1]).toHaveProperty('deep_agents', on);
  });

  it('keeps the choice for a new server when creating it fails', async () => {
    post.mockRejectedValueOnce(new Error('Not now.'));
    show(tool());
    await userEvent.click(screen.getByRole('button', { name: 'New Tool' }));
    await userEvent.type(screen.getByLabelText('Name'), 'New');
    await userEvent.type(screen.getByLabelText('MCP Server URL'), 'https://x.test/mcp');
    await userEvent.click(theSwitch());
    await userEvent.click(screen.getByRole('button', { name: 'Create' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(/^Not now\.$/);
    expect(theSwitch()).toHaveAttribute('aria-checked', 'true');
  });
});
