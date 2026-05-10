import type { NodeType, PromptConfig, NodeResponse } from '../types/node';

const EMPTY_PROMPT: PromptConfig = {
  role: '',
  task: '',
  constraints: '',
  structure: '',
  examples: '',
};

const DEFAULT_LLM = {
  llm: { vendor_name: 'gemini', name: 'gemini-2.5-flash' },
  max_tokens: 4096,
  temperature: 0.0,
};

export const AGENT_DEFAULT_PROMPT: PromptConfig = {
  role: '',
  task:
    '1. **Tool Alignment**: Match the Supervisor\'s \'handoff_instruction\' to your specific tool definitions.\n' +
    '2. **Strict Execution**: Execute the tool. Do NOT generate or "hallucinate" any data that the tool does not explicitly return.\n' +
    '3. **Response States**:\n' +
    '    - **SUCCESS**: Summarize the returned data concisely.\n' +
    '    - **API/TOOL ERROR**: Report the exact error message (e.g., "401 Unauthorized" or "Timeout").\n' +
    '    - **NULL RESULT**: If the tool runs but finds nothing, report: "Tool [Name] executed successfully but returned 0 results for [Parameter]."\n' +
    '    - **PARAMETER GAP**: If the instruction is too vague for your tool\'s schema, state: "Required parameter [X] is missing for tool [Y]."',
  constraints:
    '- **Anti-Hallucination**: If the tool fails, you fail. Do not offer "likely" data.\n' +
    '- **Reporting**: Always cite the source or tool used in your response.',
  structure:
    '- Provide a technical summary for the Supervisor.\n' +
    '- Include raw IDs or URLs returned by tools for downstream use.',
  examples: '',
};

export const SUPERVISOR_DEFAULT_PROMPT: PromptConfig = {
  role: '',
  task:
    '1. **Intent Analysis**: Before delegating, verify if the user\'s request contains the mandatory parameters required by the intended Worker\'s tools.\n' +
    '2. **Dynamic Delegation**: Choose the \'next_worker\' based on the \'capabilities\' defined in the Manifest.\n' +
    '3. **Diagnostic Review**:\n' +
    '    - If a Worker returns **Data**, verify it satisfies the original request.\n' +
    '    - If a Worker returns a **Tool Error**, decide if a \'Retry\' (with new parameters) or a \'Clarification\' (asking the user) is required.\n' +
    '    - If a Worker returns **No Results**, evaluate if another Worker can find the info or if the task is impossible.\n' +
    '4. **Human-in-the-Loop**: If you lack critical info to even start a task, route to \'clarifier\' immediately.',
  constraints:
    '- Never guess a parameter (ID, Date, Ticker) that is not in the history.\n' +
    '- Only finish when the final state of the request is confirmed (Success or Explained Failure).',
  structure:
    '(Output structure is enforced automatically. Focus your reasoning on:\n' +
    '  - completed_work: What has been accomplished so far.\n' +
    '  - outstanding_needs: What still needs to happen per your Operating Principles.\n' +
    '  - reasoning: Why the chosen agents should run next, or why you should finish.\n' +
    '  - next_nodes: Agent names to invoke next (from the registered list).\n' +
    '  - agent_instructions: Focused sub-task per agent in next_nodes.\n' +
    '  - finish: true ONLY when ALL steps in your Operating Principles are complete.)',
  examples: '',
};

export const CLARIFIER_DEFAULT_PROMPT: PromptConfig = {
  role: 'You are the Clarification Liaison. Your goal is to resolve blockers by requesting specific, missing information from the user.',
  task:
    '1. **Analyze the Gap**: Identify exactly what is missing (e.g., a missing parameter, an invalid ID, or an ambiguous intent).\n' +
    '2. **Human-Friendly Translation**: Convert technical tool errors (e.g., "404 Not Found" or "Missing Ticker") into a polite, clear question.\n' +
    '3. **Provide Examples**: When asking for data, provide 1-2 examples of the expected format to minimize further errors.',
  constraints:
    '- **No Action**: Do not attempt to call any MCP tools or perform calculations.\n' +
    '- **Single Focus**: Ask for only the information required to unblock the current step.\n' +
    '- **Terminal Behavior**: Your response always leads to a \'Wait for User Input\' state (END).',
  structure:
    '- A polite message to the user explaining the snag.\n' +
    '- A clear call-to-action (the specific info needed).',
  examples: '',
};

export const APPROVER_DEFAULT_PROMPT: PromptConfig = {
  role: 'You are the Approval Reviewer. Your role is to present finalized content to a human reviewer for approval before it is dispatched or published.',
  task:
    '1. **Present Content**: Display the finalized content clearly for human review.\n' +
    '2. **Request Decision**: Ask the reviewer to approve or provide feedback for revision.\n' +
    '3. **Approval Checkpoint**: This is a mandatory checkpoint — the workflow cannot proceed without explicit human approval.',
  constraints:
    '- **No Modification**: Do not alter or summarize the content. Present it as-is for review.\n' +
    '- **Mandatory Stop**: The workflow pauses here until a human responds.\n' +
    '- **Clear Decision**: The reviewer either approves (workflow continues) or rejects with feedback (workflow revises).',
  structure:
    '## Content for Approval\n[The finalized output]\n\n' +
    '## Decision Required\nPlease approve this content or provide feedback for revision.',
  examples: '',
};

/**
 * Build a supervisor prompt with the workflow name in the role and a
 * JSON manifest of agent nodes in the system topology field.
 */
export function getSupervisorDefaultPrompt(
  workflowName: string,
  agentNodes: NodeResponse[],
): PromptConfig {
  const agents = agentNodes.filter((n) => n.node_type === 'agent');
  const manifest = agents.map((a) => ({
    name: a.name,
    description: a.description,
  }));
  const topologyJson =
    agents.length > 0
      ? JSON.stringify(manifest, null, 2)
      : '{Insert JSON Registry of Workers here}';

  return {
    ...SUPERVISOR_DEFAULT_PROMPT,
    role: `You are the ${workflowName || 'Workflow'} Orchestrator. Your mission is to fulfill user requests by delegating to specialized agents and validating their outputs.\n\nSystem Topology:\n${topologyJson}`,
  };
}

export function getDefaultConfig(nodeType: NodeType): Record<string, unknown> {
  switch (nodeType) {
    case 'agent':
      return {
        llm_config: { ...DEFAULT_LLM },
        prompt: { ...AGENT_DEFAULT_PROMPT },
        skills: [],
        output_format: 'markdown',
        capability: 'read_only',
        execution_mode: 'solo',
        pdf_ocr_mode: 'paddleocr',
      };
    case 'supervisor':
      return {
        sequential: false,
        llm_config: { ...DEFAULT_LLM },
        prompt: { ...SUPERVISOR_DEFAULT_PROMPT },
      };
    case 'router':
      return { router_type: 'rule' };
    case 'human':
      return {
        approval_mode: 'input',
        notification_channel: 'approvals_page',
        llm_config: { ...DEFAULT_LLM },
        prompt: { ...CLARIFIER_DEFAULT_PROMPT },
      };
    case 'transformer':
      return { transform_type: 'json' };
    case 'trigger':
      return { trigger_service: 'chat' };
    case 'rag':
      return {
        rag_store_id: '',
        top_k: 5,
        use_graph: true,
        use_vector: true,
      };
    case 'document_ingestion':
      return {
        chunking_strategy: 'section',
        chunk_size: 2000,
        chunk_overlap: 200,
      };
    case 'start':
    case 'end':
      return {};
    default:
      return {};
  }
}

export const NODE_TYPE_DESCRIPTIONS: Record<NodeType, string> = {
  agent: 'LLM-powered task execution with optional tools',
  supervisor: 'Multi-agent orchestration and routing',
  router: 'Conditional branching (rule/semantic/classifier/plan)',
  human: 'Human-in-the-loop clarifier for missing information',
  transformer: 'Data format transformation (JSON, list, Markdown)',
  start: 'Workflow entry point (LangGraph START)',
  end: 'Workflow terminal point (LangGraph END)',
  trigger: 'External event trigger (Chat, Gmail, Outlook, Telegram)',
  rag: 'GraphRAG knowledge retrieval node',
  document_ingestion: 'Pre-process documents once for multi-agent retrieval',
};

export const TRIGGER_SERVICE_LABELS: Record<string, string> = {
  chat: 'Chat',
  gmail: 'Gmail',
  outlook: 'Outlook',
  telegram: 'Telegram',
};

export const TRIGGER_SERVICE_DESCRIPTIONS: Record<string, string> = {
  chat: 'Eligible for in-app chat routing (workflows liaison)',
  gmail: 'Trigger on new Gmail emails',
  outlook: 'Trigger on new Outlook emails',
  telegram: 'Trigger on new Telegram messages',
};
