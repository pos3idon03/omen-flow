import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import userEvent from '@testing-library/user-event';
import JobPositionEditorPage from '../pages/JobPositionEditorPage';
import * as jobPositionApi from '../api/jobPositions';
import { useDepartmentStore } from '../stores/departmentStore';
import { useWorkflowStore } from '../stores/workflowStore';
import { useAgentStore } from '../stores/agentStore';
import { useUIStore } from '../stores/uiStore';
import { asRole } from './asRole';

vi.mock('../api/jobPositions', () => ({
  getJobPosition: vi.fn(),
  updateJobPosition: vi.fn(),
  setPositionWorkflows: vi.fn(),
  setPositionAgents: vi.fn(),
}));

const MOCK_POSITION = {
  id: 'jp-1',
  name: 'Senior Developer',
  description: 'Leads development',
  icon: 'Code',
  icon_color: 'bg-blue-500',
  department_id: 'dept-1',
  department_name: 'Engineering',
  workflows: [{ id: 'wf-1', name: 'Deploy Pipeline', description: '' }],
  agents: [],
  created_at: '2024-01-01T00:00:00Z',
};

beforeEach(() => asRole('Builder'));

describe('JobPositionEditorPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    (jobPositionApi.getJobPosition as ReturnType<typeof vi.fn>).mockResolvedValue(MOCK_POSITION);
    (jobPositionApi.updateJobPosition as ReturnType<typeof vi.fn>).mockResolvedValue(MOCK_POSITION);
    (jobPositionApi.setPositionWorkflows as ReturnType<typeof vi.fn>).mockResolvedValue(undefined);
    (jobPositionApi.setPositionAgents as ReturnType<typeof vi.fn>).mockResolvedValue(undefined);

    useDepartmentStore.setState({
      departments: [
        { id: 'dept-1', name: 'Engineering', description: '', color: '#4A90D9', icon: '' },
      ],
      fetchDepartments: vi.fn().mockResolvedValue(undefined),
    });
    useWorkflowStore.setState({
      workflows: [
        { id: 'wf-1', name: 'Deploy Pipeline', description: '', node_count: 2, edge_count: 1, created_at: '' },
        { id: 'wf-2', name: 'Review Workflow', description: '', node_count: 3, edge_count: 2, created_at: '' },
      ],
      fetchWorkflows: vi.fn().mockResolvedValue(undefined),
    });
    useAgentStore.setState({
      agents: [
        { id: 'ag-1', name: 'Code Reviewer', description: '', config: {}, created_at: '' },
      ],
      fetchAgents: vi.fn().mockResolvedValue(undefined),
    });
    useUIStore.setState({
      addToast: vi.fn(),
    });
  });

  const renderEditor = () =>
    render(
      <MemoryRouter initialEntries={['/job-positions/jp-1']}>
        <Routes>
          <Route path="/job-positions/:id" element={<JobPositionEditorPage />} />
        </Routes>
      </MemoryRouter>,
    );

  it('loads and displays position name', async () => {
    renderEditor();
    await waitFor(() => {
      expect(screen.getByDisplayValue('Senior Developer')).toBeInTheDocument();
    });
  });

  it('shows three tabs: General, Workflows, Agents', async () => {
    renderEditor();
    await waitFor(() => {
      expect(screen.getByText('General')).toBeInTheDocument();
      expect(screen.getByText('Workflows')).toBeInTheDocument();
      expect(screen.getByText('Agents')).toBeInTheDocument();
    });
  });

  it('shows allocated workflow on the Workflows tab', async () => {
    const user = userEvent.setup();
    renderEditor();
    await waitFor(() => screen.getByText('Workflows'));
    await user.click(screen.getByText('Workflows'));
    expect(screen.getByText('Deploy Pipeline')).toBeInTheDocument();
  });

  it('saves general info when Save is clicked', async () => {
    const user = userEvent.setup();
    renderEditor();
    await waitFor(() => screen.getByDisplayValue('Senior Developer'));

    const saveBtn = screen.getByRole('button', { name: /Save/i });
    await user.click(saveBtn);

    await waitFor(() => {
      expect(jobPositionApi.updateJobPosition).toHaveBeenCalledWith('jp-1', {
        name: 'Senior Developer',
        description: 'Leads development',
        department_id: 'dept-1',
        icon: 'Code',
        icon_color: 'bg-blue-500',
      });
    });
  });
});
