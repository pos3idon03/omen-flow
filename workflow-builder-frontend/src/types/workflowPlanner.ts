import type { ExportBundleResponse } from '../api/exchange';
import type { EdgeResponse } from './edge';
import type { MediaOptions } from './llmVendors';
import type { NodeResponse, NodeType } from './node';
import type { PlannerEntry, PlannerEvent, PlannerLine, PlannerRow } from './planner';

/** What is read of a step of the plan. The bundle has the rest. */
export interface PlanStep {
  name: string;
  /** The reason for this step. */
  why: string;
  /** Only an agent has it. */
  needs_knowledge?: boolean;
  /** The names of the artifacts it uses. */
  templates?: string[];
  /** The name of the agent that it shares. */
  agent?: string;
}

/** A node of the bundle. */
export type StepNode = Omit<NodeResponse, 'workflow_id'>;
export type StepEdge = Omit<EdgeResponse, 'workflow_id'>;

/** A step as it is made, with what the plan says about it. */
export interface Step extends StepNode {
  why: string;
  needsKnowledge: boolean;
  templates: string[];
  sharedAgent?: string;
}

/** What a person has to confirm. Without a text: this step only reads with these tools. */
export interface Claim {
  step: string;
  tools: string[];
  text?: string;
}

/** The model with which a step makes images or videos. */
export interface StepModel {
  step: string;
  kind: 'image' | 'video';
  model: string;
  options: MediaOptions;
  /** In words. Null: nobody knows it. */
  price: string | null;
}

/** A workflow that was checked on the server and is not saved as one. */
export interface Proposal {
  plan: { name: string; description: string; steps: PlanStep[] };
  /** For the import. Its nodes have no positions. */
  bundle: ExportBundleResponse;
  /** What is left for the person to do after the import. */
  notes: string[];
  claims: Claim[];
  models: StepModel[];
}

/** A field of a new step. Null: the editor fills it at first, and it must be emptied. */
export interface NewField {
  tab: string;
  key: string | null;
  field: string;
  value: string | null;
}

/** Something that a person does in the editor. The step and its texts are as they are saved. */
export interface ChangeItem {
  action: 'change_workflow' | 'add_step' | 'change' | 'remove_arrow' | 'add_arrow' | 'remove_step';
  /** Null for a new step, and for the workflow itself. */
  node_id: string | null;
  step: string;
  node_type: NodeType | null;
  /** What it does. Two kinds of Decision have the same type. Null for the workflow itself. */
  kind: 'agent' | 'code' | 'approval' | 'rule_decision' | 'model_decision' | 'older step' | null;
  /** Of the settings of a step. */
  tab: string | null;
  /** Of the field. The label is only for people. */
  key: string | null;
  /** By its label there. */
  field: string | null;
  /** Null: the field is empty. */
  before: string | null;
  after: string | null;
  why: string;
  /** The fields of a new step, or the two ends of an arrow. */
  details: NewField[] | { from: string; to: string; condition: string | null } | null;
}

/** Changes of a saved workflow, which a person makes. Nothing of them is saved. */
export interface Changes {
  workflow_id: string;
  /** The fingerprint of the workflow for which they were made. */
  base: string;
  items: ChangeItem[];
  notes: string[];
  claims: (Claim & { text: string })[];
  models: StepModel[];
}

/** A new workflow with the changes of a list. The one they were made for is as it was. */
export interface ChangedCopy {
  workflow_id: string;
  name: string;
  /** What is left for the person to do. */
  notes: string[];
}

export interface WorkflowPlannerRow extends PlannerRow {
  metadata?: {
    type?: string;
    proposal?: Proposal;
    changes?: Changes;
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
  changes?: Changes;
  problems?: string[];
}
