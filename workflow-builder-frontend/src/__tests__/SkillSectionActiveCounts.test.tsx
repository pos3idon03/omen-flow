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
  makeTool({ id: '1', name: 'Excel', source_tool: 'excel_toolkit' }),
  makeTool({ id: '2', name: 'Word', source_tool: 'word_toolkit' }),
  makeTool({ id: '3', name: 'Server with a key', source_tool: '', is_builtin: false, has_api_key: true }),
  makeTool({ id: '4', name: 'Server without its key', source_tool: '', is_builtin: false, auth_method: 'bearer' }),
  makeTool({ id: '5', name: 'Open server', source_tool: '', is_builtin: false, auth_method: 'none' }),
  makeTool({ id: '6', name: 'Google Maps', source_tool: 'google_maps_toolkit' }),
  makeTool({ id: '7', name: 'Yahoo Finance', source_tool: 'yahoo_finance_toolkit' }),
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
    currentStore: null,
    loading: false,
    error: null,
    fetchStores: vi.fn().mockResolvedValue(undefined),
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

    // Office tools need no key, Google Maps does.
    expect(screen.getByTestId('skill-section-header-search')).toHaveTextContent('Active: 0/1');
    expect(screen.getByTestId('skill-section-header-office')).toHaveTextContent('Active: 2/2');
    expect(screen.getByTestId('skill-section-header-finance')).toHaveTextContent('Active: 1/1');
    // One custom server has no key yet.
    expect(screen.getByTestId('skill-section-header-custom')).toHaveTextContent('Active: 2/3');
  });

  it('shows Enabled: 0/N when no tools are checked', async () => {
    await navigateToSkillsTab();

    const officeHeader = screen.getByTestId('skill-section-header-office');
    expect(officeHeader).toHaveTextContent('Enabled: 0/2');

    expect(screen.getByTestId('skill-section-header-custom')).toHaveTextContent('Enabled: 0/3');
  });

  it('updates Enabled count when a tool checkbox is toggled', async () => {
    const user = await navigateToSkillsTab();

    const officeHeader = screen.getByTestId('skill-section-header-office');
    expect(officeHeader).toHaveTextContent('Enabled: 0/2');

    // Expand and check Excel
    await user.click(officeHeader);
    const excelCheckbox = within(
      screen.getByText('Excel').closest('label')!,
    ).getByRole('checkbox');
    await user.click(excelCheckbox);

    expect(officeHeader).toHaveTextContent('Enabled: 1/2');
  });

  it('shows both Active and Enabled labels with pipe separator', async () => {
    await navigateToSkillsTab();

    const officeHeader = screen.getByTestId('skill-section-header-office');
    expect(officeHeader).toHaveTextContent('Active:');
    expect(officeHeader).toHaveTextContent('|');
    expect(officeHeader).toHaveTextContent('Enabled:');
  });

  it('decrements Enabled count when a tool is unchecked', async () => {
    const user = await navigateToSkillsTab();

    const officeHeader = screen.getByTestId('skill-section-header-office');
    await user.click(officeHeader);

    const excelCheckbox = within(
      screen.getByText('Excel').closest('label')!,
    ).getByRole('checkbox');

    await user.click(excelCheckbox);
    expect(officeHeader).toHaveTextContent('Enabled: 1/2');

    await user.click(excelCheckbox);
    expect(officeHeader).toHaveTextContent('Enabled: 0/2');
  });
});
