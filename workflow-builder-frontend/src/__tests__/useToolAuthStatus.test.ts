import { describe, it, expect, vi, beforeEach } from 'vitest';
import { renderHook, waitFor } from '@testing-library/react';
import { useToolAuthStatus } from '../hooks/useToolAuthStatus';
import type { ToolResponse } from '../types/tool';

const mockNangoAuthStatus = vi.fn();

vi.mock('../api/tools', () => ({
  nangoAuthStatus: (...args: unknown[]) => mockNangoAuthStatus(...args),
}));

const makeTool = (overrides: Partial<ToolResponse> = {}): ToolResponse => ({
  id: crypto.randomUUID(),
  name: 'test_tool',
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

describe('useToolAuthStatus', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockNangoAuthStatus.mockResolvedValue([]);
  });

  it('fetches nango auth statuses on mount', async () => {
    mockNangoAuthStatus.mockResolvedValue([
      { source_tool: 'nango_gmail_toolkit', connected: true },
    ]);

    const { result } = renderHook(() => useToolAuthStatus());

    await waitFor(() => {
      expect(mockNangoAuthStatus).toHaveBeenCalledTimes(1);
    });

    const gmailTool = makeTool({
      source_tool: 'nango_gmail_toolkit',
      auth_method: 'none',
    });
    expect(result.current.isToolAuthorized(gmailTool)).toBe(true);
  });

  it('returns authorized for tools with auth_method "none" that are not nango', () => {
    const { result } = renderHook(() => useToolAuthStatus());

    const tool = makeTool({ auth_method: 'none', source_tool: 'some_tool' });
    expect(result.current.isToolAuthorized(tool)).toBe(true);
  });

  it('returns authorized for library tools regardless of api key', () => {
    const { result } = renderHook(() => useToolAuthStatus());

    const tool = makeTool({
      tool_type: 'library',
      has_api_key: false,
      auth_method: 'api_key_query',
    });
    expect(result.current.isToolAuthorized(tool)).toBe(true);
  });

  it('returns authorized for tools with has_api_key true', () => {
    const { result } = renderHook(() => useToolAuthStatus());

    const tool = makeTool({
      has_api_key: true,
      auth_method: 'bearer',
      source_tool: 'tavily_search',
    });
    expect(result.current.isToolAuthorized(tool)).toBe(true);
  });

  it('returns not authorized for tools without api key', () => {
    const { result } = renderHook(() => useToolAuthStatus());

    const tool = makeTool({
      has_api_key: false,
      auth_method: 'bearer',
      source_tool: 'tavily_search',
    });
    expect(result.current.isToolAuthorized(tool)).toBe(false);
  });

  it('returns not authorized for nango tools that are not connected', async () => {
    mockNangoAuthStatus.mockResolvedValue([
      { source_tool: 'nango_gmail_toolkit', connected: false },
    ]);

    const { result } = renderHook(() => useToolAuthStatus());

    await waitFor(() => {
      expect(mockNangoAuthStatus).toHaveBeenCalled();
    });

    const tool = makeTool({ source_tool: 'nango_gmail_toolkit' });
    expect(result.current.isToolAuthorized(tool)).toBe(false);
  });

  it('returns authorized for nango tools that are connected', async () => {
    mockNangoAuthStatus.mockResolvedValue([
      { source_tool: 'nango_gmail_toolkit', connected: true },
    ]);

    const { result } = renderHook(() => useToolAuthStatus());

    await waitFor(() => {
      expect(mockNangoAuthStatus).toHaveBeenCalled();
    });

    const tool = makeTool({ source_tool: 'nango_gmail_toolkit' });
    expect(result.current.isToolAuthorized(tool)).toBe(true);
  });

  it('refreshStatuses re-fetches nango statuses', async () => {
    mockNangoAuthStatus.mockResolvedValue([]);

    const { result } = renderHook(() => useToolAuthStatus());

    await waitFor(() => {
      expect(mockNangoAuthStatus).toHaveBeenCalledTimes(1);
    });

    mockNangoAuthStatus.mockResolvedValue([
      { source_tool: 'nango_gmail_toolkit', connected: true },
    ]);

    result.current.refreshStatuses();

    await waitFor(() => {
      expect(mockNangoAuthStatus).toHaveBeenCalledTimes(2);
    });

    const tool = makeTool({ source_tool: 'nango_gmail_toolkit' });
    expect(result.current.isToolAuthorized(tool)).toBe(true);
  });

  it('handles nangoAuthStatus API failure gracefully', async () => {
    mockNangoAuthStatus.mockRejectedValue(new Error('Network error'));

    const { result } = renderHook(() => useToolAuthStatus());

    await waitFor(() => {
      expect(mockNangoAuthStatus).toHaveBeenCalled();
    });

    const tool = makeTool({ source_tool: 'nango_gmail_toolkit' });
    expect(result.current.isToolAuthorized(tool)).toBe(false);
  });
});
