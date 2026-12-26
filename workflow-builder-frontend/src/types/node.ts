import type { MediaOptions } from './llmVendors';

export type NodeType =
  | 'agent'
  | 'router'
  | 'human'
  | 'transformer'
  | 'start'
  | 'end'
  | 'trigger';

export const CONTROL_FLOW_TYPES: ReadonlySet<NodeType> = new Set(['start', 'end', 'trigger']);
export const NODE_TYPES_WITH_LLM: NodeType[] = ['agent', 'human'];

export type TriggerService = 'chat' | 'telegram' | 'slack';

export type OutputFormat = 'markdown' | 'json' | 'text' | 'image' | 'video';
export type Capability = 'read_only' | 'actionable';
export type RouterType = 'rule' | 'decision';
export type ExecutionMode = 'solo' | 'plan_execute' | 'crew' | 'debate' | 'deep_agent';

export interface PlanExecuteConfig {
  max_plan_steps?: number;
}

export interface CrewMember {
  _uid?: string;
  name: string;
  role: string;
  tools: string[];
}

export interface CrewConfig {
  members: CrewMember[];
  delegation: 'allow' | 'deny';
  max_rounds: number;
}

export interface Perspective {
  _uid?: string;
  name: string;
  stance: string;
}

export interface DebateConfig {
  perspectives: Perspective[];
  max_rounds: number;
  consensus_strategy: 'majority' | 'synthesis' | 'strongest';
}

export interface DeepAgentConfig {
  enable_subagents?: boolean;
  enable_filesystem?: boolean;
  max_subagent_depth?: number;
  interrupt_tools?: string[];
  enable_memory?: boolean;
  backend_type?: 'state' | 'store' | 'sandbox';
  enable_skills?: boolean;
}

export interface PromptConfig {
  role: string;
  task: string;
  constraints: string;
  structure: string;
  examples: string;
}

export interface LLMRef {
  vendor_name: string;
  name: string;
}

export interface InlineLLMConfig {
  llm: LLMRef;
  max_tokens: number;
  temperature: number;
  base_url?: string;
  config_id?: string;
  /** Only for an image or video model. */
  media_options?: MediaOptions;
}

export interface ToolInstanceConfig {
  recipients?: string[];
}

export type ReasoningStrategy =
  | 'cot'
  | 'cod'
  | 'tot'
  | 'aot'
  | 'ltm'
  | 'self-consistent'
  | 'self-refine'
  | 'reflexion';

export const STRATEGY_LABELS: Record<ReasoningStrategy, string> = {
  cot: 'Chain of Thought',
  cod: 'Chain of Draft',
  tot: 'Tree of Thought',
  aot: 'Atom of Thought',
  ltm: 'Least to Most',
  'self-consistent': 'Self-Consistent',
  'self-refine': 'Self-Refine',
  reflexion: 'Reflexion',
};

/** The step has the config of this agent. */
export interface AgentLink {
  agent_id: string;
  /** Null: always the newest. */
  version: string | null;
  /** The agent was deleted, so the step cannot run. */
  missing?: boolean;
}

export interface AgentConfig {
  /** Only of a step of a workflow. */
  agent_link?: AgentLink;
  /** What a linked step is told after the task of its agent. */
  step_instructions?: string;
  llm_config?: InlineLLMConfig;
  prompt?: PromptConfig;
  prompt_id?: string;
  /** The text of the library as it was taken. It tells a newer one of the library from one that was changed here. */
  prompt_base?: PromptConfig;
  skills?: string[];
  tool_configs?: Record<string, ToolInstanceConfig>;
  output_format?: OutputFormat;
  capability?: Capability;
  max_iterations?: number;
  max_tool_rounds?: number;
  tool_timeout?: number;
  max_tool_result_chars?: number;
  max_llm_retries?: number;
  parallel_tool_calls?: boolean;
  skill_approval_configs?: Record<string, SkillApprovalConfig>;
  execution_mode?: ExecutionMode;
  plan_config?: PlanExecuteConfig;
  crew_config?: CrewConfig;
  debate_config?: DebateConfig;
  deep_agent_config?: DeepAgentConfig;
  strategy?: ReasoningStrategy;
  pdf_ocr_mode?: 'auto' | 'paddleocr' | 'pymupdf' | 'markitdown' | 'llm_ocr';
}

export type RuleOperator = 'contains' | 'equals' | 'greater_than' | 'less_than';

export interface RuleCondition {
  /** Empty: the whole text of the step before. Otherwise that text is read as JSON. */
  field: string;
  operator: RuleOperator;
  value: string;
  /** Node id. */
  target: string;
}

export interface RouterConfig {
  router_type?: RouterType;
  /** Rule mode: the first condition that fits wins, else the node id of `otherwise_route`. */
  conditions?: RuleCondition[];
  /** How rules were stored before `conditions`. They are followed only while there are no conditions. */
  rules?: Record<string, string>;
  otherwise_route?: string;
  /** Decision mode: what the decision model is asked; how sure it must be (else the Settings); the node id taken when unsure. */
  decision_instructions?: string;
  decision_threshold?: number;
  low_confidence_route?: string;
}

/** `chat`: whoever speaks with the agent answers. Only for a connected app. */
export type NotificationChannel = 'approvals_page' | 'slack' | 'chat';

export type ApprovalMode = 'input';

export interface SkillApprovalConfig {
  enabled: boolean;
  notification_channel?: NotificationChannel;
  slack_channel_id?: string;
  slack_bot_id?: string;
  operational_role_id?: string;
}

export interface HumanConfig {
  approval_mode?: ApprovalMode;
  notification_channel?: NotificationChannel;
  slack_channel_id?: string;
  slack_bot_id?: string;
  operational_role_id?: string;
  /** Without it the request never expires. */
  expires_after_minutes?: number;
  llm_config?: InlineLLMConfig;
}

export interface TransformerConfig {
  transform_type?: string;
  /** transform_type "code": an AI-generated step. It runs only while its code is the approved one. */
  description_of_step?: string;
  code?: string;
  sample_input?: string;
  approved_code_hash?: string | null;
}

export interface TriggerConfig {
  trigger_service: TriggerService;
}

/** The knowledge of an agent. */
export interface RAGConfig {
  rag_store_id?: string;
  top_k?: number;
  use_graph?: boolean;
  use_vector?: boolean;
}

export type NodeConfig =
  | AgentConfig
  | RouterConfig
  | HumanConfig
  | TransformerConfig
  | TriggerConfig;

export interface NodeResponse {
  id: string;
  workflow_id: string;
  node_type: NodeType;
  name: string;
  description: string;
  config: Record<string, unknown>;
  department_id?: string | null;
}

export interface CreateNodeRequest {
  node_type: NodeType;
  name: string;
  description: string;
  config: Record<string, unknown>;
  department_id?: string | null;
}

export interface UpdateNodeRequest {
  name?: string;
  description?: string;
  config?: Record<string, unknown>;
  department_id?: string | null;
}

export interface NodeListResponse {
  nodes: NodeResponse[];
  total: number;
}

export interface CreateNodeResponse {
  node: NodeResponse;
}

export const NODE_TYPE_LABELS: Record<NodeType, string> = {
  agent: 'Agent',
  router: 'Decision',
  human: 'Approval',
  transformer: 'Code step',
  start: 'Start',
  end: 'End',
  trigger: 'Trigger',
};

/** Colours of the theme, so they follow light and dark. For `style` and SVG. */
export const NODE_TYPE_COLORS: Record<NodeType, string> = {
  agent: 'rgb(var(--node-agent))',
  router: 'rgb(var(--node-router))',
  human: 'rgb(var(--node-human))',
  transformer: 'rgb(var(--node-transformer))',
  start: 'rgb(var(--success))',
  end: 'rgb(var(--danger))',
  trigger: 'rgb(var(--warning))',
};
