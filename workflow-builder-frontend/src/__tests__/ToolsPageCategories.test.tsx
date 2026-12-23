import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import userEvent from '@testing-library/user-event';
import ToolsPage from '../pages/ToolsPage';
import { useToolStore } from '../stores/toolStore';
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

// Every tool that the backend seeds.
const BUILTIN = [
  'crawl4ai',
  'searxng_search',
  'searxng_news_search',
  'searxng_academic_search',
  'searxng_image_search',
  'searxng_discussion_search',
  'google_maps_toolkit',
  'sandbox_toolkit',
  'drawio_toolkit',
  'excel_toolkit',
  'word_toolkit',
  'powerpoint_toolkit',
  'pdf_toolkit',
  'markitdown_toolkit',
  'file_download_toolkit',
  'yahoo_finance_toolkit',
];

const SEED_TOOLS: ToolResponse[] = [
  ...BUILTIN.map((source_tool) => makeTool({ id: source_tool, source_tool })),
  makeTool({ id: 'custom', name: 'my_custom_mcp', source_tool: 'my_custom_mcp', is_builtin: false }),
];

const open = () => render(<MemoryRouter><ToolsPage /></MemoryRouter>);

describe('ToolsPage – category sidebar', () => {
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
  });

  it('places every built-in tool in a category and only those', () => {
    open();

    // Each button reads: label, tools ready / all, all. Google Maps has no key yet.
    const shown = within(screen.getByTestId('category-sidebar'))
      .getAllByRole('button')
      .map((el) => el.textContent);
    expect(shown).toEqual(['Search6/77', 'Coding1/11', 'Design1/11', 'Office6/66', 'Finance1/11', 'Custom0/11']);
  });

  it('opens the first category that has tools', () => {
    open();

    expect(screen.getByRole('heading', { level: 2 })).toHaveTextContent('Search');
    expect(screen.getByText('Searxng News Search')).toBeInTheDocument();
    expect(screen.queryByText('Excel')).not.toBeInTheDocument();
  });

  it('opens the custom category when there is nothing else', () => {
    useToolStore.setState({ tools: SEED_TOOLS.filter((t) => !t.is_builtin) });
    open();

    expect(screen.getByText('My Custom Mcp')).toBeInTheDocument();
  });

  it('switches to another category when clicked', async () => {
    const user = userEvent.setup();
    open();

    await user.click(screen.getByTestId('category-office'));

    expect(screen.getByRole('heading', { level: 2 })).toHaveTextContent('Office');
    expect(screen.getByText('6 tools')).toBeInTheDocument();
    expect(screen.getByText('Excel')).toBeInTheDocument();
    expect(screen.getByText('PowerPoint')).toBeInTheDocument();
    expect(screen.queryByText('Searxng News Search')).not.toBeInTheDocument();
    expect(screen.queryByText('My Custom Mcp')).not.toBeInTheDocument();
  });

  it('shows Yahoo Finance by its name, with an icon, under Finance', async () => {
    const user = userEvent.setup();
    open();

    await user.click(screen.getByTestId('category-finance'));

    expect(screen.getByRole('heading', { level: 2 })).toHaveTextContent('Finance');
    expect(screen.getByText('Yahoo Finance').querySelector('svg')).toBeInTheDocument();
  });

  it('groups uncategorized tools into the Custom section', async () => {
    const user = userEvent.setup();
    open();

    await user.click(screen.getByTestId('category-custom'));
    expect(screen.getByText('My Custom Mcp')).toBeInTheDocument();
    expect(screen.getByText('1 tool')).toBeInTheDocument();
  });

  it('asks for no key on a built-in tool', async () => {
    const user = userEvent.setup();
    open();

    await user.click(screen.getByTestId('category-design'));
    expect(screen.getByText('No Auth')).toBeInTheDocument();
    expect(screen.queryByText('Not Authorized')).not.toBeInTheDocument();
  });
});
