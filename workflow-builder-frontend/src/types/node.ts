export type NodeType =
  | 'agent'
  | 'supervisor'
  | 'router'
  | 'human'
  | 'transformer'
  | 'start'
  | 'end'
  | 'trigger'
  | 'rag'
  | 'document_ingestion';

export const CONTROL_FLOW_TYPES: ReadonlySet<NodeType> = new Set(['start', 'trigger']);
export const NODE_TYPES_WITH_LLM: NodeType[] = ['agent', 'supervisor', 'human'];

export type TriggerService = 'chat' | 'telegram' | 'slack';

export type OutputFormat = 'markdown' | 'json' | 'text' | 'image' | 'video';
export type Capability = 'read_only' | 'actionable';
export type RouterType = 'rule' | 'semantic' | 'classifier' | 'plan' | 'decision';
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

export interface AgentConfig {
  llm_config?: InlineLLMConfig;
  prompt?: PromptConfig;
  prompt_id?: string;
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

export interface SupervisorConfig {
  llm_config?: InlineLLMConfig;
  prompt?: PromptConfig;
  prompt_id?: string;
  max_iterations?: number;
  strategy?: ReasoningStrategy;
  sequential?: boolean;
}

export interface RouterConfig {
  router_type?: RouterType;
  rules?: Record<string, string>;
  /** Decision mode: what the decision model is asked; how sure it must be (else the Settings); the node id taken when unsure. */
  decision_instructions?: string;
  decision_threshold?: number;
  low_confidence_route?: string;
}

export type NotificationChannel = 'approvals_page' | 'slack';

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
  prompt?: PromptConfig;
  prompt_id?: string;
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

export interface RAGConfig {
  rag_store_id?: string;
  top_k?: number;
  use_graph?: boolean;
  use_vector?: boolean;
}

export interface DocumentIngestionConfig {
  embedding_model?: string;
  chunking_strategy?: 'fixed' | 'semantic' | 'section';
  chunk_size?: number;
  chunk_overlap?: number;
}

export type NodeConfig =
  | AgentConfig
  | SupervisorConfig
  | RouterConfig
  | HumanConfig
  | TransformerConfig
  | TriggerConfig
  | RAGConfig
  | DocumentIngestionConfig;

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
  auto_created_nodes: Record<string, unknown>[];
  auto_created_edges: { id: string; workflow_id: string; source_id: string; target_id: string; condition: string | null }[];
}

export const NODE_TYPE_LABELS: Record<NodeType, string> = {
  agent: 'Agent',
  supervisor: 'Supervisor',
  router: 'Router',
  human: 'Human',
  transformer: 'Transformer',
  start: 'Start',
  end: 'End',
  trigger: 'Trigger',
  rag: 'RAG',
  document_ingestion: 'Document Ingestion',
};

export const NODE_TYPE_COLORS: Record<NodeType, string> = {
  agent: '#1DB954',
  supervisor: '#A855F7',
  router: '#3B82F6',
  human: '#F97316',
  transformer: '#14B8A6',
  start: '#22C55E',
  end: '#EF4444',
  trigger: '#F59E0B',
  rag: '#06B6D4',
  document_ingestion: '#8B5CF6',
};
