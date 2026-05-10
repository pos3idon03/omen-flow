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
  nangoAuthStatus: vi.fn().mockResolvedValue([]),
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
  makeTool({ id: '1', name: 'Gmail (Nango)', source_tool: 'nango_gmail_toolkit', tool_type: 'mcp' }),
  makeTool({ id: '2', name: 'Google Drive (Nango)', source_tool: 'nango_google_drive_toolkit', tool_type: 'nango' }),
  makeTool({ id: '3', name: 'Slack (Nango)', source_tool: 'nango_slack_toolkit', tool_type: 'nango' }),
  makeTool({ id: '4', name: 'Tavily Search', source_tool: 'tavily_search', tool_type: 'langchain' }),
  makeTool({ id: '5', name: 'My Custom Tool', source_tool: 'my_custom_mcp', is_builtin: false }),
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

describe('NodeModal – Skills tab collapsible sections', () => {
  beforeEach(() => {
    vi.clearAllMocks();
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
  });

  it('renders section headers for populated categories', async () => {
    await navigateToSkillsTab();

    expect(screen.getByTestId('skill-section-header-google')).toBeInTheDocument();
    expect(screen.getByTestId('skill-section-header-collaboration')).toBeInTheDocument();
    expect(screen.getByTestId('skill-section-header-web_search')).toBeInTheDocument();
    expect(screen.getByTestId('skill-section-header-custom')).toBeInTheDocument();
  });

  it('does not render section headers for empty categories', async () => {
    await navigateToSkillsTab();

    expect(screen.queryByTestId('skill-section-header-microsoft')).not.toBeInTheDocument();
    expect(screen.queryByTestId('skill-section-header-finance')).not.toBeInTheDocument();
    expect(screen.queryByTestId('skill-section-header-marketing')).not.toBeInTheDocument();
  });

  it('shows correct tool count per section', async () => {
    await navigateToSkillsTab();

    const googleHeader = screen.getByTestId('skill-section-header-google');
    expect(googleHeader).toHaveTextContent('2 tools');

    const collabHeader = screen.getByTestId('skill-section-header-collaboration');
    expect(collabHeader).toHaveTextContent('1 tool');
  });

  it('starts with all sections collapsed', async () => {
    await navigateToSkillsTab();

    expect(screen.queryByText('Gmail (Nango)')).not.toBeInTheDocument();
    expect(screen.queryByText('Slack (Nango)')).not.toBeInTheDocument();
    expect(screen.queryByText('My Custom Tool')).not.toBeInTheDocument();
  });

  it('expands a section when its header is clicked', async () => {
    const user = await navigateToSkillsTab();

    expect(screen.queryByText('Gmail (Nango)')).not.toBeInTheDocument();

    await user.click(screen.getByTestId('skill-section-header-google'));

    expect(screen.getByText('Gmail (Nango)')).toBeInTheDocument();
    expect(screen.getByText('Google Drive (Nango)')).toBeInTheDocument();
  });

  it('collapses an expanded section when header is clicked again', async () => {
    const user = await navigateToSkillsTab();

    await user.click(screen.getByTestId('skill-section-header-google'));
    expect(screen.getByText('Gmail (Nango)')).toBeInTheDocument();

    await user.click(screen.getByTestId('skill-section-header-google'));
    expect(screen.queryByText('Gmail (Nango)')).not.toBeInTheDocument();
  });

  it('expanding one section does not affect others', async () => {
    const user = await navigateToSkillsTab();

    await user.click(screen.getByTestId('skill-section-header-google'));

    expect(screen.getByText('Gmail (Nango)')).toBeInTheDocument();
    expect(screen.queryByText('Slack (Nango)')).not.toBeInTheDocument();
    expect(screen.queryByText('My Custom Tool')).not.toBeInTheDocument();
  });

  it('can select a tool checkbox within an expanded section', async () => {
    const user = await navigateToSkillsTab();

    await user.click(screen.getByTestId('skill-section-header-google'));

    const gmailCheckbox = within(screen.getByText('Gmail (Nango)').closest('label')!).getByRole('checkbox');
    expect(gmailCheckbox).not.toBeChecked();

    await user.click(gmailCheckbox);
    expect(gmailCheckbox).toBeChecked();
  });

  it('can deselect a previously selected tool checkbox', async () => {
    const user = await navigateToSkillsTab();

    await user.click(screen.getByTestId('skill-section-header-google'));

    const gmailCheckbox = within(screen.getByText('Gmail (Nango)').closest('label')!).getByRole('checkbox');

    await user.click(gmailCheckbox);
    expect(gmailCheckbox).toBeChecked();

    await user.click(gmailCheckbox);
    expect(gmailCheckbox).not.toBeChecked();
  });

  it('groups uncategorized tools into the Custom section', async () => {
    const user = await navigateToSkillsTab();

    await user.click(screen.getByTestId('skill-section-header-custom'));

    expect(screen.getByText('My Custom Tool')).toBeInTheDocument();
  });

  it('renders Cancel and Save buttons at the bottom', async () => {
    await navigateToSkillsTab();

    expect(screen.getByRole('button', { name: 'Cancel' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Add Node' })).toBeInTheDocument();
  });

  it('skills content area is independently scrollable so footer buttons do not overlap', async () => {
    await navigateToSkillsTab();

    const toolHeader = screen.getByTestId('skill-section-header-google');
    const contentArea = toolHeader.closest('.overflow-y-auto');
    expect(contentArea).not.toBeNull();

    const footer = screen.getByRole('button', { name: 'Add Node' }).closest('.border-t');
    expect(footer).not.toBeNull();
    expect(contentArea!.contains(footer!)).toBe(false);
  });
});
