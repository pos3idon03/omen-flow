import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import DashboardPage from '../pages/DashboardPage';
import ToolsPage from '../pages/ToolsPage';
import LLMVendorsPage from '../pages/LLMVendorsPage';
import LLMConfigsPage from '../pages/LLMConfigsPage';
import PromptsPage from '../pages/PromptsPage';
import RAGPage from '../pages/RAGPage';
import { useWorkflowStore } from '../stores/workflowStore';
import { useToolStore } from '../stores/toolStore';
import { useLLMVendorsStore } from '../stores/llmVendorsStore';
import { useLLMStore } from '../stores/llmStore';
import { usePromptStore } from '../stores/promptStore';
import { useRAGStore } from '../stores/ragStore';
import { useUIStore } from '../stores/uiStore';
import { useChannelStore } from '../stores/channelStore';

vi.mock('../api/tools', () => ({
  nangoAuthStart: vi.fn(),
  nangoSaveConnection: vi.fn(),
  nangoAuthStatus: vi.fn().mockResolvedValue([]),
  nangoAuthDisconnect: vi.fn(),
  runToolPlayground: vi.fn(),
}));

function wrap(ui: React.ReactElement, path = '/') {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="*" element={ui} />
      </Routes>
    </MemoryRouter>,
  );
}

describe('DashboardPage search filtering', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    useWorkflowStore.setState({
      workflows: [
        { id: '1', name: 'Invoice Processing', description: 'Handles invoices', node_count: 3, edge_count: 2, created_at: '2025-01-01', updated_at: '2025-01-01', triggers: [], pii_guard_config: null, schedule_config: null },
        { id: '2', name: 'Email Classifier', description: 'Classifies emails', node_count: 5, edge_count: 4, created_at: '2025-01-02', updated_at: '2025-01-02', triggers: [], pii_guard_config: null, schedule_config: null },
        { id: '3', name: 'Data Pipeline', description: 'Processes raw data', node_count: 2, edge_count: 1, created_at: '2025-01-03', updated_at: '2025-01-03', triggers: [], pii_guard_config: null, schedule_config: null },
      ],
      loading: false,
      error: null,
      fetchWorkflows: vi.fn().mockResolvedValue(undefined),
      createWorkflow: vi.fn(),
      updateWorkflow: vi.fn(),
      deleteWorkflow: vi.fn(),
    });
    useChannelStore.setState({
      routingLogs: [],
      routingLogsTotal: 0,
      loading: false,
      error: null,
      fetchRoutingLogs: vi.fn().mockResolvedValue(undefined),
    });
    useUIStore.setState({ addToast: vi.fn() });
  });

  it('shows all workflows when search is empty', () => {
    wrap(<DashboardPage />);
    expect(screen.getByText('Invoice Processing')).toBeInTheDocument();
    expect(screen.getByText('Email Classifier')).toBeInTheDocument();
    expect(screen.getByText('Data Pipeline')).toBeInTheDocument();
  });

  it('filters workflows by name', async () => {
    const user = userEvent.setup();
    wrap(<DashboardPage />);

    await user.type(screen.getByPlaceholderText('Search workflows...'), 'invoice');

    expect(screen.getByText('Invoice Processing')).toBeInTheDocument();
    expect(screen.queryByText('Email Classifier')).not.toBeInTheDocument();
    expect(screen.queryByText('Data Pipeline')).not.toBeInTheDocument();
  });

  it('filters workflows by description', async () => {
    const user = userEvent.setup();
    wrap(<DashboardPage />);

    await user.type(screen.getByPlaceholderText('Search workflows...'), 'raw data');

    expect(screen.getByText('Data Pipeline')).toBeInTheDocument();
    expect(screen.queryByText('Invoice Processing')).not.toBeInTheDocument();
  });

  it('is case-insensitive', async () => {
    const user = userEvent.setup();
    wrap(<DashboardPage />);

    await user.type(screen.getByPlaceholderText('Search workflows...'), 'EMAIL');

    expect(screen.getByText('Email Classifier')).toBeInTheDocument();
  });
});

describe('ToolsPage search filtering', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    useToolStore.setState({
      tools: [
        { id: '1', name: 'nango_gmail_toolkit', description: 'Email tool', instructions: '', source_tool: 'nango_gmail_toolkit', url: '', transport: 'http', has_api_key: false, tool_type: 'mcp', is_builtin: true, auth_method: 'api_key_query' },
        { id: '2', name: 'tavily_search', description: 'Web search', instructions: '', source_tool: 'tavily_search', url: '', transport: 'http', has_api_key: false, tool_type: 'langchain', is_builtin: true, auth_method: 'api_key_query' },
        { id: '3', name: 'my_custom_tool', description: 'Custom integration', instructions: '', source_tool: 'my_custom_tool', url: 'http://example.com', transport: 'http', has_api_key: false, tool_type: 'mcp', is_builtin: false, auth_method: 'bearer' },
      ],
      loading: false,
      error: null,
      fetchTools: vi.fn().mockResolvedValue(undefined),
      createTool: vi.fn(),
      updateTool: vi.fn(),
      deleteTool: vi.fn(),
      testConnection: vi.fn(),
    });
    useUIStore.setState({ addToast: vi.fn() });
  });

  it('filters tools by name, keeping only matching categories in sidebar', async () => {
    const user = userEvent.setup();
    wrap(<ToolsPage />, '/tools');

    await user.type(screen.getByPlaceholderText('Search tools...'), 'nango_gmail');

    expect(screen.getByTestId('category-email')).toBeInTheDocument();
    expect(screen.queryByTestId('category-search')).not.toBeInTheDocument();
    expect(screen.queryByTestId('category-custom')).not.toBeInTheDocument();
  });

  it('filters tools by description', async () => {
    const user = userEvent.setup();
    wrap(<ToolsPage />, '/tools');

    await user.type(screen.getByPlaceholderText('Search tools...'), 'Web search');

    expect(screen.getByTestId('category-search')).toBeInTheDocument();
    expect(screen.queryByTestId('category-email')).not.toBeInTheDocument();
  });

  it('hides categories with no matching tools', async () => {
    const user = userEvent.setup();
    wrap(<ToolsPage />, '/tools');

    await user.type(screen.getByPlaceholderText('Search tools...'), 'custom');

    expect(screen.getByTestId('category-custom')).toBeInTheDocument();
    expect(screen.queryByTestId('category-email')).not.toBeInTheDocument();
    expect(screen.queryByTestId('category-search')).not.toBeInTheDocument();
  });
});

describe('LLMVendorsPage search filtering', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    useLLMVendorsStore.setState({
      vendors: [
        { id: '1', vendor_name: 'openai', model_name: 'gpt-4o', input_cost_per_million_tokens: 2.5, output_cost_per_million_tokens: 10 },
        { id: '2', vendor_name: 'anthropic', model_name: 'claude-3-5-sonnet', input_cost_per_million_tokens: 3, output_cost_per_million_tokens: 15 },
        { id: '3', vendor_name: 'google', model_name: 'gemini-pro', input_cost_per_million_tokens: 1, output_cost_per_million_tokens: 5 },
      ],
      loading: false,
      error: null,
      fetchVendors: vi.fn().mockResolvedValue(undefined),
      createVendor: vi.fn(),
      updateVendor: vi.fn(),
      deleteVendor: vi.fn(),
    });
    useUIStore.setState({ addToast: vi.fn() });
  });

  it('filters vendors by vendor_name', async () => {
    const user = userEvent.setup();
    wrap(<LLMVendorsPage />, '/llm-vendors');

    await user.type(screen.getByPlaceholderText('Search vendors...'), 'anthropic');

    expect(screen.getByText('claude-3-5-sonnet')).toBeInTheDocument();
    expect(screen.queryByText('gpt-4o')).not.toBeInTheDocument();
    expect(screen.queryByText('gemini-pro')).not.toBeInTheDocument();
  });

  it('filters vendors by model_name', async () => {
    const user = userEvent.setup();
    wrap(<LLMVendorsPage />, '/llm-vendors');

    await user.type(screen.getByPlaceholderText('Search vendors...'), 'gemini');

    expect(screen.getByText('gemini-pro')).toBeInTheDocument();
    expect(screen.queryByText('gpt-4o')).not.toBeInTheDocument();
  });
});

describe('LLMConfigsPage search filtering', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    useLLMStore.setState({
      configs: [
        { id: '1', vendor_name: 'openai', name: 'gpt-4o', type: 'read_only', status: 'production', max_tokens: 4096, temperature: 0, has_api_key: true, base_url: null, notes: 'Default chat stack' },
        { id: '2', vendor_name: 'anthropic', name: 'claude-3-5-sonnet', type: 'reasoning', status: 'beta', max_tokens: 8192, temperature: 0.5, has_api_key: false, base_url: null, notes: null },
      ],
      loading: false,
      error: null,
      fetchConfigs: vi.fn().mockResolvedValue(undefined),
      createConfig: vi.fn(),
      updateConfig: vi.fn(),
      testConnection: vi.fn(),
    });
    useLLMVendorsStore.setState({
      vendors: [],
      loading: false,
      error: null,
      fetchVendors: vi.fn().mockResolvedValue(undefined),
    });
    useUIStore.setState({ addToast: vi.fn() });
  });

  it('filters configs by vendor_name', async () => {
    const user = userEvent.setup();
    render(<LLMConfigsPage />);

    await user.type(screen.getByPlaceholderText('Search configs...'), 'anthropic');

    expect(screen.getByText('claude-3-5-sonnet')).toBeInTheDocument();
    expect(screen.queryByText('gpt-4o')).not.toBeInTheDocument();
  });

  it('filters configs by type', async () => {
    const user = userEvent.setup();
    render(<LLMConfigsPage />);

    await user.type(screen.getByPlaceholderText('Search configs...'), 'reasoning');

    expect(screen.getByText('claude-3-5-sonnet')).toBeInTheDocument();
    expect(screen.queryByText('gpt-4o')).not.toBeInTheDocument();
  });

  it('filters configs by status', async () => {
    const user = userEvent.setup();
    render(<LLMConfigsPage />);

    await user.type(screen.getByPlaceholderText('Search configs...'), 'beta');

    expect(screen.getByText('claude-3-5-sonnet')).toBeInTheDocument();
    expect(screen.queryByText('gpt-4o')).not.toBeInTheDocument();
  });

  it('filters configs by notes text', async () => {
    const user = userEvent.setup();
    render(<LLMConfigsPage />);

    await user.type(screen.getByPlaceholderText('Search configs...'), 'chat stack');

    expect(screen.getByText('gpt-4o')).toBeInTheDocument();
    expect(screen.queryByText('claude-3-5-sonnet')).not.toBeInTheDocument();
  });
});

describe('PromptsPage search filtering', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    usePromptStore.setState({
      prompts: [
        { id: '1', name: 'Billing Agent', role: 'Billing specialist', task: 'Answer billing questions', constraints: '', structure: '' },
        { id: '2', name: 'Support Agent', role: 'Support rep', task: 'Resolve tickets', constraints: '', structure: '' },
      ],
      loading: false,
      error: null,
      fetchPrompts: vi.fn().mockResolvedValue(undefined),
      createPrompt: vi.fn(),
      updatePrompt: vi.fn(),
      deletePrompt: vi.fn(),
    });
    useUIStore.setState({ addToast: vi.fn() });
  });

  it('filters prompts by name', async () => {
    const user = userEvent.setup();
    render(<PromptsPage />);

    await user.type(screen.getByPlaceholderText('Search prompts...'), 'billing');

    expect(screen.getByText('Billing Agent')).toBeInTheDocument();
    expect(screen.queryByText('Support Agent')).not.toBeInTheDocument();
  });

  it('filters prompts by role', async () => {
    const user = userEvent.setup();
    render(<PromptsPage />);

    await user.type(screen.getByPlaceholderText('Search prompts...'), 'support rep');

    expect(screen.getByText('Support Agent')).toBeInTheDocument();
    expect(screen.queryByText('Billing Agent')).not.toBeInTheDocument();
  });

  it('filters prompts by task', async () => {
    const user = userEvent.setup();
    render(<PromptsPage />);

    await user.type(screen.getByPlaceholderText('Search prompts...'), 'tickets');

    expect(screen.getByText('Support Agent')).toBeInTheDocument();
    expect(screen.queryByText('Billing Agent')).not.toBeInTheDocument();
  });
});

describe('RAGPage search filtering', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    useRAGStore.setState({
      stores: [
        { id: '1', name: 'Company KB', description: 'Internal knowledge', status: 'ready', document_count: 10, triple_count: 50, created_at: '2025-01-01', updated_at: '2025-01-01' },
        { id: '2', name: 'Product Docs', description: 'Product documentation', status: 'processing', document_count: 5, triple_count: 0, created_at: '2025-01-02', updated_at: '2025-01-02' },
        { id: '3', name: 'FAQ Store', description: 'Frequently asked questions', status: 'draft', document_count: 0, triple_count: 0, created_at: '2025-01-03', updated_at: '2025-01-03' },
      ],
      allStores: [],
      currentStore: null,
      loading: false,
      error: null,
      fetchStores: vi.fn().mockResolvedValue(undefined),
      fetchAllStores: vi.fn().mockResolvedValue(undefined),
      createStore: vi.fn(),
      deleteStore: vi.fn(),
    });
    useUIStore.setState({ addToast: vi.fn() });
  });

  it('filters knowledge graphs by name', async () => {
    const user = userEvent.setup();
    wrap(<RAGPage />, '/rag');

    await user.type(screen.getByPlaceholderText('Search knowledge graphs...'), 'product');

    expect(screen.getByText('Product Docs')).toBeInTheDocument();
    expect(screen.queryByText('Company KB')).not.toBeInTheDocument();
    expect(screen.queryByText('FAQ Store')).not.toBeInTheDocument();
  });

  it('filters knowledge graphs by description', async () => {
    const user = userEvent.setup();
    wrap(<RAGPage />, '/rag');

    await user.type(screen.getByPlaceholderText('Search knowledge graphs...'), 'frequently');

    expect(screen.getByText('FAQ Store')).toBeInTheDocument();
    expect(screen.queryByText('Company KB')).not.toBeInTheDocument();
  });

  it('filters knowledge graphs by status', async () => {
    const user = userEvent.setup();
    wrap(<RAGPage />, '/rag');

    await user.type(screen.getByPlaceholderText('Search knowledge graphs...'), 'processing');

    expect(screen.getByText('Product Docs')).toBeInTheDocument();
    expect(screen.queryByText('Company KB')).not.toBeInTheDocument();
    expect(screen.queryByText('FAQ Store')).not.toBeInTheDocument();
  });
});
