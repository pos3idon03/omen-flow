import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import userEvent from '@testing-library/user-event';
import ToolsPage from '../pages/ToolsPage';
import { useToolStore } from '../stores/toolStore';
import type { ToolResponse } from '../types/tool';

vi.mock('../api/tools', () => ({
  nangoAuthStart: vi.fn(),
  nangoSaveConnection: vi.fn(),
  nangoAuthStatus: vi.fn().mockResolvedValue([]),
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
  makeTool({ id: '1', name: 'nango_gmail_toolkit', source_tool: 'nango_gmail_toolkit', tool_type: 'mcp' }),
  makeTool({ id: '2', name: 'nango_google_drive_toolkit', source_tool: 'nango_google_drive_toolkit', tool_type: 'mcp' }),
  makeTool({ id: '3', name: 'nango_outlook_toolkit', source_tool: 'nango_outlook_toolkit', tool_type: 'mcp' }),
  makeTool({ id: '4', name: 'nango_slack_toolkit', source_tool: 'nango_slack_toolkit', tool_type: 'mcp' }),
  makeTool({ id: '5', name: 'tavily_search', source_tool: 'tavily_search', tool_type: 'langchain' }),
  makeTool({ id: '6', name: 'alphavantage', source_tool: 'alphavantage', tool_type: 'mcp' }),
  makeTool({ id: '7', name: 'code_execution', source_tool: 'code_execution', tool_type: 'library' }),
  makeTool({ id: '18', name: 'excel_toolkit', source_tool: 'excel_toolkit', tool_type: 'mcp' }),
  makeTool({ id: '19', name: 'slidespeak_toolkit', source_tool: 'slidespeak_toolkit', tool_type: 'mcp' }),
  makeTool({ id: '20', name: 'alai_toolkit', source_tool: 'alai_toolkit', tool_type: 'mcp' }),
  makeTool({ id: '8', name: 'openweathermap', source_tool: 'openweathermap', tool_type: 'langchain' }),
  makeTool({ id: '9', name: 'my_custom_mcp', source_tool: 'my_custom_mcp', is_builtin: false }),
  makeTool({ id: '11', name: 'nango_salesforce_toolkit', source_tool: 'nango_salesforce_toolkit', tool_type: 'mcp' }),
  makeTool({ id: '12', name: 'nango_zendesk_toolkit', source_tool: 'nango_zendesk_toolkit', tool_type: 'mcp' }),
  makeTool({ id: '13', name: 'nango_confluence_toolkit', source_tool: 'nango_confluence_toolkit', tool_type: 'mcp' }),
  makeTool({ id: '14', name: 'nango_twitter_toolkit', source_tool: 'nango_twitter_toolkit', tool_type: 'mcp' }),
  makeTool({ id: '15', name: 'nango_onedrive_toolkit', source_tool: 'nango_onedrive_toolkit', tool_type: 'mcp' }),
  makeTool({ id: '16', name: 'nango_personio_recruiting_toolkit', source_tool: 'nango_personio_recruiting_toolkit', tool_type: 'mcp' }),
  makeTool({ id: '17', name: 'nango_mailchimp_toolkit', source_tool: 'nango_mailchimp_toolkit', tool_type: 'mcp' }),
  makeTool({ id: '21', name: 'canva_toolkit', source_tool: 'canva_toolkit', tool_type: 'mcp' }),
  makeTool({ id: '22', name: 'powerpoint_toolkit', source_tool: 'powerpoint_toolkit', tool_type: 'mcp' }),
];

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

  it('renders category sidebar items for populated categories', () => {
    render(<MemoryRouter><ToolsPage /></MemoryRouter>);

    expect(screen.getByTestId('category-email')).toBeInTheDocument();
    expect(screen.getByTestId('category-messaging')).toBeInTheDocument();
    expect(screen.getByTestId('category-storage')).toBeInTheDocument();
    expect(screen.getByTestId('category-search')).toBeInTheDocument();
    expect(screen.getByTestId('category-finance')).toBeInTheDocument();
    expect(screen.getByTestId('category-coding')).toBeInTheDocument();
    expect(screen.getByTestId('category-collaboration')).toBeInTheDocument();
    expect(screen.getByTestId('category-customer_support')).toBeInTheDocument();
    expect(screen.getByTestId('category-office')).toBeInTheDocument();
    expect(screen.getByTestId('category-marketing')).toBeInTheDocument();
    expect(screen.getByTestId('category-social')).toBeInTheDocument();
    expect(screen.getByTestId('category-hr')).toBeInTheDocument();
    expect(screen.getByTestId('category-other')).toBeInTheDocument();
    expect(screen.getByTestId('category-custom')).toBeInTheDocument();
  });

  it('defaults to Email category and shows its tools', () => {
    render(<MemoryRouter><ToolsPage /></MemoryRouter>);

    expect(screen.getByText('Gmail')).toBeInTheDocument();
    expect(screen.getByText('Outlook')).toBeInTheDocument();

    expect(screen.queryByText('Slack')).not.toBeInTheDocument();
    expect(screen.queryByText('Google Drive')).not.toBeInTheDocument();
  });

  it('shows correct tool count in the sidebar badges', () => {
    render(<MemoryRouter><ToolsPage /></MemoryRouter>);

    const emailBtn = screen.getByTestId('category-email');
    expect(emailBtn).toHaveTextContent('2');

    const storageBtn = screen.getByTestId('category-storage');
    expect(storageBtn).toHaveTextContent('2');

    const customerSupportBtn = screen.getByTestId('category-customer_support');
    expect(customerSupportBtn).toHaveTextContent('2');
  });

  it('switches to another category when clicked', async () => {
    const user = userEvent.setup();
    render(<MemoryRouter><ToolsPage /></MemoryRouter>);

    expect(screen.getByText('Gmail')).toBeInTheDocument();

    await user.click(screen.getByTestId('category-storage'));

    expect(screen.getByText('Google Drive')).toBeInTheDocument();
    expect(screen.getByText('OneDrive')).toBeInTheDocument();
    expect(screen.queryByText('Gmail')).not.toBeInTheDocument();
  });

  it('places tools into the correct category', async () => {
    const user = userEvent.setup();
    render(<MemoryRouter><ToolsPage /></MemoryRouter>);

    await user.click(screen.getByTestId('category-finance'));
    expect(screen.getByText('Alphavantage')).toBeInTheDocument();

    await user.click(screen.getByTestId('category-office'));
    expect(screen.getByText('Excel')).toBeInTheDocument();
    expect(screen.getByText('PowerPoint')).toBeInTheDocument();
    expect(screen.getByText('SlideSpeak')).toBeInTheDocument();
    expect(screen.getByText('Alai Presentations')).toBeInTheDocument();

    await user.click(screen.getByTestId('category-coding'));
    expect(screen.getByText('Code Execution')).toBeInTheDocument();
  });

  it('places Zendesk into customer_support and Personio into hr', async () => {
    const user = userEvent.setup();
    render(<MemoryRouter><ToolsPage /></MemoryRouter>);

    await user.click(screen.getByTestId('category-customer_support'));
    expect(screen.getByText('Zendesk')).toBeInTheDocument();

    await user.click(screen.getByTestId('category-hr'));
    expect(screen.getByText('Personio Recruiting')).toBeInTheDocument();
  });

  it('places Twitter into social and Mailchimp into marketing', async () => {
    const user = userEvent.setup();
    render(<MemoryRouter><ToolsPage /></MemoryRouter>);

    await user.click(screen.getByTestId('category-social'));
    expect(screen.getByText('Twitter / X')).toBeInTheDocument();

    await user.click(screen.getByTestId('category-marketing'));
    expect(screen.getByText('Mailchimp')).toBeInTheDocument();
  });

  it('places OneDrive into storage section', async () => {
    const user = userEvent.setup();
    render(<MemoryRouter><ToolsPage /></MemoryRouter>);

    await user.click(screen.getByTestId('category-storage'));
    expect(screen.getByText('OneDrive')).toBeInTheDocument();
  });

  it('places Confluence into collaboration section', async () => {
    const user = userEvent.setup();
    render(<MemoryRouter><ToolsPage /></MemoryRouter>);

    await user.click(screen.getByTestId('category-collaboration'));
    expect(screen.getByText('Confluence')).toBeInTheDocument();
  });

  it('places Canva into design section and shows OAuth auth badge', async () => {
    const user = userEvent.setup();
    render(<MemoryRouter><ToolsPage /></MemoryRouter>);

    await user.click(screen.getByTestId('category-design'));
    expect(screen.getByText('Canva')).toBeInTheDocument();
    expect(screen.getByText('OAuth')).toBeInTheDocument();
  });

  it('groups uncategorized tools into the Custom section', async () => {
    const user = userEvent.setup();
    render(<MemoryRouter><ToolsPage /></MemoryRouter>);

    await user.click(screen.getByTestId('category-custom'));
    expect(screen.getByText('My Custom Mcp')).toBeInTheDocument();
  });

  it('selecting one category does not show tools from others', async () => {
    const user = userEvent.setup();
    render(<MemoryRouter><ToolsPage /></MemoryRouter>);

    await user.click(screen.getByTestId('category-messaging'));

    expect(screen.getByText('Slack')).toBeInTheDocument();
    expect(screen.queryByText('Gmail')).not.toBeInTheDocument();
    expect(screen.queryByText('Outlook')).not.toBeInTheDocument();
    expect(screen.queryByText('My Custom Mcp')).not.toBeInTheDocument();
  });

  it('displays section heading with label and tool count', async () => {
    const user = userEvent.setup();
    render(<MemoryRouter><ToolsPage /></MemoryRouter>);

    const heading = screen.getByRole('heading', { level: 2 });
    expect(heading).toHaveTextContent('Email');

    await user.click(screen.getByTestId('category-other'));
    expect(heading).toHaveTextContent('Other');
    expect(screen.getByText('1 tool')).toBeInTheDocument();
  });
});
