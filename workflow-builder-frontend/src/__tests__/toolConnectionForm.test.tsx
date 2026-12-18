import { describe, it, expect, vi, beforeEach } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import ToolInstructionsPage from '../pages/ToolInstructionsPage';
import ToolsPage from '../pages/ToolsPage';
import { listMcpTools, runToolPlayground } from '../api/tools';
import { apiKeyFields, savedConnection } from '../utils/toolConnection';
import { useToolStore } from '../stores/toolStore';
import type { ToolResponse } from '../types/tool';
import { asRole } from './asRole';

vi.mock('../api/tools');

const base: ToolResponse = {
  id: 't', name: 'mine', description: '', instructions: '', source_tool: '', url: '', transport: 'http',
  has_api_key: false, tool_type: 'mcp', is_builtin: false, auth_method: 'none',
};
const command: ToolResponse = {
  ...base, transport: 'stdio', command: 'uvx', args: ['alpaca-mcp-server'], env_names: ['API_KEY', 'API_SECRET'],
};
const server: ToolResponse = { ...base, url: 'https://x.test/mcp', header_names: ['X-Team'] };

const createTool = vi.fn();
const updateTool = vi.fn();
const testConnection = vi.fn();
const field = (label: string | RegExp) => screen.getByLabelText(label);
const press = (name: string | RegExp) => userEvent.click(screen.getByRole('button', { name }));
const choose = (label: string, value: string) => userEvent.selectOptions(field(label), value);

function show(tools: ToolResponse[] = [base]) {
  useToolStore.setState({ tools, loading: false, fetchTools: vi.fn(), createTool, updateTool, testConnection });
  render(<MemoryRouter><ToolsPage /></MemoryRouter>);
}
async function create() {
  show();
  await press('New Tool');
}
async function edit(tool: ToolResponse) {
  show([tool]);
  await press('Edit tool');
}
async function paste(text: string) {
  await press('Paste JSON config');
  fireEvent.change(field('JSON config'), { target: { value: text } });
  await press('Fill in the form');
}

beforeEach(() => {
  asRole('Builder');
  vi.resetAllMocks();
});

describe('a new tool', () => {
  it('that runs a command is sent without the fields of a URL', async () => {
    await create();
    await userEvent.type(field('Name'), 'alpaca');
    await userEvent.type(field('Bearer Token'), 'left over');
    await choose('Connection', 'stdio');
    expect(screen.queryByLabelText('MCP Server URL')).not.toBeInTheDocument();
    expect(screen.queryByLabelText('Auth Method')).not.toBeInTheDocument();
    await userEvent.type(field(/^Arguments/), '--name{Enter}two words{Enter}');
    await press('Add variable');
    expect(field('Name of variable 1')).toHaveFocus();
    await userEvent.keyboard('API_KEY');
    expect(field('Value of API_KEY')).toHaveAttribute('type', 'password');
    await userEvent.type(field('Value of API_KEY'), 'secret');
    await press('Create');
    expect(createTool).toHaveBeenCalledWith({
      name: 'alpaca', description: '', instructions: '', deep_agents: false,
      transport: 'stdio', command: 'uvx', args: ['--name', 'two words'], env: { API_KEY: 'secret' },
    });
  });

  it('can have headers and the older SSE', async () => {
    await create();
    await userEvent.type(field('Name'), 'x');
    await choose('Connection', 'sse');
    await userEvent.type(field('MCP Server URL'), 'https://x.test/sse');
    await choose('Auth Method', 'none');
    await press('Add header');
    await userEvent.type(field('Name of header 1'), 'X-Team');
    await userEvent.type(field('Value of X-Team'), 'a');
    await press('Create');
    expect(createTool.mock.calls[0][0]).toMatchObject({ transport: 'sse', url: 'https://x.test/sse', headers: { 'X-Team': 'a' } });
  });

  it('is not saved with an empty or double name, a missing value or no argument', async () => {
    await create();
    await userEvent.type(field('Name'), 'x');
    await choose('Connection', 'stdio');
    await press('Create');
    expect(screen.getByRole('alert')).toHaveTextContent('Enter at least one argument');
    await userEvent.type(field(/^Arguments/), 'pkg');
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();

    await press('Add variable');
    expect(screen.getByRole('alert')).toHaveTextContent('Enter a name');
    expect(field('Name of variable 1')).toBeInvalid();
    await userEvent.type(field('Name of variable 1'), 'A');
    expect(screen.getByRole('alert')).toHaveTextContent('Enter a value for A');
    await userEvent.type(field('Value of A'), '1');
    await press('Add variable');
    await userEvent.type(field('Name of variable 2'), 'A');
    expect(screen.getByRole('alert')).toHaveTextContent('two rows for the environment variable A');
    await press('Create');
    expect(createTool).not.toHaveBeenCalled();
  });

  it('cannot send a bearer token and an Authorization header', async () => {
    await create();
    await userEvent.type(field('Name'), 'x');
    await userEvent.type(field('MCP Server URL'), 'https://x.test');
    await press('Add header');
    await userEvent.type(field('Name of header 1'), 'authorization');
    await userEvent.type(field('Value of authorization'), 'Bearer x');
    await press('Create');
    expect(screen.getByRole('alert')).toHaveTextContent('sent as the Authorization header');
    expect(createTool).not.toHaveBeenCalled();
  });
});

describe('the saved values of a tool', () => {
  it('are kept when nothing in them changes', async () => {
    await edit(command);
    expect(field('Value of API_KEY')).toHaveAttribute('placeholder', '********');
    await userEvent.type(field('Description'), 'd');
    await press('Update');
    expect(updateTool.mock.calls[0][1]).not.toHaveProperty('env');
  });

  it('are kept by name when another variable is removed', async () => {
    await edit(command);
    expect(field('Name of variable 1')).toHaveAttribute('readonly');
    await press('Remove API_SECRET');
    expect(screen.getByRole('button', { name: 'Add variable' })).toHaveFocus();
    await press('Update');
    expect(updateTool.mock.calls[0][1].env).toEqual({ API_KEY: null });
  });

  it('are asked for again when another variable gets a new value', async () => {
    await edit(command);
    await userEvent.type(field('Value of API_SECRET'), 'new');
    expect(screen.getByRole('button', { name: 'Update' })).toBeDisabled();
    expect(field('Value of API_KEY')).toHaveAccessibleDescription(/^Environment variables changed, so the saved values must be entered again/);
    await userEvent.type(field('Value of API_KEY'), 'k');
    await press('Update');
    expect(updateTool.mock.calls[0][1].env).toEqual({ API_KEY: 'k', API_SECRET: 'new' });
  });

  it('are asked for again when a variable is added, but not for an empty row', async () => {
    await edit(command);
    await press('Add variable');
    expect(screen.getByRole('button', { name: 'Update' })).toBeEnabled();
    await userEvent.type(field('Name of variable 3'), 'PROXY');
    expect(screen.getByRole('button', { name: 'Update' })).toBeDisabled();
    expect(screen.getByText(/^Environment variables changed/)).toBeInTheDocument();
  });

  it('of headers are kept by name next to a new one', async () => {
    await edit(server);
    await press('Add header');
    await userEvent.type(field('Name of header 2'), 'X-New');
    await userEvent.type(field('Value of X-New'), 'a');
    await press('Update');
    expect(updateTool.mock.calls[0][1].headers).toEqual({ 'X-Team': null, 'X-New': 'a' });
  });

  it('are kept when only spaces are put around the address, which are not sent', async () => {
    await edit({ ...server, url: 'https://x.test/mcp/' });
    fireEvent.change(field('MCP Server URL'), { target: { value: '  https://x.test/mcp/ ' } });
    await press('Update');
    expect(updateTool.mock.calls[0][1]).toMatchObject({ url: 'https://x.test/mcp/' });
    expect(updateTool.mock.calls[0][1]).not.toHaveProperty('headers');
  });

  it('are asked for again when the arguments change', async () => {
    await edit(command);
    await userEvent.type(field(/^Arguments/), '2');
    expect(screen.getByRole('button', { name: 'Update' })).toBeDisabled();
    expect(field('Value of API_KEY')).toHaveAccessibleDescription(/belong to uvx alpaca-mcp-server, so they are not sent/);
    await userEvent.type(field('Value of API_KEY'), 'k');
    await press('Remove API_SECRET');
    await press('Update');
    expect(updateTool.mock.calls[0][1]).toMatchObject({ args: ['alpaca-mcp-server2'], env: { API_KEY: 'k' } });
  });

  it('are asked for again when the address changes, but not for a slash', async () => {
    await edit(server);
    await userEvent.type(field('MCP Server URL'), '/');
    expect(screen.getByRole('button', { name: 'Update' })).toBeEnabled();
    await userEvent.type(field('MCP Server URL'), 'v2');
    expect(screen.getByRole('button', { name: 'Update' })).toBeDisabled();
    await press('Remove X-Team');
    await press('Update');
    expect(updateTool.mock.calls[0][1]).toMatchObject({ headers: {} });
  });

  it('do not hold up a change to another type', async () => {
    await edit(server);
    await choose('Connection', 'stdio');
    await userEvent.type(field(/^Arguments/), 'pkg');
    await press('Update');
    const sent = updateTool.mock.calls[0][1];
    expect(sent).toMatchObject({ transport: 'stdio', command: 'uvx', args: ['pkg'] });
    for (const name of ['url', 'headers', 'auth_method', 'api_key']) expect(sent).not.toHaveProperty(name);
  });
});

describe('a pasted config', () => {
  it('fills the form and saves nothing', async () => {
    await create();
    await paste('{"mcpServers":{"alpaca":{"command":"/usr/local/bin/uvx","args":["alpaca-mcp-server"],"env":{"K":"v"}}}}');
    expect(field('Name')).toHaveValue('alpaca');
    expect(field('Connection')).toHaveValue('stdio');
    expect(field(/^Arguments/)).toHaveValue('alpaca-mcp-server');
    expect(field('Value of K')).toHaveValue('v');
    expect(screen.queryByLabelText('JSON config')).not.toBeInTheDocument();
    expect(createTool).not.toHaveBeenCalled();
  });

  it('keeps a name that was typed, and needs no key next to its headers', async () => {
    await create();
    await userEvent.type(field('Name'), 'typed');
    await paste('{"servers":{"x":{"type":"sse","url":"https://x.test","headers":{"Authorization":"Bearer x"}}}}');
    expect(field('Name')).toHaveValue('typed');
    expect(field('Auth Method')).toHaveValue('none');
    await press('Create');
    expect(createTool.mock.calls[0][0]).toMatchObject({
      transport: 'sse', url: 'https://x.test', auth_method: 'none', headers: { Authorization: 'Bearer x' },
    });
  });

  it('with several servers asks which one', async () => {
    await create();
    await paste('{"mcpServers":{"a":{"command":"docker"},"b":{"command":"npx","args":["b-mcp"]}}}');
    expect(screen.getByText(/has 2 servers/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Fill in the form' })).toBeDisabled();
    await choose('Server', 'a');
    await press('Fill in the form');
    expect(screen.getByRole('alert')).toHaveTextContent('Only uvx and npx are supported, not docker');
    await choose('Server', 'b');
    await press('Fill in the form');
    expect(field('Name')).toHaveValue('b');
    expect(field('Command')).toHaveValue('npx');
  });
});

describe('a tool that runs a command', () => {
  it('shows its command line, is found by it and counts as authorized', async () => {
    show([command]);
    expect(screen.getByText('uvx alpaca-mcp-server')).toBeInTheDocument();
    expect(screen.getByText('Environment')).toBeInTheDocument();
    expect(screen.getByText('Authorized')).toBeInTheDocument();
    await userEvent.type(screen.getByPlaceholderText('Search tools...'), 'alpaca-mcp');
    expect(screen.getByText('uvx alpaca-mcp-server')).toBeInTheDocument();
  });

  it('says while testing that the first time takes long', async () => {
    testConnection.mockReturnValue(new Promise(() => {}));
    show([command]);
    await press('Test Connection');
    await userEvent.click(screen.getAllByRole('button', { name: 'Test Connection' })[1]);
    expect(screen.getByText(/up to two minutes/)).toBeInTheDocument();
  });

  it('says so in the playground too', async () => {
    vi.mocked(runToolPlayground).mockReturnValue(new Promise(() => {}));
    show([command]);
    await userEvent.click(screen.getByTitle('Playground'));
    expect(screen.queryByText(/up to two minutes/)).not.toBeInTheDocument();
    await userEvent.type(field('Prompt'), 'hi');
    await press('Run');
    expect(screen.getByText(/up to two minutes/)).toBeInTheDocument();
  });

  it.each([[command, true], [server, false]])('says so when its tools are listed (%#)', async (tool, says) => {
    vi.mocked(listMcpTools).mockReturnValue(new Promise(() => {}));
    useToolStore.setState({ tools: [tool] });
    render(
      <MemoryRouter initialEntries={['/tools/t/instructions']}>
        <Routes><Route path="/tools/:id/instructions" element={<ToolInstructionsPage />} /></Routes>
      </MemoryRouter>,
    );
    await press('List Tools');
    expect(screen.queryAllByText(/up to two minutes/)).toHaveLength(says ? 1 : 0);
  });

  it('with a command that is not supported is not changed to another one', async () => {
    await edit({ ...command, command: 'deno' });
    expect(field('Command')).toHaveValue('deno');
    await press('Update');
    expect(screen.getByRole('alert')).toHaveTextContent('Choose a command');
    expect(field('Command')).toBeInvalid();
    expect(updateTool).not.toHaveBeenCalled();
  });

  it('tells a viewer nothing that the server left out', () => {
    asRole('Viewer');
    show([{ ...command, command: null, args: [], env_names: [] }]);
    expect(screen.getByText('Mine')).toBeInTheDocument();
    expect(screen.getByText('Not shown')).toBeInTheDocument();
    expect(screen.getByText('Authorized')).toBeInTheDocument();
    expect(screen.queryByText('No Auth')).not.toBeInTheDocument();
  });
});

describe('the saved API key in an update', () => {
  it.each([
    ['is left to the server for a command', command, 'bearer', 'typed', true, {}],
    ['is kept without auth at the same address', server, 'none', 'typed', false, {}],
    ['is removed without auth at a new address', server, 'none', '', true, { api_key: '' }],
    ['is replaced by a typed one', server, 'bearer', 'typed', false, { api_key: 'typed' }],
    ['is kept when none is typed', server, 'bearer', '', false, {}],
  ] as const)('%s', (_, tool, authMethod, typed, keyStaysBehind, sent) => {
    expect(apiKeyFields(savedConnection(tool), authMethod, typed, keyStaysBehind)).toEqual(sent);
  });
});
