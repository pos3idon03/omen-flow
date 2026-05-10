import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import NodeModal from '../components/modals/NodeModal';
import { useToolStore } from '../stores/toolStore';
import { usePromptStore } from '../stores/promptStore';
import { useRAGStore } from '../stores/ragStore';
import { useChannelStore } from '../stores/channelStore';
import { useDepartmentStore } from '../stores/departmentStore';
import { useTemplateStore } from '../stores/templateStore';
import type { ToolResponse } from '../types/tool';

vi.mock('../api/tools', () => ({
  nangoAuthStatus: vi.fn().mockResolvedValue([
    { source_tool: 'nango_gmail_toolkit', connected: true },
    { source_tool: 'nango_outlook_toolkit', connected: false },
    { source_tool: 'nango_slack_toolkit', connected: true },
  ]),
  nangoAuthStart: vi.fn(),
  nangoSaveConnection: vi.fn(),
  nangoAuthDisconnect: vi.fn(),
  runToolPlayground: vi.fn(),
}));

const makeTool = (overrides: Partial<ToolResponse> = {}): ToolResponse => ({
  id: crypto.randomUUID(),
  name: overrides.source_tool ?? 'test_tool',
  description: 'A test tool',
  instructions: '',
  source_tool: 'test_tool',
  url: '',
  transport: 'http',
  has_api_key: false,
  tool_type: 'mcp',
  is_builtin: true,
  auth_method: 'api_key_query',
  ...overrides,
});

const SEED_TOOLS: ToolResponse[] = [
  makeTool({ id: '1', name: 'Gmail (Nango)', source_tool: 'nango_gmail_toolkit' }),
  makeTool({ id: '2', name: 'Outlook (Nango)', source_tool: 'nango_outlook_toolkit' }),
  makeTool({ id: '3', name: 'Slack (Nango)', source_tool: 'nango_slack_toolkit' }),
  makeTool({ id: '4', name: 'Tavily Search', source_tool: 'tavily_search', has_api_key: true, auth_method: 'api_key_query' }),
  makeTool({ id: '5', name: 'Firecrawl', source_tool: 'firecrawl_toolkit', has_api_key: false, auth_method: 'bearer' }),
  makeTool({ id: '6', name: 'My Custom Tool', source_tool: 'my_custom_mcp', is_builtin: false }),
];

const mockOnSave = vi.fn().mockResolvedValue(undefined);
const mockOnClose = vi.fn();

function renderSkillsTab() {
  render(
    <NodeModal
      open={true}
      onClose={mockOnClose}
      mode="create"
      nodeType="agent"
      onSave={mockOnSave}
    />,
  );
}

async function navigateToSkillsTab() {
  const user = userEvent.setup();
  renderSkillsTab();
  const skillsTab = screen.getByRole('button', { name: 'Skills' });
  await user.click(skillsTab);
  return user;
}

function initStores() {
  useToolStore.setState({
    tools: SEED_TOOLS,
    loading: false,
    error: null,
    fetchTools: vi.fn().mockResolvedValue(undefined),
    createTool: vi.fn(),
    updateTool: vi.fn(),
    deleteTool: vi.fn(),
    testConnection: vi.fn(),
  });
  usePromptStore.setState({
    prompts: [],
    loading: false,
    error: null,
    fetchPrompts: vi.fn().mockResolvedValue(undefined),
    createPrompt: vi.fn(),
    updatePrompt: vi.fn(),
    deletePrompt: vi.fn(),
  });
  useRAGStore.setState({
    stores: [],
    allStores: [],
    currentStore: null,
    loading: false,
    error: null,
    fetchStores: vi.fn().mockResolvedValue(undefined),
    fetchAllStores: vi.fn().mockResolvedValue(undefined),
    fetchStore: vi.fn(),
    createStore: vi.fn(),
    deleteStore: vi.fn(),
  });
  useChannelStore.setState({
    channels: [],
    routingLogs: [],
    routingLogsTotal: 0,
    loading: false,
    error: null,
    fetchChannels: vi.fn().mockResolvedValue(undefined),
    createChannel: vi.fn(),
    updateChannel: vi.fn(),
    deleteChannel: vi.fn(),
  });
  useDepartmentStore.setState({
    departments: [],
    loading: false,
    error: null,
    fetchDepartments: vi.fn().mockResolvedValue(undefined),
    createDepartment: vi.fn(),
    updateDepartment: vi.fn(),
    deleteDepartment: vi.fn(),
  });
  useTemplateStore.setState({
    templates: [],
    loading: false,
    error: null,
    fetchTemplates: vi.fn().mockResolvedValue(undefined),
    uploadTemplate: vi.fn(),
    deleteTemplate: vi.fn(),
  });
}

describe('Skills tab – Active and Enabled counts in section headers', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    initStores();
  });

  it('shows Active count reflecting authorization status per section', async () => {
    await navigateToSkillsTab();

    const emailHeader = screen.getByTestId('skill-section-header-email');
    expect(within(emailHeader).getByText(/Active:/)).toBeInTheDocument();
    // Gmail connected, Outlook not => Active: 1/2
    expect(emailHeader).toHaveTextContent('Active: 1/2');

    const messagingHeader = screen.getByTestId('skill-section-header-messaging');
    // Slack connected => Active: 1/1
    expect(messagingHeader).toHaveTextContent('Active: 1/1');
  });

  it('shows Enabled: 0/N when no tools are checked', async () => {
    await navigateToSkillsTab();

    const emailHeader = screen.getByTestId('skill-section-header-email');
    expect(emailHeader).toHaveTextContent('Enabled: 0/2');

    const searchHeader = screen.getByTestId('skill-section-header-search');
    // Tavily + Firecrawl in search
    expect(searchHeader).toHaveTextContent('Enabled: 0/2');
  });

  it('updates Enabled count when a tool checkbox is toggled', async () => {
    const user = await navigateToSkillsTab();

    const emailHeader = screen.getByTestId('skill-section-header-email');
    expect(emailHeader).toHaveTextContent('Enabled: 0/2');

    // Expand and check Gmail
    await user.click(emailHeader);
    const gmailCheckbox = within(
      screen.getByText('Gmail (Nango)').closest('label')!,
    ).getByRole('checkbox');
    await user.click(gmailCheckbox);

    expect(emailHeader).toHaveTextContent('Enabled: 1/2');
  });

  it('shows active count for search tools with has_api_key', async () => {
    await navigateToSkillsTab();

    const searchHeader = screen.getByTestId('skill-section-header-search');
    // Tavily has_api_key=true (authorized), Firecrawl has_api_key=false (not authorized)
    expect(searchHeader).toHaveTextContent('Active: 1/2');
  });

  it('shows both Active and Enabled labels with pipe separator', async () => {
    await navigateToSkillsTab();

    const emailHeader = screen.getByTestId('skill-section-header-email');
    expect(emailHeader).toHaveTextContent('Active:');
    expect(emailHeader).toHaveTextContent('|');
    expect(emailHeader).toHaveTextContent('Enabled:');
  });

  it('decrements Enabled count when a tool is unchecked', async () => {
    const user = await navigateToSkillsTab();

    const emailHeader = screen.getByTestId('skill-section-header-email');
    await user.click(emailHeader);

    const gmailCheckbox = within(
      screen.getByText('Gmail (Nango)').closest('label')!,
    ).getByRole('checkbox');

    await user.click(gmailCheckbox);
    expect(emailHeader).toHaveTextContent('Enabled: 1/2');

    await user.click(gmailCheckbox);
    expect(emailHeader).toHaveTextContent('Enabled: 0/2');
  });
});
