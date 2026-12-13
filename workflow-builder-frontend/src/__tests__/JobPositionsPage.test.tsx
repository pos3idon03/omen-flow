import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import userEvent from '@testing-library/user-event';
import JobPositionsPage from '../pages/JobPositionsPage';
import { useJobPositionStore } from '../stores/jobPositionStore';
import { useDepartmentStore } from '../stores/departmentStore';
import { useUIStore } from '../stores/uiStore';
import type { JobPosition } from '../types/jobPosition';
import { asRole } from './asRole';

const SEED_POSITIONS: JobPosition[] = [
  {
    id: 'jp-1',
    name: 'Senior Developer',
    description: 'Leads development efforts',
    icon: 'Code',
    icon_color: 'bg-blue-500',
    department_id: 'dept-1',
    department_name: 'Engineering',
    workflows: [{ id: 'wf-1', name: 'Deploy Pipeline', description: '' }],
    agents: [{ id: 'ag-1', name: 'Code Reviewer', description: '' }],
    created_at: '2024-01-01T00:00:00Z',
  },
  {
    id: 'jp-2',
    name: 'Product Manager',
    description: 'Manages product roadmap',
    icon: 'Target',
    icon_color: 'bg-indigo-500',
    department_id: 'dept-2',
    department_name: 'Product',
    workflows: [],
    agents: [],
    created_at: '2024-01-02T00:00:00Z',
  },
];

beforeEach(() => asRole('Builder'));

describe('JobPositionsPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    useJobPositionStore.setState({
      jobPositions: SEED_POSITIONS,
      loading: false,
      error: null,
      fetchJobPositions: vi.fn().mockResolvedValue(undefined),
      createJobPosition: vi.fn().mockResolvedValue(SEED_POSITIONS[0]),
      updateJobPosition: vi.fn(),
      deleteJobPosition: vi.fn().mockResolvedValue(undefined),
      setWorkflows: vi.fn(),
      setAgents: vi.fn(),
    });
    useDepartmentStore.setState({
      departments: [
        { id: 'dept-1', name: 'Engineering', description: '', color: '#4A90D9', icon: '' },
        { id: 'dept-2', name: 'Product', description: '', color: '#E74C3C', icon: '' },
      ],
      loading: false,
      error: null,
      fetchDepartments: vi.fn().mockResolvedValue(undefined),
      createDepartment: vi.fn(),
      updateDepartment: vi.fn(),
      deleteDepartment: vi.fn(),
    });
    useUIStore.setState({
      addToast: vi.fn(),
    });
  });

  it('renders the job positions table with position names', () => {
    render(
      <MemoryRouter>
        <JobPositionsPage />
      </MemoryRouter>,
    );
    expect(screen.getByText('Senior Developer')).toBeInTheDocument();
    expect(screen.getByText('Product Manager')).toBeInTheDocument();
  });

  it('shows department names for each position', () => {
    render(
      <MemoryRouter>
        <JobPositionsPage />
      </MemoryRouter>,
    );
    expect(screen.getByText('Engineering')).toBeInTheDocument();
    expect(screen.getByText('Product')).toBeInTheDocument();
  });

  it('filters positions by search', async () => {
    const user = userEvent.setup();
    render(
      <MemoryRouter>
        <JobPositionsPage />
      </MemoryRouter>,
    );

    const searchInput = screen.getByPlaceholderText('Search job positions...');
    await user.type(searchInput, 'Senior');

    expect(screen.getByText('Senior Developer')).toBeInTheDocument();
    expect(screen.queryByText('Product Manager')).not.toBeInTheDocument();
  });

  it('opens create modal when clicking Create Job Position', async () => {
    const user = userEvent.setup();
    render(
      <MemoryRouter>
        <JobPositionsPage />
      </MemoryRouter>,
    );

    const createBtn = screen.getByRole('button', { name: /Create Job Position/i });
    await user.click(createBtn);

    expect(screen.getByPlaceholderText('e.g. Senior Developer')).toBeInTheDocument();
  });

  it('shows empty state when no positions exist', () => {
    useJobPositionStore.setState({ jobPositions: [] });
    render(
      <MemoryRouter>
        <JobPositionsPage />
      </MemoryRouter>,
    );
    expect(screen.getByText(/No job positions yet/)).toBeInTheDocument();
  });
});
