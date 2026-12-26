import type { LinkState } from '../utils/promptLink';

export interface AgentUse {
  id: string;
  name: string;
  /** Null for what is not copied, such as a skill. */
  state: LinkState | 'follows' | null;
}

export interface StepUse extends AgentUse {
  workflow_id: string;
  workflow_name: string;
}

/** Who uses a prompt, a skill or an agent. */
export interface Uses {
  agents: AgentUse[];
  steps: StepUse[];
}
