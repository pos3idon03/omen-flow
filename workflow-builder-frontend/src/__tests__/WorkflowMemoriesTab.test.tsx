import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

const mockAddToast = vi.fn();

vi.mock('../stores/uiStore', () => ({
  useUIStore: () => mockAddToast,
}));

vi.mock('../api/workflows', () => ({
  listWorkflowMemories: vi.fn(),
  deleteWorkflowMemory: vi.fn(),
  updateWorkflowMemory: vi.fn(),
  createWorkflowMemory: vi.fn(),
}));

import WorkflowMemoriesTab from '../components/observability/WorkflowMemoriesTab';
import * as workflowsApi from '../api/workflows';
import { asRole } from './asRole';
import { askFirst } from '../components/shared/askFirst';

vi.mock('../components/shared/askFirst', () => ({ askFirst: vi.fn() }));

const mockListMemories = workflowsApi.listWorkflowMemories as ReturnType<typeof vi.fn>;
const mockDeleteMemory = workflowsApi.deleteWorkflowMemory as ReturnType<typeof vi.fn>;
const mockUpdateMemory = workflowsApi.updateWorkflowMemory as ReturnType<typeof vi.fn>;
const mockCreateMemory = workflowsApi.createWorkflowMemory as ReturnType<typeof vi.fn>;

const SAMPLE_MEMORIES = [
  {
    id: 'mem-1',
    workflow_id: 'wf-1',
    memory_type: 'lesson' as const,
    scope: 'workflow' as const,
    content: 'Always validate input before calling the API.',
    source_thread_id: 'thread-abc-12345678',
    access_count: 3,
    pinned: false,
    source: 'auto' as const,
    created_at: '2026-04-20T10:00:00Z',
  },
  {
    id: 'mem-2',
    workflow_id: 'wf-1',
    memory_type: 'tool_pattern' as const,
    scope: 'org' as const,
    content: 'Use retry logic for flaky endpoints.',
    source_thread_id: 'thread-def-87654321',
    access_count: 1,
    pinned: true,
    source: 'human' as const,
    created_at: '2026-04-19T08:00:00Z',
  },
];

beforeEach(() => {
  asRole('Builder');
  vi.clearAllMocks();
});

describe('WorkflowMemoriesTab', () => {
  it('renders a table with memory data', async () => {
    mockListMemories.mockResolvedValue(SAMPLE_MEMORIES);

    render(<WorkflowMemoriesTab workflowId="wf-1" />);

    await waitFor(() => {
      expect(screen.getByText('Always validate input before calling the API.')).toBeInTheDocument();
    });
    expect(screen.getByText('Use retry logic for flaky endpoints.')).toBeInTheDocument();
    expect(screen.getAllByText('Lesson').length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText('Tool Pattern').length).toBeGreaterThanOrEqual(1);
  });

  it('shows empty state when no memories exist', async () => {
    mockListMemories.mockResolvedValue([]);

    render(<WorkflowMemoriesTab workflowId="wf-1" />);

    await waitFor(() => {
      expect(
        screen.getByText('No memories yet. This workflow will start learning from its runs.'),
      ).toBeInTheDocument();
    });
  });

  it('filters memories when a pill is clicked', async () => {
    mockListMemories.mockResolvedValueOnce(SAMPLE_MEMORIES);
    mockListMemories.mockResolvedValueOnce([SAMPLE_MEMORIES[1]]);

    const user = userEvent.setup();
    render(<WorkflowMemoriesTab workflowId="wf-1" />);

    await waitFor(() => {
      expect(screen.getByText('Always validate input before calling the API.')).toBeInTheDocument();
    });

    await user.click(screen.getAllByRole('button', { name: 'Tool Pattern' })[0]);

    await waitFor(() => {
      expect(mockListMemories).toHaveBeenLastCalledWith('wf-1', 'tool_pattern');
    });
  });

  it('calls delete API and removes memory from list', async () => {
    mockListMemories.mockResolvedValue([SAMPLE_MEMORIES[0]]);
    mockDeleteMemory.mockResolvedValue(undefined);
    vi.mocked(askFirst).mockReset().mockResolvedValue(true);

    const user = userEvent.setup();
    render(<WorkflowMemoriesTab workflowId="wf-1" />);

    await waitFor(() => {
      expect(screen.getByText('Always validate input before calling the API.')).toBeInTheDocument();
    });

    const deleteBtn = screen.getByTitle('Delete memory');
    await user.click(deleteBtn);

    await waitFor(() => {
      expect(mockDeleteMemory).toHaveBeenCalledWith('wf-1', 'mem-1');
    });

    await waitFor(() => {
      expect(
        screen.queryByText('Always validate input before calling the API.'),
      ).not.toBeInTheDocument();
    });
  });

  it('shows memory count badge', async () => {
    mockListMemories.mockResolvedValue(SAMPLE_MEMORIES);

    render(<WorkflowMemoriesTab workflowId="wf-1" />);

    await waitFor(() => {
      expect(screen.getByText('2')).toBeInTheDocument();
    });
  });

  it('shows scope badges', async () => {
    mockListMemories.mockResolvedValue(SAMPLE_MEMORIES);

    render(<WorkflowMemoriesTab workflowId="wf-1" />);

    await waitFor(() => {
      expect(screen.getByText('workflow')).toBeInTheDocument();
      expect(screen.getByText('org')).toBeInTheDocument();
    });
  });

  it('shows source badges (Auto and Human)', async () => {
    mockListMemories.mockResolvedValue(SAMPLE_MEMORIES);

    render(<WorkflowMemoriesTab workflowId="wf-1" />);

    await waitFor(() => {
      expect(screen.getByText('Auto')).toBeInTheDocument();
      expect(screen.getByText('Human')).toBeInTheDocument();
    });
  });

  it('toggles pin when pin button clicked', async () => {
    mockListMemories.mockResolvedValue([SAMPLE_MEMORIES[0]]);
    mockUpdateMemory.mockResolvedValue({ ...SAMPLE_MEMORIES[0], pinned: true });

    const user = userEvent.setup();
    render(<WorkflowMemoriesTab workflowId="wf-1" />);

    await waitFor(() => {
      expect(screen.getByText('Always validate input before calling the API.')).toBeInTheDocument();
    });

    const pinBtn = screen.getByTitle('Pin memory (always injected)');
    await user.click(pinBtn);

    await waitFor(() => {
      expect(mockUpdateMemory).toHaveBeenCalledWith('wf-1', 'mem-1', { pinned: true });
    });
  });

  it('opens edit modal and saves changes', async () => {
    mockListMemories.mockResolvedValue([SAMPLE_MEMORIES[0]]);
    mockUpdateMemory.mockResolvedValue({
      ...SAMPLE_MEMORIES[0],
      content: 'Corrected content',
      source: 'human',
    });

    const user = userEvent.setup();
    render(<WorkflowMemoriesTab workflowId="wf-1" />);

    await waitFor(() => {
      expect(screen.getByText('Always validate input before calling the API.')).toBeInTheDocument();
    });

    const editBtn = screen.getByTitle('Edit memory');
    await user.click(editBtn);

    await waitFor(() => {
      expect(screen.getByText('Edit Memory')).toBeInTheDocument();
    });

    const textarea = screen.getByRole('textbox');
    await user.clear(textarea);
    await user.type(textarea, 'Corrected content');

    await user.click(screen.getByText('Save'));

    await waitFor(() => {
      expect(mockUpdateMemory).toHaveBeenCalledWith('wf-1', 'mem-1', {
        content: 'Corrected content',
        memory_type: 'lesson',
      });
    });
  });

  it('opens create modal and creates a new memory', async () => {
    mockListMemories.mockResolvedValue([]);
    mockCreateMemory.mockResolvedValue({
      id: 'mem-new',
      workflow_id: 'wf-1',
      memory_type: 'lesson',
      scope: 'workflow',
      content: 'New manual memory',
      source_thread_id: '',
      access_count: 0,
      pinned: true,
      source: 'human',
      created_at: '2026-04-21T12:00:00Z',
    });

    const user = userEvent.setup();
    render(<WorkflowMemoriesTab workflowId="wf-1" />);

    await waitFor(() => {
      expect(screen.getByText('Add Memory')).toBeInTheDocument();
    });

    await user.click(screen.getByText('Add Memory'));

    expect(screen.getByRole('heading', { name: 'Add Memory' })).toBeInTheDocument();

    const textarea = screen.getByPlaceholderText(/Describe the knowledge/);
    await user.type(textarea, 'New manual memory');

    await user.click(screen.getByText('Create'));

    await waitFor(() => {
      expect(mockCreateMemory).toHaveBeenCalledWith('wf-1', {
        content: 'New manual memory',
        memory_type: 'lesson',
        scope: 'workflow',
        pinned: true,
      });
    });
  });

  it('highlights pinned rows', async () => {
    mockListMemories.mockResolvedValue(SAMPLE_MEMORIES);

    render(<WorkflowMemoriesTab workflowId="wf-1" />);

    await waitFor(() => {
      expect(screen.getByText('Use retry logic for flaky endpoints.')).toBeInTheDocument();
    });

    const pinnedRow = screen.getByText('Use retry logic for flaky endpoints.').closest('tr');
    expect(pinnedRow?.className).toContain('bg-accent-soft');

    const unpinnedRow = screen.getByText('Always validate input before calling the API.').closest('tr');
    expect(unpinnedRow?.className).not.toContain('bg-accent-soft');
  });
});
