import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import SimulatorPage from '../pages/SimulatorPage';
import * as api from '../api/simulator';
import { useSimulatorV2Store } from '../stores/simulatorV2Store';
import { useUIStore } from '../stores/uiStore';
import { asRole } from './asRole';

vi.mock('../api/simulator');
vi.mock('../api/workflows', () => ({ listWorkflows: vi.fn().mockResolvedValue([]) }));
vi.mock('../api/agents', () => ({ listAgents: vi.fn().mockResolvedValue({ agents: [], total: 0 }) }));

const SCENARIO = { input_message: 'Hi', expected_output: 'Hello', tags: [] };
const addToast = vi.fn();

async function run(...events: object[]) {
  vi.mocked(api.startSuiteRun).mockImplementation(async (_id, onEvent) => events.forEach((e) => onEvent(e as never)));
  const user = userEvent.setup();
  render(<SimulatorPage />);
  await user.click(screen.getByRole('button', { name: 'Run' }));
  await user.click(screen.getByRole('button', { name: 'Run Test Suite' }));
  await vi.waitFor(() => expect(addToast).toHaveBeenCalled());
}

beforeEach(() => {
  asRole('Builder');
  vi.clearAllMocks();
  window.HTMLElement.prototype.scrollIntoView = vi.fn();
  vi.mocked(api.listSuites).mockResolvedValue([]);
  vi.mocked(api.listRuns).mockResolvedValue([]);
  useUIStore.setState({ addToast });
  useSimulatorV2Store.setState({
    entityType: 'workflow', entityId: 'w1', running: false, error: null,
    currentSuite: { id: 's', name: 'S', scenarios: [SCENARIO], evaluators: [] } as never,
  });
});

describe('a run of a test suite', () => {
  it('that ended is called complete', async () => {
    await run({ type: 'run_started', total: 1 }, { type: 'done', total: 1, passed: 1 });
    expect(addToast.mock.calls).toEqual([['Run complete', 'success']]);
  });

  it.each([
    ['failed', [{ type: 'error', message: 'No model.' }], 'No model.'],
    ['ended without a last event', [{ type: 'run_started', total: 1 }], expect.stringContaining('The connection ended before')],
  ])('that %s is not', async (_how, events, reason) => {
    await run(...events);
    expect(addToast.mock.calls).toEqual([[reason, 'error']]);
    expect(screen.getByRole('button', { name: 'Run Test Suite' })).toBeEnabled();
  });
});
