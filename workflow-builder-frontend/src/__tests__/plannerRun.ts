import { vi } from 'vitest';
import { startAgentPlanner } from '../api/agents';
import type { AgentPlannerStreamEvent } from '../types/agent';
import { answers } from './runAnswers';

// For tests that mock `api/agents` and `api/runs`.

type Send = (event: AgentPlannerStreamEvent) => void;

const { analysis, synthesis } = answers.agent_planner as Record<string, AgentPlannerStreamEvent[]>;

/** An event of the planner as the server sends it, with what the test is about. */
export const plannerEvent = (type: AgentPlannerStreamEvent['type'], over: Partial<AgentPlannerStreamEvent> = {}): AgentPlannerStreamEvent =>
  ({ ...[...analysis, ...synthesis].find((event) => event.type === type)!, ...over });

/** An event of the run that the planner works on. */
export let planner: Send;

/** Each request to the planner gets a run. Returns what follows it, for `followRun`. */
export function plannerRuns() {
  vi.mocked(startAgentPlanner).mockResolvedValue({ ...answers.agent_planner.start, run_id: 'run-plan', conversation_id: 'new' });
  return (onEvent: (event: never) => void) => {
    planner = onEvent as Send;
    return new AbortController();
  };
}
