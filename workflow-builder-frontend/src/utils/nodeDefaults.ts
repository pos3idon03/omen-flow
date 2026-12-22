import type { NodeType, PromptConfig } from '../types/node';

export const AGENT_DEFAULT_PROMPT: PromptConfig = {
  role: '',
  task:
    '1. **Tool Alignment**: Match what the step before gives you, or what the person asks, to your specific tool definitions.\n' +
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
    '- Provide a technical summary for the next step.\n' +
    '- Include raw IDs or URLs returned by tools for downstream use.',
  examples: '',
};

/** Without `llm_config`: a new node uses the primary LLM of the system until a person chooses a model. */
export function getDefaultConfig(nodeType: NodeType): Record<string, unknown> {
  switch (nodeType) {
    case 'agent':
      return {
        prompt: { ...AGENT_DEFAULT_PROMPT },
        skills: [],
        output_format: 'markdown',
        capability: 'read_only',
        execution_mode: 'solo',
        pdf_ocr_mode: 'paddleocr',
      };
    case 'router':
      return { router_type: 'rule', conditions: [] };
    case 'human':
      return { approval_mode: 'input', notification_channel: 'approvals_page' };
    case 'transformer':
      return { transform_type: 'code' };
    case 'trigger':
      return { trigger_service: 'chat' };
    default:
      return {};
  }
}

export const NODE_TYPE_DESCRIPTIONS: Record<NodeType, string> = {
  agent: 'Thinks, uses tools, knowledge and files',
  transformer: 'The same fixed calculation every time',
  router: 'Chooses the next step by a rule or a decision model',
  human: 'A person approves or rejects before it goes on',
  start: 'Where every run begins',
  end: 'Where the run is finished',
  trigger: 'What starts the workflow: a chat, Telegram or Slack message',
};

export const TRIGGER_SERVICE_LABELS: Record<string, string> = {
  chat: 'Chat',
  telegram: 'Telegram',
  slack: 'Slack',
};

export const TRIGGER_SERVICE_DESCRIPTIONS: Record<string, string> = {
  chat: 'A message in the chat app',
  telegram: 'A new Telegram message',
  slack: 'A message or mention of the Slack bot',
};
