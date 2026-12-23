import type { ExportBundleResponse } from '../api/exchange';
import type { EdgeResponse } from './edge';
import type { NodeResponse } from './node';
import type { PlannerEntry, PlannerEvent, PlannerLine, PlannerRow } from './planner';

/** What is read of a step of the plan. The bundle has the rest. */
export interface PlanStep {
  name: string;
  /** The reason for this step. */
  why: string;
  /** Only an agent has it. */
  needs_knowledge?: boolean;
}

/** A node of the bundle. */
export type StepNode = Omit<NodeResponse, 'workflow_id'>;
export type StepEdge = Omit<EdgeResponse, 'workflow_id'>;

/** A step as it is made, with what the plan says about it. */
export interface Step extends StepNode {
  why: string;
  needsKnowledge: boolean;
}

/** The model says that this step only reads with these tools. Only a person can know that. */
export interface Claim {
  step: string;
  tools: string[];
}

/** A workflow that was checked on the server and is not saved as one. */
export interface Proposal {
  plan: { name: string; description: string; steps: PlanStep[] };
  /** For the import. Its nodes have no positions. */
  bundle: ExportBundleResponse;
  /** What is left for the person to do after the import. */
  notes: string[];
  claims: Claim[];
}

export interface WorkflowPlannerRow extends PlannerRow {
  metadata?: {
    type?: string;
    proposal?: Proposal;
    /** Why no plan that works came of it. */
    problems?: string[];
  } | null;
}

export interface WorkflowPlannerTalk extends PlannerEntry {
  messages: WorkflowPlannerRow[];
  running_run_id?: string | null;
}

/** The last event of a run has the saved message, or null when the conversation was deleted meanwhile. */
export interface WorkflowPlannerEvent extends PlannerEvent {
  message?: string | WorkflowPlannerRow | null;
}

export interface WorkflowPlannerLine extends PlannerLine {
  /** Of the saved message. One that was just written has none here. */
  id?: string;
  proposal?: Proposal;
  problems?: string[];
}
