import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

const mockAddToast = vi.fn();

vi.mock('../stores/uiStore', () => ({
  useUIStore: () => mockAddToast,
}));

vi.mock('../api/tools', () => ({
  listToolMemories: vi.fn(),
  deleteToolMemory: vi.fn(),
  updateToolMemory: vi.fn(),
  createToolMemory: vi.fn(),
}));

import ToolMemoriesModal from '../components/tools/ToolMemoriesModal';
import * as toolsApi from '../api/tools';
import { asRole } from './asRole';
import { askFirst } from '../components/shared/askFirst';

vi.mock('../components/shared/askFirst', () => ({ askFirst: vi.fn() }));

const mockListMemories = toolsApi.listToolMemories as ReturnType<typeof vi.fn>;
const mockDeleteMemory = toolsApi.deleteToolMemory as ReturnType<typeof vi.fn>;
const mockUpdateMemory = toolsApi.updateToolMemory as ReturnType<typeof vi.fn>;
const mockCreateMemory = toolsApi.createToolMemory as ReturnType<typeof vi.fn>;

const SAMPLE_MEMORIES = [
  {
    id: 'mem-1',
    workflow_id: null,
    tool_id: 'tool-1',
    memory_type: 'lesson' as const,
    scope: 'tool' as const,
    content: 'Always pass the API key as a header.',
    source_thread_id: 'thread-abc-12345678',
    access_count: 5,
    pinned: false,
    source: 'auto' as const,
    created_at: '2026-04-20T10:00:00Z',
  },
  {
    id: 'mem-2',
    workflow_id: null,
    tool_id: 'tool-1',
    memory_type: 'tool_pattern' as const,
    scope: 'tool' as const,
    content: 'Retry failed requests with exponential backoff.',
    source_thread_id: 'thread-def-87654321',
    access_count: 2,
    pinned: true,
    source: 'human' as const,
    created_at: '2026-04-19T08:00:00Z',
  },
];

beforeEach(() => {
  asRole('Builder');
  vi.clearAllMocks();
});

describe('ToolMemoriesModal', () => {
  it('renders a table with memory data when open', async () => {
    mockListMemories.mockResolvedValue(SAMPLE_MEMORIES);

    render(
      <ToolMemoriesModal open={true} onClose={vi.fn()} toolId="tool-1" toolName="Web Search" />,
    );

    await waitFor(() => {
      expect(screen.getByText('Always pass the API key as a header.')).toBeInTheDocument();
    });
    expect(screen.getByText('Retry failed requests with exponential backoff.')).toBeInTheDocument();
    expect(screen.getByText(/Web Search/)).toBeInTheDocument();
  });

  it('shows empty state when no memories exist', async () => {
    mockListMemories.mockResolvedValue([]);

    render(
      <ToolMemoriesModal open={true} onClose={vi.fn()} toolId="tool-1" toolName="Web Search" />,
    );

    await waitFor(() => {
      expect(
        screen.getByText('No memories yet. This tool will start learning from workflow runs.'),
      ).toBeInTheDocument();
    });
  });

  it('does not render content when closed', () => {
    render(
      <ToolMemoriesModal open={false} onClose={vi.fn()} toolId="tool-1" toolName="Web Search" />,
    );

    expect(screen.queryByText('Memories')).not.toBeInTheDocument();
  });

  it('calls delete API and removes memory from list', async () => {
    mockListMemories.mockResolvedValue([SAMPLE_MEMORIES[0]]);
    mockDeleteMemory.mockResolvedValue(undefined);
    vi.mocked(askFirst).mockReset().mockResolvedValue(true);

    const user = userEvent.setup();
    render(
      <ToolMemoriesModal open={true} onClose={vi.fn()} toolId="tool-1" toolName="Web Search" />,
    );

    await waitFor(() => {
      expect(screen.getByText('Always pass the API key as a header.')).toBeInTheDocument();
    });

    await user.click(screen.getByTitle('Delete memory'));

    await waitFor(() => {
      expect(mockDeleteMemory).toHaveBeenCalledWith('tool-1', 'mem-1');
    });

    await waitFor(() => {
      expect(
        screen.queryByText('Always pass the API key as a header.'),
      ).not.toBeInTheDocument();
    });
  });

  it('shows memory count badge', async () => {
    mockListMemories.mockResolvedValue(SAMPLE_MEMORIES);

    render(
      <ToolMemoriesModal open={true} onClose={vi.fn()} toolId="tool-1" toolName="Web Search" />,
    );

    await waitFor(() => {
      expect(screen.getByText('Always pass the API key as a header.')).toBeInTheDocument();
    });

    const badge = screen.getAllByText('2').find(
      (el) => el.classList.contains('rounded-full'),
    );
    expect(badge).toBeTruthy();
  });

  it('toggles pin when pin button clicked', async () => {
    mockListMemories.mockResolvedValue([SAMPLE_MEMORIES[0]]);
    mockUpdateMemory.mockResolvedValue({ ...SAMPLE_MEMORIES[0], pinned: true });

    const user = userEvent.setup();
    render(
      <ToolMemoriesModal open={true} onClose={vi.fn()} toolId="tool-1" toolName="Web Search" />,
    );

    await waitFor(() => {
      expect(screen.getByText('Always pass the API key as a header.')).toBeInTheDocument();
    });

    await user.click(screen.getByTitle('Pin memory (always injected)'));

    await waitFor(() => {
      expect(mockUpdateMemory).toHaveBeenCalledWith('tool-1', 'mem-1', { pinned: true });
    });
  });

  it('opens edit modal and saves changes', async () => {
    mockListMemories.mockResolvedValue([SAMPLE_MEMORIES[0]]);
    mockUpdateMemory.mockResolvedValue({
      ...SAMPLE_MEMORIES[0],
      content: 'Updated content',
      source: 'human',
    });

    const user = userEvent.setup();
    render(
      <ToolMemoriesModal open={true} onClose={vi.fn()} toolId="tool-1" toolName="Web Search" />,
    );

    await waitFor(() => {
      expect(screen.getByText('Always pass the API key as a header.')).toBeInTheDocument();
    });

    await user.click(screen.getByTitle('Edit memory'));

    await waitFor(() => {
      expect(screen.getByText('Edit Memory')).toBeInTheDocument();
    });

    const textarea = screen.getByRole('textbox');
    await user.clear(textarea);
    await user.type(textarea, 'Updated content');

    await user.click(screen.getByText('Save'));

    await waitFor(() => {
      expect(mockUpdateMemory).toHaveBeenCalledWith('tool-1', 'mem-1', {
        content: 'Updated content',
        memory_type: 'lesson',
      });
    });
  });

  it('opens create modal and creates a new memory', async () => {
    mockListMemories.mockResolvedValue([]);
    mockCreateMemory.mockResolvedValue({
      id: 'mem-new',
      workflow_id: null,
      tool_id: 'tool-1',
      memory_type: 'lesson',
      scope: 'tool',
      content: 'New tool memory',
      source_thread_id: '',
      access_count: 0,
      pinned: true,
      source: 'human',
      created_at: '2026-04-21T12:00:00Z',
    });

    const user = userEvent.setup();
    render(
      <ToolMemoriesModal open={true} onClose={vi.fn()} toolId="tool-1" toolName="Web Search" />,
    );

    await waitFor(() => {
      expect(screen.getByText('Add Memory')).toBeInTheDocument();
    });

    await user.click(screen.getByText('Add Memory'));

    const textarea = screen.getByPlaceholderText(/Describe the knowledge/);
    await user.type(textarea, 'New tool memory');

    await user.click(screen.getByText('Create'));

    await waitFor(() => {
      expect(mockCreateMemory).toHaveBeenCalledWith('tool-1', {
        content: 'New tool memory',
        memory_type: 'lesson',
        scope: 'tool',
        pinned: true,
        tool_id: 'tool-1',
      });
    });
  });

  it('highlights pinned rows', async () => {
    mockListMemories.mockResolvedValue(SAMPLE_MEMORIES);

    render(
      <ToolMemoriesModal open={true} onClose={vi.fn()} toolId="tool-1" toolName="Web Search" />,
    );

    await waitFor(() => {
      expect(screen.getByText('Retry failed requests with exponential backoff.')).toBeInTheDocument();
    });

    const pinnedRow = screen.getByText('Retry failed requests with exponential backoff.').closest('tr');
    expect(pinnedRow?.className).toContain('bg-accent-soft');

    const unpinnedRow = screen.getByText('Always pass the API key as a header.').closest('tr');
    expect(unpinnedRow?.className).not.toContain('bg-accent-soft');
  });

  it('filters memories when a pill is clicked', async () => {
    mockListMemories.mockResolvedValueOnce(SAMPLE_MEMORIES);
    mockListMemories.mockResolvedValueOnce([SAMPLE_MEMORIES[1]]);

    const user = userEvent.setup();
    render(
      <ToolMemoriesModal open={true} onClose={vi.fn()} toolId="tool-1" toolName="Web Search" />,
    );

    await waitFor(() => {
      expect(screen.getByText('Always pass the API key as a header.')).toBeInTheDocument();
    });

    await user.click(screen.getAllByRole('button', { name: 'Tool Pattern' })[0]);

    await waitFor(() => {
      expect(mockListMemories).toHaveBeenLastCalledWith('tool-1', 'tool_pattern');
    });
  });

  it('shows source badges (Auto and Human)', async () => {
    mockListMemories.mockResolvedValue(SAMPLE_MEMORIES);

    render(
      <ToolMemoriesModal open={true} onClose={vi.fn()} toolId="tool-1" toolName="Web Search" />,
    );

    await waitFor(() => {
      expect(screen.getByText('Auto')).toBeInTheDocument();
      expect(screen.getByText('Human')).toBeInTheDocument();
    });
  });
});
