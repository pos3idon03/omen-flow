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
import type { RAGStore } from '../types/rag';

const USER_STORE: RAGStore = {
  id: 'user-1',
  name: 'Company KB',
  description: 'User-created',
  status: 'ready',
  document_count: 10,
  triple_count: 50,
  created_at: '2025-01-01',
  updated_at: '2025-01-01',
};

const THREAD_STORE: RAGStore = {
  id: 'thread-1',
  name: 'thread_thread_abc123',
  description: 'Document store for thread thread_abc123',
  status: 'ready',
  document_count: 1,
  triple_count: 0,
  created_at: '2025-06-01',
  updated_at: '2025-06-01',
};

function seedStores(overrides?: { allStores?: RAGStore[] }) {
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
    stores: [USER_STORE],
    allStores: overrides?.allStores ?? [USER_STORE, THREAD_STORE],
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
  });
  useUIStore.setState({ addToast: vi.fn() });
}

const baseProps = {
  mode: 'create' as const,
  nodeType: 'rag' as const,
  name: 'RAG Node',
  description: '',
  config: {},
  onNodeTypeChange: vi.fn(),
  onNameChange: vi.fn(),
  onDescriptionChange: vi.fn(),
  onConfigChange: vi.fn(),
  onSave: vi.fn(),
  onCancel: vi.fn(),
  saving: false,
};

describe('RAG store filtering in node config', () => {
  beforeEach(() => {
    seedStores();
  });

  it('RAG node dropdown shows both user-created and thread-scoped stores', async () => {
    const user = userEvent.setup();
    render(<WorkflowNodeConfigTabs {...baseProps} />);

    await user.click(screen.getByText('Config'));

    const select = screen.getByLabelText('Knowledge Graph Store') as HTMLSelectElement;
    const options = Array.from(select.options).map((o) => o.text);

    expect(options).toContain('Company KB (ready)');
    expect(options).toContain('thread_thread_abc123 (ready)');
  });

  it('RAG node dropdown calls fetchAllStores on mount', () => {
    const fetchAllStores = vi.fn().mockResolvedValue(undefined);
    useRAGStore.setState({ fetchAllStores });

    render(<WorkflowNodeConfigTabs {...baseProps} />);

    expect(fetchAllStores).toHaveBeenCalled();
  });

  it('shows empty message when allStores is empty', async () => {
    seedStores({ allStores: [] });
    const user = userEvent.setup();

    render(<WorkflowNodeConfigTabs {...baseProps} />);
    await user.click(screen.getByText('Config'));

    expect(screen.getByText(/No knowledge graphs available/)).toBeInTheDocument();
  });
});
