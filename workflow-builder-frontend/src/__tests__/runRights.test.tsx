import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import DashboardPage from '../pages/DashboardPage';
import ObservabilityPage from '../pages/ObservabilityPage';
import SimulatorPage from '../pages/SimulatorPage';
import apiClient from '../api/client';
import { useAgentStore } from '../stores/agentStore';
import { useObservabilityStore } from '../stores/observabilityStore';
import { useSimulatorV2Store } from '../stores/simulatorV2Store';
import { useWorkflowStore } from '../stores/workflowStore';
import { asRole } from './asRole';

const nothing = () => Promise.resolve();
const SUITE = {
  id: 's', name: 'Smoke', entity_type: 'workflow', entity_id: 'w',
  scenarios: [{ input_message: 'Say hi', expected_output: 'hi', tags: [] }], evaluators: [{ type: 'format', pattern: 'x' }],
};
const RUN = { id: 'r', run_label: 'Friday', status: 'completed', is_baseline: false, overall_score: 80, passed: 1, total_scenarios: 1, results: [], summary: {} };
let asked: string[];

beforeEach(() => {
  asked = [];
  Element.prototype.scrollIntoView = vi.fn();
  vi.spyOn(apiClient, 'get').mockImplementation((url) => {
    asked.push(url);
    return Promise.reject(new Error('offline'));
  });
  useWorkflowStore.setState({ workflows: [], loading: false, error: null, fetchWorkflows: nothing });
  useAgentStore.setState({ agents: [], fetchAgents: nothing });
  useSimulatorV2Store.setState({
    entityType: 'workflow', entityId: 'w', suites: [SUITE], currentSuite: SUITE, currentRun: null, runs: [RUN], error: null,
    fetchSuites: nothing, fetchHealthScore: nothing, fetchRuns: nothing,
  } as never);
  useObservabilityStore.setState({
    liveRuns: [{ workflow_id: 'w', workflow_name: 'Pay', thread_id: 't', started_at: null, current_step: '', status: 'running', reason: '' }] as never,
    fetchLiveRuns: nothing, fetchAll: nothing as never,
  });
});

const show = (page: JSX.Element) => render(<MemoryRouter>{page}</MemoryRouter>);
const open = (name: string) => userEvent.click(screen.getByRole('button', { name }));

describe.each([['Builder', true], ['Viewer', false], [null, false]])('the role %s (may change: %s)', (role, can) => {
  beforeEach(() => asRole(role));

  it('sees the messages of bots on the dashboard, or nobody asks for them', async () => {
    show(<DashboardPage />);
    await new Promise((r) => setTimeout(r, 0));
    expect(!!screen.queryByText(/routing logs/i)).toBe(can);
    expect(asked.includes('/channels/logs/recent')).toBe(can);
  });

  it('stops live runs, or only sees them', async () => {
    show(<ObservabilityPage />);
    await open('Live View');
    expect(screen.getByText('Pay')).toBeInTheDocument();
    expect(!!screen.queryByRole('button', { name: 'Stop Pay' })).toBe(can);
    expect(!!screen.queryByRole('columnheader', { name: 'Actions' })).toBe(can);
  });

  it('changes suites in the simulator, or only reads them', () => {
    show(<SimulatorPage />);
    expect(screen.getByText('Say hi')).toBeInTheDocument();
    expect(screen.getByText(/Tools are always replaced by mocks/)).toBeInTheDocument();
    for (const name of ['Create', 'Remove scenario 1', 'Remove rule 1', 'Add scenario', 'Add', 'Run']) {
      expect(!!screen.queryByRole('button', { name }), name).toBe(can);
    }
    expect(!!screen.queryByPlaceholderText('Input message')).toBe(can);
  });

  it('exports runs in the simulator, or only reads them', async () => {
    show(<SimulatorPage />);
    await open('History');
    expect(screen.getByText('Friday')).toBeInTheDocument();
    for (const name of ['Baseline', 'Phoenix']) expect(!!screen.queryByRole('button', { name }), name).toBe(can);
    await open('Scorecard');
    expect(screen.getByText(can ? /Run a test suite/ : /Choose a run in the history/)).toBeInTheDocument();
    await open('Analysis');
    expect(screen.getByRole('button', { name: 'Run Static Analysis' })).toBeEnabled();
  });
});
