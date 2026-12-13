import { streamPost } from './sse';
import type { Attachment } from '../types/execution';

export type LLMCompareEvent =
  | { type: 'token'; content: string }
  | { type: 'tool_call'; name: string; args: Record<string, unknown> }
  | { type: 'tool_result'; name: string; content: string }
  | { type: 'done' }
  | { type: 'error'; message: string };

export interface StreamLLMCompareParams {
  configId: string;
  message: string;
  systemPrompt: string | null;
  promptId: string | null;
  attachments: Attachment[];
  toolIds: string[];
}

export function streamLLMCompare(
  params: StreamLLMCompareParams,
  onEvent: (event: LLMCompareEvent) => void,
  onError: (err: Error) => void,
  onDone: () => void,
): AbortController {
  const body = {
    llm_config_id: params.configId,
    message: params.message,
    system_prompt: params.systemPrompt,
    prompt_id: params.promptId,
    attachments: params.attachments.length > 0 ? params.attachments : null,
    tool_ids: params.toolIds.length > 0 ? params.toolIds : null,
  };
  return streamPost('/llm/configs/compare/stream', body, onEvent, onError, onDone, 'LLM compare stream failed');
}
