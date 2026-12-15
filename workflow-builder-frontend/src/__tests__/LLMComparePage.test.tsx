import React from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import LLMComparePage from '../pages/LLMComparePage';
import { asRole } from './asRole';
import { useLLMStore } from '../stores/llmStore';
import { useLLMCompareStore } from '../stores/llmCompareStore';
import { usePromptStore } from '../stores/promptStore';
import { useToolStore } from '../stores/toolStore';
import { uploadAttachment } from '../api/execution';
import type { ToolResponse } from '../types/tool';

const mockFetchConfigs = vi.fn().mockResolvedValue(undefined);
const mockFetchPrompts = vi.fn().mockResolvedValue(undefined);
const mockFetchTools = vi.fn().mockResolvedValue(undefined);

vi.mock('../api/llmCompare', () => ({
  streamLLMCompare: vi.fn(() => new AbortController()),
}));

vi.mock('../api/execution', () => ({
  uploadAttachment: vi.fn(),
}));

const CONFIGS = [
  {
    id: 'cfg-1',
    vendor_name: 'openai',
    name: 'gpt-4o',
    type: 'read_only' as const,
    status: 'production' as const,
    max_tokens: 4096,
    temperature: 0,
    has_api_key: true,
    base_url: null,
    notes: null,
  },
  {
    id: 'cfg-2',
    vendor_name: 'anthropic',
    name: 'claude-3-5-sonnet',
    type: 'reasoning' as const,
    status: 'production' as const,
    max_tokens: 8192,
    temperature: 0.2,
    has_api_key: true,
    base_url: null,
    notes: null,
  },
  {
    id: 'cfg-emb',
    vendor_name: 'openai',
    name: 'text-embedding-3-small',
    type: 'embedding' as const,
    status: 'production' as const,
    max_tokens: 0,
    temperature: 0,
    has_api_key: true,
    base_url: null,
    notes: null,
  },
];

const PROMPTS = [
  {
    id: 'p-1',
    name: 'Customer Support',
    description: 'A support prompt',
    role: 'Helpful assistant',
    task: 'Answer questions',
    constraints: 'Be polite',
    structure: '',
    examples: '',
  },
  {
    id: 'p-2',
    name: 'Code Review',
    description: 'Review code',
    role: 'Senior developer',
    task: 'Review pull requests',
    constraints: '',
    structure: '',
    examples: '',
  },
];

const TOOLS: ToolResponse[] = [
  {
    id: 'tool-1',
    name: 'Web Search',
    description: 'Search the web',
    instructions: '',
    source_tool: 'searxng_search',
    url: '',
    transport: 'http',
    has_api_key: true,
    tool_type: 'langchain',
    is_builtin: true,
    auth_method: 'none',
  },
  {
    id: 'tool-2',
    name: 'GitHub',
    description: 'GitHub integration',
    instructions: '',
    source_tool: 'github_mcp',
    url: '',
    transport: 'http',
    has_api_key: true,
    tool_type: 'langchain',
    is_builtin: true,
    auth_method: 'none',
  },
];

describe('LLMComparePage', () => {
  beforeEach(() => {
    asRole('Builder');
    vi.clearAllMocks();
    useLLMStore.setState({
      configs: CONFIGS,
      loading: false,
      error: null,
      fetchConfigs: mockFetchConfigs,
      createConfig: vi.fn(),
      updateConfig: vi.fn(),
      deleteConfig: vi.fn(),
      testConnection: vi.fn(),
    });
    usePromptStore.setState({
      prompts: PROMPTS,
      loading: false,
      error: null,
      fetchPrompts: mockFetchPrompts,
      createPrompt: vi.fn(),
      updatePrompt: vi.fn(),
      deletePrompt: vi.fn(),
    });
    useToolStore.setState({
      tools: TOOLS,
      loading: false,
      error: null,
      fetchTools: mockFetchTools,
      createTool: vi.fn(),
      updateTool: vi.fn(),
      deleteTool: vi.fn(),
      testConnection: vi.fn(),
    });
    useLLMCompareStore.getState().clearAll();
  });

  it('renders page title and three model dropdowns', () => {
    render(<LLMComparePage />);

    expect(screen.getByText('LLM Compare')).toBeInTheDocument();

    const selects = screen.getAllByRole('combobox');
    expect(selects.length).toBe(3);
  });

  it('filters out embedding models from dropdowns', () => {
    render(<LLMComparePage />);

    const selects = screen.getAllByRole('combobox');
    const options = Array.from(selects[0].querySelectorAll('option'));
    const labels = options.map((o) => o.textContent);

    expect(labels).toContain('openai / gpt-4o');
    expect(labels).toContain('anthropic / claude-3-5-sonnet');
    expect(labels).not.toContain('openai / text-embedding-3-small');
  });

  it('renders query input and send button', () => {
    render(<LLMComparePage />);

    expect(
      screen.getByPlaceholderText(/Type your query/),
    ).toBeInTheDocument();
    expect(screen.getByText('Send')).toBeInTheDocument();
  });

  it('send button is disabled when query is empty', () => {
    render(<LLMComparePage />);

    expect(screen.getByText('Send').closest('button')).toBeDisabled();
  });

  it('shows empty state placeholder in each column', () => {
    render(<LLMComparePage />);

    const placeholders = screen.getAllByText('Select a model and send a query');
    expect(placeholders.length).toBe(3);
  });

  it('selecting a model updates the store slot', async () => {
    const user = userEvent.setup();
    render(<LLMComparePage />);

    const selects = screen.getAllByRole('combobox');
    await user.selectOptions(selects[0], 'cfg-1');

    expect(useLLMCompareStore.getState().slots[0].configId).toBe('cfg-1');
  });

  it('calls sendQuery from the store when send is clicked', async () => {
    const user = userEvent.setup();
    const sendQuerySpy = vi.fn();
    useLLMCompareStore.setState({ sendQuery: sendQuerySpy });

    render(<LLMComparePage />);

    const selects = screen.getAllByRole('combobox');
    await user.selectOptions(selects[0], 'cfg-1');

    const textarea = screen.getByPlaceholderText(/Type your query/);
    await user.type(textarea, 'Hello world');
    await user.click(screen.getByText('Send'));

    expect(sendQuerySpy).toHaveBeenCalledWith('Hello world');
  });

  it('shows stop button while streaming', () => {
    useLLMCompareStore.setState({
      slots: [
        { configId: 'cfg-1', messages: [], streaming: true, error: null },
        { configId: '', messages: [], streaming: false, error: null },
        { configId: '', messages: [], streaming: false, error: null },
      ],
    });

    render(<LLMComparePage />);

    expect(screen.getByText('Stop')).toBeInTheDocument();
    expect(screen.queryByText('Send')).not.toBeInTheDocument();
  });

  it('displays error message in slot', () => {
    useLLMCompareStore.setState({
      slots: [
        {
          configId: 'cfg-1',
          messages: [{ role: 'user', content: 'test' }],
          streaming: false,
          error: 'API key invalid',
        },
        { configId: '', messages: [], streaming: false, error: null },
        { configId: '', messages: [], streaming: false, error: null },
      ],
    });

    render(<LLMComparePage />);

    expect(screen.getByText('API key invalid')).toBeInTheDocument();
  });

  it('fetches configs, prompts, and tools on mount', () => {
    render(<LLMComparePage />);
    expect(mockFetchConfigs).toHaveBeenCalled();
    expect(mockFetchPrompts).toHaveBeenCalled();
    expect(mockFetchTools).toHaveBeenCalled();
  });

  // --- Prompt selector ---

  it('shows prompt panel with prompt options when Prompt button is clicked', async () => {
    const user = userEvent.setup();
    render(<LLMComparePage />);

    await user.click(screen.getByText('Prompt'));

    expect(screen.getByText('Prompt Source')).toBeInTheDocument();
    expect(screen.getByText('Custom (type below)')).toBeInTheDocument();
  });

  it('selecting a prompt populates the system prompt textarea', async () => {
    const user = userEvent.setup();
    render(<LLMComparePage />);

    await user.click(screen.getByText('Prompt'));

    const promptSelect = screen.getAllByRole('combobox').find((el) => {
      const options = Array.from(el.querySelectorAll('option'));
      return options.some((o) => o.textContent === 'Customer Support');
    })!;
    expect(promptSelect).toBeDefined();

    await user.selectOptions(promptSelect, 'p-1');

    const textarea = screen.getByPlaceholderText(/System prompt applied/) as HTMLTextAreaElement;
    expect(textarea.value).toContain('Role: Helpful assistant');
    expect(textarea.value).toContain('Task: Answer questions');
  });

  // --- Tool selector ---

  it('shows tool panel with tools when Tools button is clicked', async () => {
    const user = userEvent.setup();
    render(<LLMComparePage />);

    await user.click(screen.getByText('Tools'));

    expect(screen.getByText('Web Search')).toBeInTheDocument();
    expect(screen.getByText('GitHub')).toBeInTheDocument();
  });

  it('clicking a tool toggles it in the store', async () => {
    const user = userEvent.setup();
    render(<LLMComparePage />);

    await user.click(screen.getByText('Tools'));
    await user.click(screen.getByText('Web Search'));

    expect(useLLMCompareStore.getState().toolIds).toContain('tool-1');

    await user.click(screen.getByText('Web Search'));
    expect(useLLMCompareStore.getState().toolIds).not.toContain('tool-1');
  });

  // --- Attachment UI ---

  it('shows paperclip button for file attachment', () => {
    render(<LLMComparePage />);
    expect(screen.getByTitle('Attach files')).toBeInTheDocument();
  });

  it('offers no text files, which the comparison does not read', () => {
    render(<LLMComparePage />);
    const offered = document.querySelector<HTMLInputElement>('input[type=file]')!.accept;
    expect(offered).toContain('application/pdf');
    expect(offered).toContain('application/msword');
    expect(offered).not.toMatch(/text\/|\.(txt|md|csv|html?)\b/);
  });

  it('says which file was not attached and why, and takes the others', async () => {
    vi.mocked(uploadAttachment).mockImplementation(async (file) => {
      if (file.name === 'big.pdf') throw new Error('The file is larger than 50 MB.');
      return { status: 'ok', attachment: { file_url: 'u', file_type: 'pdf', mime_type: 'application/pdf', original_name: file.name } };
    });
    render(<LLMComparePage />);
    const attach = (...names: string[]) => userEvent.upload(
      document.querySelector<HTMLInputElement>('input[type=file]')!, names.map((n) => new File(['x'], n, { type: 'application/pdf' })),
    );
    await attach('big.pdf', 'small.pdf');
    expect(await screen.findByRole('alert')).toHaveTextContent('big.pdf was not attached. The file is larger than 50 MB.');
    expect(await screen.findByText('small.pdf')).toBeInTheDocument();
    await attach('other.pdf');
    expect(await screen.findByText('other.pdf')).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('displays attachment chips when attachments exist', () => {
    useLLMCompareStore.setState({
      attachments: [
        {
          file_url: 'https://example.com/photo.png',
          file_type: 'image',
          mime_type: 'image/png',
          original_name: 'photo.png',
        },
      ],
    });

    render(<LLMComparePage />);
    expect(screen.getByText('photo.png')).toBeInTheDocument();
  });

  // --- Tool call rendering ---

  it('renders tool call blocks in assistant messages', () => {
    useLLMCompareStore.setState({
      slots: [
        {
          configId: 'cfg-1',
          messages: [
            { role: 'user', content: 'Search for cats' },
            {
              role: 'assistant',
              content: 'Let me search.',
              toolCalls: [
                {
                  name: 'web_search',
                  args: { query: 'cats' },
                  result: 'Found 5 results about cats.',
                },
              ],
            },
          ],
          streaming: false,
          error: null,
        },
        { configId: '', messages: [], streaming: false, error: null },
        { configId: '', messages: [], streaming: false, error: null },
      ],
    });

    render(<LLMComparePage />);

    expect(screen.getByText('web_search')).toBeInTheDocument();
    expect(screen.getByText('answered')).toBeInTheDocument();
  });

  it('does not wait for an answer any more after a refusal', () => {
    const slots = useLLMCompareStore.getState().slots;
    const messages = [{ role: 'user' as const, content: 'Hi' }, { role: 'assistant' as const, content: '' }];
    useLLMCompareStore.setState({ slots: [{ configId: 'cfg-1', messages, streaming: false, error: 'No key.' }, slots[1], slots[2]] });
    render(<LLMComparePage />);
    expect(screen.getByRole('alert')).toHaveTextContent('No key.');
    expect(screen.queryByText(/Generating/)).not.toBeInTheDocument();
  });
});
