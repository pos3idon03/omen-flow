import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import AgentEditorPage from '../pages/AgentEditorPage';
import ToolsPage from '../pages/ToolsPage';
import WorkflowNodeEditorPage from '../pages/WorkflowNodeEditorPage';
import AddChannelModal from '../components/modals/AddChannelModal';
import NodeModal from '../components/modals/NodeModal';
import { useExchange } from '../hooks/useExchange';
import ImportPreviewModal from '../components/exchange/ImportPreviewModal';
import ImportReportModal from '../components/exchange/ImportReportModal';
import apiClient from '../api/client';
import { useToolStore } from '../stores/toolStore';
import { useUIStore } from '../stores/uiStore';
import { useWorkflowStore } from '../stores/workflowStore';
import { asRole } from './asRole';

const ADDRESS = 'This address cannot be used. Whoever runs the app can add its host name to ALLOWED_PRIVATE_HOSTS.';
const CHANNEL = 'The notification channel of an approval must be one of: approvals_page, slack, chat';
const refused = (status: number, text: string) => Object.assign(new Error(text), { status });
const TOOL = {
  id: 't', name: 'mine', description: '', instructions: '', source_tool: 'mine', url: 'http://10.0.0.1/mcp', transport: 'http',
  has_api_key: false, tool_type: 'mcp', is_builtin: false, auth_method: 'none',
};
const AGENT = { id: 'a', name: 'Helper', description: '', config: {}, department_id: null, created_at: null };
const NODE = { id: 'n', workflow_id: 'w', node_type: 'human', name: 'Ask', description: '', config: {}, department_id: null };

const button = (name: string | RegExp) => userEvent.click(screen.getByRole('button', { name }));
const at = (path: string, route: string, page: JSX.Element) => render(
  <MemoryRouter initialEntries={[path]}><Routes><Route path={route} element={page} /></Routes></MemoryRouter>,
);
/** It is at the form, not only in a message that goes away. */
async function showsAtForm(text: string) {
  expect(await screen.findByRole('alert')).toHaveTextContent(text);
  expect(useUIStore.getState().toasts).toEqual([]);
}

beforeEach(() => {
  asRole('Builder');
  vi.restoreAllMocks();
  useUIStore.setState({ toasts: [] });
  vi.spyOn(apiClient, 'get').mockImplementation((url) => {
    if (url === '/agents/a') return Promise.resolve({ data: AGENT });
    if (url === '/tools') return Promise.resolve({ data: { tools: [TOOL] } });
    return Promise.reject(new Error('offline'));
  });
  useToolStore.setState({ tools: [TOOL] as never, loading: false });
});

describe('a refused change', () => {
  it('of a tool is shown at its form, and goes with the next try', async () => {
    const put = vi.spyOn(apiClient, 'put').mockRejectedValueOnce(refused(422, ADDRESS));
    render(<MemoryRouter><ToolsPage /></MemoryRouter>);
    await button('Edit tool');
    await button('Update');
    await showsAtForm(ADDRESS);
    expect(screen.getByLabelText('MCP Server URL')).toHaveValue('http://10.0.0.1/mcp');
    put.mockResolvedValueOnce({ data: TOOL });
    await button('Update');
    await waitFor(() => expect(screen.queryByRole('alert')).not.toBeInTheDocument());
  });

  it('of a tool is not there when the form is opened again', async () => {
    vi.spyOn(apiClient, 'put').mockRejectedValue(refused(422, ADDRESS));
    render(<MemoryRouter><ToolsPage /></MemoryRouter>);
    await button('Edit tool');
    await button('Update');
    await showsAtForm(ADDRESS);
    await button('Cancel');
    await button('Edit tool');
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('of an agent is shown at its form', async () => {
    vi.spyOn(apiClient, 'put').mockRejectedValue(refused(422, ADDRESS));
    vi.spyOn(apiClient, 'patch').mockRejectedValue(refused(422, ADDRESS));
    at('/agents/a', '/agents/:id', <AgentEditorPage />);
    await userEvent.click(await screen.findByRole('button', { name: 'Save Changes' }));
    await showsAtForm(ADDRESS);
  });

  it('of a node is shown at its form', async () => {
    vi.spyOn(apiClient, 'put').mockRejectedValue(refused(400, CHANNEL));
    vi.spyOn(apiClient, 'patch').mockRejectedValue(refused(400, CHANNEL));
    useWorkflowStore.setState({
      currentWorkflow: { id: 'w', name: 'Flow', description: '', nodes: [NODE], edges: [] } as never, loading: false,
      fetchWorkflow: () => Promise.resolve(),
    });
    at('/workflows/w/nodes/n', '/workflows/:workflowId/nodes/:nodeId', <WorkflowNodeEditorPage />);
    await button('Save Changes');
    await showsAtForm(CHANNEL);
  });

  it('of a new node is shown at its form, which stays open', async () => {
    const onClose = vi.fn();
    render(
      <NodeModal
        open onClose={onClose} mode="create" nodeType="human" preFill={{ name: 'Ask' }}
        onSave={() => Promise.reject(refused(400, CHANNEL))}
      />,
    );
    await button('Add Node');
    await showsAtForm(CHANNEL);
    expect(onClose).not.toHaveBeenCalled();
    expect(screen.getByDisplayValue('Ask')).toBeInTheDocument();
  });
});

it('shows a test that failed as a failure, though the server answers 200', async () => {
  vi.spyOn(apiClient, 'post').mockResolvedValue({ data: { success: false, message: ADDRESS, details: {} } });
  render(<MemoryRouter><ToolsPage /></MemoryRouter>);
  await button('Test Connection');
  await userEvent.click(screen.getAllByRole('button', { name: 'Test Connection' }).pop()!);
  expect(await screen.findByRole('alert')).toHaveTextContent(`The test failed: ${ADDRESS}`);
});

describe('an import', () => {
  const BUNDLE = { schema_version: '1', workflows: [], agents: [{ id: 'a', name: 'Helper' }] };
  function Import() {
    const x = useExchange();
    return (
      <>
        <button onClick={x.openFilePicker}>Pick</button>
        <ImportPreviewModal
          open={!!x.previewBundle} onClose={x.cancelPreview} bundle={x.previewBundle} onConfirm={x.confirmImport}
          importing={x.importing} error={x.importError}
        />
        <ImportReportModal open={!!x.importReport} onClose={x.closeReport} report={x.importReport} />
      </>
    );
  }
  const pick = async () => {
    vi.spyOn(HTMLInputElement.prototype, 'click').mockImplementation(() => {});
    render(<Import />);
    await button('Pick');
    const input = [...document.querySelectorAll('input[type=file]')].pop() as HTMLInputElement;
    Object.defineProperty(input, 'files', { configurable: true, value: [{ text: async () => JSON.stringify(BUNDLE) }] });
    fireEvent.change(input);
    await screen.findByText('Import Preview');
  };

  it('that is refused says so at the preview', async () => {
    vi.spyOn(apiClient, 'post').mockRejectedValue(refused(400, CHANNEL));
    await pick();
    await button(/^Import 1 item/);
    await showsAtForm(CHANNEL);
    expect(screen.getByText('Import Preview')).toBeInTheDocument();
  });

  it('with a warning shows all of it', async () => {
    vi.spyOn(apiClient, 'post').mockResolvedValue({
      data: { workflows: [], agents: [{ new_id: 'abcdefghi', name: 'Helper' }], warnings: [{ entity_name: 'Helper', field: 'llm_config.base_url', message: ADDRESS }] },
    });
    await pick();
    await button(/^Import 1 item/);
    expect(await screen.findByText(ADDRESS)).toBeInTheDocument();
    expect(screen.getByText('Warnings (1)')).toBeInTheDocument();
  });
});

it('says whom a shared bot answers', () => {
  render(<AddChannelModal open onClose={vi.fn()} />);
  expect(screen.getByText(/answers everybody who can write to it, and runs workflows for them/)).toBeInTheDocument();
});
