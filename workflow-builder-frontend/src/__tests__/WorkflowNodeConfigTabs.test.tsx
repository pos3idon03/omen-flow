import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import WorkflowNodeConfigTabs from '../components/editor/WorkflowNodeConfigTabs';
import { useToolStore } from '../stores/toolStore';
import { usePromptStore } from '../stores/promptStore';
import { useRAGStore } from '../stores/ragStore';
import { useChannelStore } from '../stores/channelStore';
import { useDepartmentStore } from '../stores/departmentStore';
import { useTemplateStore } from '../stores/templateStore';
import { useLLMStore } from '../stores/llmStore';
import { useUIStore } from '../stores/uiStore';
import type { NodeType } from '../types/node';
import { asRole } from './asRole';

const mockOnSave = vi.fn();
const mockOnCancel = vi.fn();
const mockOnNameChange = vi.fn();
const mockOnDescriptionChange = vi.fn();
const mockOnConfigChange = vi.fn();
const mockOnDepartmentChange = vi.fn();

function seedStores() {
  useToolStore.setState({
    tools: [],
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
  useLLMStore.setState({
    configs: [],
    loading: false,
    error: null,
    fetchConfigs: vi.fn().mockResolvedValue(undefined),
    createConfig: vi.fn(),
    updateConfig: vi.fn(),
    deleteConfig: vi.fn(),
    testConnection: vi.fn(),
  });
  useUIStore.setState({
    sidebarOpen: true,
    toasts: [],
    toggleSidebar: vi.fn(),
    setSidebarOpen: vi.fn(),
    addToast: vi.fn(),
    removeToast: vi.fn(),
  });
}

function renderTabs(
  nodeType: NodeType,
  mode: 'create' | 'edit' = 'edit',
  configOverride: Record<string, unknown> = {},
) {
  return render(
    <WorkflowNodeConfigTabs
      mode={mode}
      nodeType={nodeType}
      name="Test Node"
      description="A test node"
      config={configOverride}
      departmentId=""
      onNameChange={mockOnNameChange}
      onDescriptionChange={mockOnDescriptionChange}
      onConfigChange={mockOnConfigChange}
      onDepartmentChange={mockOnDepartmentChange}
      onSave={mockOnSave}
      onCancel={mockOnCancel}
      saving={false}
    />,
  );
}

describe('WorkflowNodeConfigTabs', () => {
  beforeEach(() => {
    asRole('Builder');
    vi.clearAllMocks();
    seedStores();
  });

  it('renders General, LLM, Prompt, Skills, Templates, Config tabs for agent nodes', () => {
    renderTabs('agent');
    expect(screen.getByRole('button', { name: 'General' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'LLM' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Prompt' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Skills' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Templates' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Config' })).toBeInTheDocument();
  });

  it('renders General, LLM, Prompt, Config tabs for supervisor nodes', () => {
    renderTabs('supervisor');
    expect(screen.getByRole('button', { name: 'General' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'LLM' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Prompt' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Config' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Skills' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Templates' })).not.toBeInTheDocument();
  });

  it('renders General and Config tabs for router nodes', () => {
    renderTabs('router');
    expect(screen.getByRole('button', { name: 'General' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Config' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'LLM' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Prompt' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Skills' })).not.toBeInTheDocument();
  });

  it('renders General and Config tabs for trigger nodes', () => {
    renderTabs('trigger');
    expect(screen.getByRole('button', { name: 'General' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Config' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'LLM' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Prompt' })).not.toBeInTheDocument();
  });

  it('renders General, LLM, Prompt, Config tabs for human nodes', () => {
    renderTabs('human');
    expect(screen.getByRole('button', { name: 'General' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'LLM' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Prompt' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Config' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Skills' })).not.toBeInTheDocument();
  });

  it('renders Save Changes button in edit mode', () => {
    renderTabs('agent', 'edit');
    expect(screen.getByRole('button', { name: 'Save Changes' })).toBeInTheDocument();
  });

  it('renders Add Node button in create mode', () => {
    renderTabs('agent', 'create');
    expect(screen.getByRole('button', { name: 'Add Node' })).toBeInTheDocument();
  });

  it('renders Cancel button when onCancel is provided', () => {
    renderTabs('agent');
    expect(screen.getByRole('button', { name: 'Cancel' })).toBeInTheDocument();
  });

  it('switches to Config tab when clicked', async () => {
    const user = userEvent.setup();
    renderTabs('agent');

    await user.click(screen.getByRole('button', { name: 'Config' }));
    expect(screen.getByText('Execution Mode')).toBeInTheDocument();
  });

  it('starts on the General tab with name input', () => {
    renderTabs('agent');
    expect(screen.getByDisplayValue('Test Node')).toBeInTheDocument();
  });

  it('disables save button when name is empty', () => {
    render(
      <WorkflowNodeConfigTabs
        mode="edit"
        nodeType="agent"
        name=""
        description=""
        config={{}}
        departmentId=""
        onNameChange={mockOnNameChange}
        onDescriptionChange={mockOnDescriptionChange}
        onConfigChange={mockOnConfigChange}
        onDepartmentChange={mockOnDepartmentChange}
        onSave={mockOnSave}
        saving={false}
      />,
    );
    expect(screen.getByRole('button', { name: 'Save Changes' })).toBeDisabled();
  });

  it('renders inline prompt TextAreas on the Prompt tab for agent nodes', async () => {
    const user = userEvent.setup();
    renderTabs('agent', 'edit', {
      prompt: { role: 'Test role', task: 'Test task', constraints: 'Test constraints', structure: 'Test structure' },
    });

    await user.click(screen.getByRole('button', { name: 'Prompt' }));

    expect(screen.getByLabelText('Role')).toBeInTheDocument();
    expect(screen.getByDisplayValue('Test role')).toBeInTheDocument();
    expect(screen.getByLabelText('Execution Protocol (SOP)')).toBeInTheDocument();
    expect(screen.getByDisplayValue('Test task')).toBeInTheDocument();
    expect(screen.getByLabelText('Constraints')).toBeInTheDocument();
    expect(screen.getByDisplayValue('Test constraints')).toBeInTheDocument();
    expect(screen.getByLabelText('Output Structure')).toBeInTheDocument();
    expect(screen.getByDisplayValue('Test structure')).toBeInTheDocument();
  });

  it('renders supervisor-specific labels on the Prompt tab', async () => {
    const user = userEvent.setup();
    renderTabs('supervisor', 'edit', {
      prompt: { role: 'Supervisor role', task: 'Operating principles', constraints: '', structure: '' },
    });

    await user.click(screen.getByRole('button', { name: 'Prompt' }));

    expect(screen.getByLabelText('Role')).toBeInTheDocument();
    expect(screen.getByDisplayValue('Supervisor role')).toBeInTheDocument();
    expect(screen.getByLabelText('Operating Principles')).toBeInTheDocument();
  });

  it('calls onConfigChange when editing a prompt field inline', async () => {
    const user = userEvent.setup();
    renderTabs('agent', 'edit', {
      prompt: { role: '', task: '', constraints: '', structure: '' },
    });

    await user.click(screen.getByRole('button', { name: 'Prompt' }));

    const roleField = screen.getByLabelText('Role');
    await user.type(roleField, 'New role');

    expect(mockOnConfigChange).toHaveBeenCalled();
    const lastCall = mockOnConfigChange.mock.calls[mockOnConfigChange.mock.calls.length - 1][0];
    expect(lastCall.prompt.role).toContain('e');
  });

  it('shows save-to-library checkbox when no linked prompt', async () => {
    const user = userEvent.setup();
    renderTabs('agent', 'edit', {
      prompt: { role: '', task: '', constraints: '', structure: '' },
    });

    await user.click(screen.getByRole('button', { name: 'Prompt' }));

    expect(screen.getByText('Save to Prompt Library on save')).toBeInTheDocument();
  });

  it('calls onConfigChange with updated execution_mode when changed', async () => {
    const user = userEvent.setup();
    renderTabs('agent', 'edit', { execution_mode: 'solo' });

    await user.click(screen.getByRole('button', { name: 'Config' }));

    const select = screen.getByLabelText('Execution Mode') as HTMLSelectElement;
    await user.selectOptions(select, 'plan_execute');

    expect(mockOnConfigChange).toHaveBeenCalled();
    const lastCall = mockOnConfigChange.mock.calls[mockOnConfigChange.mock.calls.length - 1][0];
    expect(lastCall.execution_mode).toBe('plan_execute');
  });

  it('preserves execution_mode when clearing unrelated sub-configs', async () => {
    const user = userEvent.setup();
    renderTabs('agent', 'edit', {
      execution_mode: 'solo',
      crew_config: { members: [], delegation: 'deny', max_rounds: 5 },
    });

    await user.click(screen.getByRole('button', { name: 'Config' }));

    const select = screen.getByLabelText('Execution Mode') as HTMLSelectElement;
    await user.selectOptions(select, 'debate');

    const lastCall = mockOnConfigChange.mock.calls[mockOnConfigChange.mock.calls.length - 1][0];
    expect(lastCall.execution_mode).toBe('debate');
    expect(lastCall.crew_config).toBeUndefined();
    expect(lastCall.debate_config).toEqual({
      perspectives: [],
      max_rounds: 3,
      consensus_strategy: 'synthesis',
    });
  });

  it('only calls onConfigChange once per execution mode change', async () => {
    const user = userEvent.setup();
    renderTabs('agent', 'edit', { execution_mode: 'solo' });

    await user.click(screen.getByRole('button', { name: 'Config' }));
    mockOnConfigChange.mockClear();

    const select = screen.getByLabelText('Execution Mode') as HTMLSelectElement;
    await user.selectOptions(select, 'crew');

    expect(mockOnConfigChange).toHaveBeenCalledTimes(1);
    const call = mockOnConfigChange.mock.calls[0][0];
    expect(call.execution_mode).toBe('crew');
    expect(call.crew_config).toEqual({ members: [], delegation: 'deny', max_rounds: 5 });
  });

  it('renders MarkItDown option in PDF Processing select on Config tab', async () => {
    const user = userEvent.setup();
    renderTabs('agent', 'edit', { pdf_ocr_mode: 'paddleocr' });

    await user.click(screen.getByRole('button', { name: 'Config' }));

    const pdfSelect = screen.getByLabelText('PDF Processing') as HTMLSelectElement;
    const options = Array.from(pdfSelect.options).map((o) => o.value);
    expect(options).toContain('paddleocr');
    expect(options).toContain('pymupdf');
    expect(options).toContain('markitdown');
  });

  it('offers Automatic first for PDFs, and explains it', async () => {
    const user = userEvent.setup();
    renderTabs('agent', 'edit', { pdf_ocr_mode: 'auto' });
    await user.click(screen.getByRole('button', { name: 'Config' }));
    const select = screen.getByLabelText('PDF Processing') as HTMLSelectElement;
    expect(select.options[0]).toHaveTextContent('Automatic');
    expect(select).toHaveDisplayValue('Automatic');
    expect(screen.getByText(/reads the text of the file directly.*vision model only for scanned pages/i)).toBeInTheDocument();
  });

  it('shows MarkItDown description when markitdown is selected', async () => {
    const user = userEvent.setup();
    renderTabs('agent', 'edit', { pdf_ocr_mode: 'markitdown' });

    await user.click(screen.getByRole('button', { name: 'Config' }));

    expect(screen.getByText(/MarkItDown converts the entire PDF to Markdown/)).toBeInTheDocument();
  });

  it('renders Planning Examples field for supervisor nodes on the Prompt tab', async () => {
    const user = userEvent.setup();
    renderTabs('supervisor', 'edit', {
      prompt: { role: 'Supervisor', task: '', constraints: '', structure: '', examples: 'Query: test plan' },
    });

    await user.click(screen.getByRole('button', { name: 'Prompt' }));

    const examplesField = screen.getByLabelText('Planning Examples') as HTMLTextAreaElement;
    expect(examplesField).toBeInTheDocument();
    expect(examplesField.value).toBe('Query: test plan');
  });

  it('does not render Planning Examples field for agent nodes', async () => {
    const user = userEvent.setup();
    renderTabs('agent', 'edit', {
      prompt: { role: '', task: '', constraints: '', structure: '' },
    });

    await user.click(screen.getByRole('button', { name: 'Prompt' }));

    expect(screen.queryByLabelText('Planning Examples')).not.toBeInTheDocument();
  });

  it('calls onConfigChange when editing the examples field', async () => {
    const user = userEvent.setup();
    renderTabs('supervisor', 'edit', {
      prompt: { role: '', task: '', constraints: '', structure: '', examples: '' },
    });

    await user.click(screen.getByRole('button', { name: 'Prompt' }));

    const examplesField = screen.getByLabelText('Planning Examples');
    await user.type(examplesField, 'Q');

    expect(mockOnConfigChange).toHaveBeenCalled();
    const lastCall = mockOnConfigChange.mock.calls[mockOnConfigChange.mock.calls.length - 1][0];
    expect(lastCall.prompt.examples).toContain('Q');
  });

  it('renders embedding model dropdown with embedding-type LLM configs for document_ingestion nodes', async () => {
    const user = userEvent.setup();
    useLLMStore.setState({
      ...useLLMStore.getState(),
      configs: [
        { id: 'llm-1', vendor_name: 'OpenAI', name: 'text-embedding-3-small', type: 'embedding', status: 'production', max_tokens: 0, temperature: 0, has_api_key: true },
        { id: 'llm-2', vendor_name: 'OpenAI', name: 'gpt-4o', type: 'read_only', status: 'production', max_tokens: 4096, temperature: 0.7, has_api_key: true },
        { id: 'llm-3', vendor_name: 'Cohere', name: 'embed-english-v3.0', type: 'embedding', status: 'production', max_tokens: 0, temperature: 0, has_api_key: true },
      ],
    });
    renderTabs('document_ingestion', 'edit', {});

    await user.click(screen.getByRole('button', { name: 'Config' }));

    const select = screen.getByLabelText('Embedding Model (optional)') as HTMLSelectElement;
    const options = Array.from(select.options).map((o) => o.value);
    expect(options).toContain('');
    expect(options).toContain('text-embedding-3-small');
    expect(options).toContain('embed-english-v3.0');
    expect(options).not.toContain('gpt-4o');
  });

  it('calls onConfigChange when selecting an embedding model', async () => {
    const user = userEvent.setup();
    useLLMStore.setState({
      ...useLLMStore.getState(),
      configs: [
        { id: 'llm-1', vendor_name: 'OpenAI', name: 'text-embedding-3-small', type: 'embedding', status: 'production', max_tokens: 0, temperature: 0, has_api_key: true },
      ],
    });
    renderTabs('document_ingestion', 'edit', {});

    await user.click(screen.getByRole('button', { name: 'Config' }));

    const select = screen.getByLabelText('Embedding Model (optional)') as HTMLSelectElement;
    await user.selectOptions(select, 'text-embedding-3-small');

    expect(mockOnConfigChange).toHaveBeenCalled();
    const lastCall = mockOnConfigChange.mock.calls[mockOnConfigChange.mock.calls.length - 1][0];
    expect(lastCall.embedding_model).toBe('text-embedding-3-small');
  });

  it('shows linked prompt banner when prompt_id is set', async () => {
    const user = userEvent.setup();
    usePromptStore.setState({
      ...usePromptStore.getState(),
      prompts: [{ id: 'prompt-1', name: 'My Lib Prompt', role: '', task: '', constraints: '', structure: '' }] as never,
    });
    renderTabs('agent', 'edit', {
      prompt: { role: '', task: '', constraints: '', structure: '' },
      prompt_id: 'prompt-1',
    });

    await user.click(screen.getByRole('button', { name: 'Prompt' }));

    expect(screen.getByText(/Linked to library prompt/)).toBeInTheDocument();
    const matches = screen.getAllByText('My Lib Prompt');
    expect(matches.length).toBeGreaterThanOrEqual(1);
    expect(matches.some((el) => el.tagName === 'STRONG')).toBe(true);
  });
});
