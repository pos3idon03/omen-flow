import type { LinkState } from '../utils/promptLink';

export interface AgentUse {
  id: string;
  name: string;
  /** Null for what is not copied, such as a skill. */
  state: LinkState | null;
}

export interface StepUse extends AgentUse {
  workflow_id: string;
  workflow_name: string;
}

/** Who uses a prompt or a skill of the library. */
export interface Uses {
  agents: AgentUse[];
  steps: StepUse[];
}
