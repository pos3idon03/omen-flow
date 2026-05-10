import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import WorkflowNodeConfigTabs from '../components/editor/WorkflowNodeConfigTabs';
import { useToolStore } from '../stores/toolStore';
import { usePromptStore } from '../stores/promptStore';
import { useTemplateStore } from '../stores/templateStore';
import { useRAGStore } from '../stores/ragStore';
import { useChannelStore } from '../stores/channelStore';
import { useLLMStore } from '../stores/llmStore';

vi.mock('../api/agents');
vi.mock('../api/rag');

const DEFAULT_PROPS = {
  mode: 'edit' as const,
  nodeType: 'agent' as const,
  name: 'Test Agent Node',
  description: 'A test agent node',
  config: {} as Record<string, unknown>,
  onNameChange: vi.fn(),
  onDescriptionChange: vi.fn(),
  onConfigChange: vi.fn(),
  onSave: vi.fn(),
  saving: false,
};

describe('WorkflowNodeConfigTabs – Knowledge tab', () => {
  beforeEach(() => {
    useToolStore.setState({ tools: [], fetchTools: vi.fn() });
    usePromptStore.setState({ prompts: [], fetchPrompts: vi.fn() });
    useTemplateStore.setState({ templates: [], fetchTemplates: vi.fn() });
    useChannelStore.setState({ channels: [], fetchChannels: vi.fn() });
    useLLMStore.setState({ configs: [], fetchConfigs: vi.fn() });
    useRAGStore.setState({
      stores: [
        { id: 'rag-1', name: 'Company KB', status: 'ready', description: '', document_count: 0, triple_count: 0, created_at: '', updated_at: null },
        { id: 'rag-2', name: 'Legal Docs', status: 'ready', description: '', document_count: 0, triple_count: 0, created_at: '', updated_at: null },
      ],
      allStores: [
        { id: 'rag-1', name: 'Company KB', status: 'ready', description: '', document_count: 0, triple_count: 0, created_at: '', updated_at: null },
        { id: 'rag-2', name: 'Legal Docs', status: 'ready', description: '', document_count: 0, triple_count: 0, created_at: '', updated_at: null },
      ],
      fetchStores: vi.fn(),
      fetchAllStores: vi.fn(),
    });
    vi.clearAllMocks();
  });

  it('renders the Knowledge tab button for agent nodes', () => {
    render(<WorkflowNodeConfigTabs {...DEFAULT_PROPS} />);
    expect(screen.getByText('Knowledge')).toBeInTheDocument();
  });

  it('does not render the Knowledge tab for non-agent nodes', () => {
    render(<WorkflowNodeConfigTabs {...DEFAULT_PROPS} nodeType="supervisor" />);
    expect(screen.queryByText('Knowledge')).not.toBeInTheDocument();
  });

  it('shows RAG store dropdown when Knowledge tab is clicked', async () => {
    const user = userEvent.setup();
    render(<WorkflowNodeConfigTabs {...DEFAULT_PROPS} />);

    await user.click(screen.getByText('Knowledge'));

    expect(screen.getByText('Knowledge Graph Store')).toBeInTheDocument();
    expect(screen.getByText('Connect a Knowledge Graph to this agent')).toBeInTheDocument();
  });

  it('lists available RAG stores in the dropdown', async () => {
    const user = userEvent.setup();
    render(<WorkflowNodeConfigTabs {...DEFAULT_PROPS} />);

    await user.click(screen.getByText('Knowledge'));

    expect(screen.getByText('-- None --')).toBeInTheDocument();
    expect(screen.getByText('Company KB (ready)')).toBeInTheDocument();
    expect(screen.getByText('Legal Docs (ready)')).toBeInTheDocument();
  });

  it('does not show retrieval options when no store is selected', async () => {
    const user = userEvent.setup();
    render(<WorkflowNodeConfigTabs {...DEFAULT_PROPS} />);

    await user.click(screen.getByText('Knowledge'));

    expect(screen.queryByText('Top K Results')).not.toBeInTheDocument();
    expect(screen.queryByText('Use Graph Traversal')).not.toBeInTheDocument();
    expect(screen.queryByText('Use Vector Similarity')).not.toBeInTheDocument();
  });

  it('shows retrieval options when a store is pre-selected via config', async () => {
    const user = userEvent.setup();
    render(
      <WorkflowNodeConfigTabs
        {...DEFAULT_PROPS}
        config={{ rag_config: { rag_store_id: 'rag-1', top_k: 10, use_graph: true, use_vector: false } }}
      />,
    );

    await user.click(screen.getByText('Knowledge'));

    expect(screen.getByText('Top K Results')).toBeInTheDocument();
    expect(screen.getByText('Use Graph Traversal')).toBeInTheDocument();
    expect(screen.getByText('Use Vector Similarity')).toBeInTheDocument();
  });

  it('calls onConfigChange with rag_config when a store is selected', async () => {
    const onConfigChange = vi.fn();
    const user = userEvent.setup();
    render(<WorkflowNodeConfigTabs {...DEFAULT_PROPS} onConfigChange={onConfigChange} />);

    await user.click(screen.getByText('Knowledge'));

    const select = screen.getByLabelText('Knowledge Graph Store');
    await user.selectOptions(select, 'rag-1');

    expect(onConfigChange).toHaveBeenCalledWith(
      expect.objectContaining({
        rag_config: expect.objectContaining({ rag_store_id: 'rag-1' }),
      }),
    );
  });

  it('removes rag_config when "None" is selected', async () => {
    const onConfigChange = vi.fn();
    const user = userEvent.setup();
    render(
      <WorkflowNodeConfigTabs
        {...DEFAULT_PROPS}
        config={{ rag_config: { rag_store_id: 'rag-1', top_k: 5, use_graph: true, use_vector: true } }}
        onConfigChange={onConfigChange}
      />,
    );

    await user.click(screen.getByText('Knowledge'));

    const select = screen.getByLabelText('Knowledge Graph Store');
    await user.selectOptions(select, '');

    const lastCall = onConfigChange.mock.calls[onConfigChange.mock.calls.length - 1][0];
    expect(lastCall.rag_config).toBeUndefined();
  });

  it('shows empty state message when no RAG stores exist', async () => {
    useRAGStore.setState({ stores: [], allStores: [], fetchStores: vi.fn(), fetchAllStores: vi.fn() });
    const user = userEvent.setup();
    render(<WorkflowNodeConfigTabs {...DEFAULT_PROPS} />);

    await user.click(screen.getByText('Knowledge'));

    expect(screen.getByText(/No knowledge graphs available/)).toBeInTheDocument();
  });
});
