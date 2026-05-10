import { describe, it, expect, beforeEach, vi } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import SimulatorPage from '../pages/SimulatorPage';
import { useWorkflowStore } from '../stores/workflowStore';
import { useSimulatorStore } from '../stores/simulatorStore';
import { useUIStore } from '../stores/uiStore';

vi.mock('../components/layout/TopBar', () => ({
  default: ({ title, subtitle }: { title: string; subtitle?: string }) => (
    <div data-testid="top-bar">
      <span>{title}</span>
      {subtitle && <span>{subtitle}</span>}
    </div>
  ),
}));

vi.mock('../api/workflowAccuracy', () => ({
  listScenarios: vi.fn().mockResolvedValue([]),
  addScenario: vi.fn().mockResolvedValue({
    id: 'new-s', workflow_id: 'w1', input_message: 'q', expected_output: 'a',
    tags: [], status: 'approved', created_at: null,
  }),
  deleteScenario: vi.fn().mockResolvedValue(undefined),
  listAccuracyRuns: vi.fn().mockResolvedValue([]),
  getAccuracyRun: vi.fn().mockResolvedValue(null),
  setBaseline: vi.fn().mockResolvedValue(undefined),
  startAccuracyRun: vi.fn().mockResolvedValue(undefined),
}));

const MOCK_WORKFLOWS = [
  { id: 'w1', name: 'Test Workflow', description: 'desc', node_count: 3, edge_count: 2, created_at: '2025-01-01' },
  { id: 'w2', name: 'Other Workflow', description: '', node_count: 1, edge_count: 0, created_at: '2025-01-02' },
];

const MOCK_SCENARIOS = [
  {
    id: 's1', workflow_id: 'w1', input_message: 'What is AI?',
    expected_output: 'Artificial intelligence.', tags: [], status: 'approved',
    input_attachments: [], expected_output_attachments: [], created_at: null,
  },
];

const MOCK_SCENARIOS_WITH_ATTACHMENTS = [
  {
    id: 's2', workflow_id: 'w1', input_message: 'Summarize this document',
    expected_output: 'Summary.', tags: [], status: 'approved',
    input_attachments: [
      { file_url: 'https://example.com/doc.pdf', file_type: 'pdf', mime_type: 'application/pdf', original_name: 'doc.pdf' },
      { file_url: 'https://example.com/img.png', file_type: 'image', mime_type: 'image/png', original_name: 'screenshot.png' },
    ],
    expected_output_attachments: [
      { file_url: 'https://example.com/ref.pdf', file_type: 'pdf', mime_type: 'application/pdf', original_name: 'reference.pdf' },
    ],
    created_at: null,
  },
];

const MOCK_RUN = {
  id: 'r1', workflow_id: 'w1', status: 'completed',
  total_scenarios: 1, passed: 1, failed: 0, overall_score: 90.0,
  results: [{
    scenario_id: 's1', input_message: 'What is AI?',
    expected_output: 'Artificial intelligence.', actual_output: 'AI is artificial intelligence.',
    passed: true, score: 0.9, dimensions: [
      { name: 'Correctness', score: 0.95, explanation: 'Good' },
      { name: 'Completeness', score: 0.90, explanation: 'Complete' },
      { name: 'Quality', score: 0.85, explanation: 'Nice' },
    ],
    explanation: 'Output matches.', latency_s: 1.2,
  }],
  summary: { avg_correctness: 0.95, avg_completeness: 0.90, avg_quality: 0.85, avg_latency_s: 1.2 },
  run_label: null, is_baseline: false, started_at: null, completed_at: null, created_at: '2025-01-01',
};

function renderPage() {
  return render(
    <MemoryRouter>
      <SimulatorPage />
    </MemoryRouter>,
  );
}

describe('SimulatorPage', () => {
  beforeEach(() => {
    useUIStore.setState({ sidebarOpen: true, toasts: [] });
    useWorkflowStore.setState({ workflows: MOCK_WORKFLOWS, loading: false, error: null });
    useSimulatorStore.setState({
      selectedWorkflowId: null,
      scenarios: [],
      runs: [],
      currentRun: null,
      loading: false,
      running: false,
      runProgress: null,
      error: null,
    });
  });

  it('renders page title', () => {
    renderPage();
    expect(screen.getByText('Simulator')).toBeInTheDocument();
  });

  it('renders workflow selector with options', () => {
    renderPage();
    expect(screen.getByText('-- Choose a workflow --')).toBeInTheDocument();
    expect(screen.getByText('Test Workflow')).toBeInTheDocument();
    expect(screen.getByText('Other Workflow')).toBeInTheDocument();
  });

  it('shows Test and History tabs after selecting a workflow', () => {
    useSimulatorStore.setState({ selectedWorkflowId: 'w1' });
    renderPage();
    expect(screen.getByText('Test')).toBeInTheDocument();
    expect(screen.getByText('History')).toBeInTheDocument();
  });

  it('shows golden scenarios section when workflow selected', () => {
    useSimulatorStore.setState({ selectedWorkflowId: 'w1', scenarios: MOCK_SCENARIOS });
    renderPage();
    expect(screen.getByText('Golden Scenarios')).toBeInTheDocument();
    expect(screen.getByDisplayValue('What is AI?')).toBeInTheDocument();
  });

  it('shows Test Accuracy button disabled when no scenarios', () => {
    useSimulatorStore.setState({ selectedWorkflowId: 'w1', scenarios: [] });
    renderPage();
    const btn = screen.getByText('Test Accuracy');
    expect(btn.closest('button')).toBeDisabled();
  });

  it('shows Test Accuracy button enabled when scenarios exist', () => {
    useSimulatorStore.setState({ selectedWorkflowId: 'w1', scenarios: MOCK_SCENARIOS });
    renderPage();
    const btn = screen.getByText('Test Accuracy');
    expect(btn.closest('button')).not.toBeDisabled();
  });

  it('renders progress bar during run', () => {
    useSimulatorStore.setState({
      selectedWorkflowId: 'w1',
      scenarios: MOCK_SCENARIOS,
      running: true,
      runProgress: { completed: 3, total: 10, currentScenario: 'testing...' },
    });
    renderPage();
    expect(screen.getByText('3/10 scenarios')).toBeInTheDocument();
    expect(screen.getByText('30%')).toBeInTheDocument();
  });

  it('renders green score badge for passing run', () => {
    useSimulatorStore.setState({
      selectedWorkflowId: 'w1',
      scenarios: MOCK_SCENARIOS,
      currentRun: MOCK_RUN,
    });
    renderPage();
    expect(screen.getByText('90%')).toBeInTheDocument();
    expect(screen.getByText('Passed')).toBeInTheDocument();
  });

  it('renders red score badge for failing run', () => {
    const failedRun = { ...MOCK_RUN, overall_score: 40.0, passed: 0, failed: 1 };
    useSimulatorStore.setState({
      selectedWorkflowId: 'w1',
      scenarios: MOCK_SCENARIOS,
      currentRun: failedRun,
    });
    renderPage();
    expect(screen.getByText('40%')).toBeInTheDocument();
    expect(screen.getByText('Failed')).toBeInTheDocument();
  });

  it('renders history tab with runs', () => {
    useSimulatorStore.setState({
      selectedWorkflowId: 'w1',
      scenarios: MOCK_SCENARIOS,
      runs: [
        {
          id: 'r1', workflow_id: 'w1', status: 'completed',
          total_scenarios: 2, passed: 2, failed: 0, overall_score: 95.0,
          summary: {}, run_label: 'v1.0', is_baseline: false, created_at: '2025-01-01',
        },
      ],
    });
    renderPage();

    fireEvent.click(screen.getByText('History'));
    expect(screen.getByText('Run History')).toBeInTheDocument();
    expect(screen.getByText('v1.0')).toBeInTheDocument();
  });

  it('renders scenario count label', () => {
    useSimulatorStore.setState({
      selectedWorkflowId: 'w1',
      scenarios: MOCK_SCENARIOS,
    });
    renderPage();
    expect(screen.getByText('(1/50)')).toBeInTheDocument();
  });

  it('shows attachment indicators when scenario has attachments', () => {
    useSimulatorStore.setState({
      selectedWorkflowId: 'w1',
      scenarios: MOCK_SCENARIOS_WITH_ATTACHMENTS,
    });
    renderPage();
    expect(screen.getByTitle('2 input file(s)')).toBeInTheDocument();
    expect(screen.getByTitle('1 expected file(s)')).toBeInTheDocument();
  });

  it('renders file upload buttons in scenario creation form', () => {
    useSimulatorStore.setState({ selectedWorkflowId: 'w1', scenarios: [] });
    renderPage();
    expect(screen.getByText('Attach input files')).toBeInTheDocument();
    expect(screen.getByText('Attach expected files')).toBeInTheDocument();
  });

  it('does not show attachment indicators when scenario has no attachments', () => {
    useSimulatorStore.setState({
      selectedWorkflowId: 'w1',
      scenarios: MOCK_SCENARIOS,
    });
    renderPage();
    expect(screen.queryByTitle('0 input file(s)')).not.toBeInTheDocument();
  });
});
