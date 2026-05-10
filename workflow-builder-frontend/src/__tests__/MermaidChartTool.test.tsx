import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import userEvent from '@testing-library/user-event';
import ToolsPage from '../pages/ToolsPage';
import { useToolStore } from '../stores/toolStore';
import { TOOL_CATEGORIES, ALL_CATEGORIZED_TOOLS } from '../types/tool';
import type { ToolResponse } from '../types/tool';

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
  auth_method: 'bearer',
  ...overrides,
});

describe('Mermaid Chart tool integration', () => {
  it('mermaid_chart_toolkit is in the design category', () => {
    const designCategory = TOOL_CATEGORIES.find((c) => c.key === 'design');
    expect(designCategory).toBeDefined();
    expect(designCategory!.tools).toContain('mermaid_chart_toolkit');
  });

  it('mermaid_chart_toolkit is included in ALL_CATEGORIZED_TOOLS', () => {
    expect(ALL_CATEGORIZED_TOOLS.has('mermaid_chart_toolkit')).toBe(true);
  });
});

describe('Mermaid Chart on ToolsPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    useToolStore.setState({
      tools: [
        makeTool({
          id: 'mc-1',
          name: 'mermaid_chart_toolkit',
          source_tool: 'mermaid_chart_toolkit',
          tool_type: 'mcp',
        }),
      ],
      loading: false,
      error: null,
      fetchTools: vi.fn().mockResolvedValue(undefined),
      createTool: vi.fn(),
      updateTool: vi.fn(),
      deleteTool: vi.fn(),
      testConnection: vi.fn(),
    });
  });

  it('renders Mermaid Chart in the Design section', async () => {
    const user = userEvent.setup();
    render(<MemoryRouter><ToolsPage /></MemoryRouter>);

    expect(screen.getByTestId('section-header-design')).toBeInTheDocument();

    await user.click(screen.getByTestId('section-header-design'));

    expect(screen.getByText('Mermaid Chart')).toBeInTheDocument();
  });

  it('displays the correct display name override', async () => {
    const user = userEvent.setup();
    render(<MemoryRouter><ToolsPage /></MemoryRouter>);

    await user.click(screen.getByTestId('section-header-design'));

    const designTbody = screen.getByTestId('section-header-design').closest('tbody')!;
    expect(designTbody).toHaveTextContent('Mermaid Chart');
  });

  it('shows MCP type badge', async () => {
    const user = userEvent.setup();
    render(<MemoryRouter><ToolsPage /></MemoryRouter>);

    await user.click(screen.getByTestId('section-header-design'));

    const designTbody = screen.getByTestId('section-header-design').closest('tbody')!;
    expect(designTbody).toHaveTextContent('MCP');
  });
});
