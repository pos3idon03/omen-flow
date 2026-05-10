import { getAuthHeaders } from './client';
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
  const controller = new AbortController();
  const baseURL = import.meta.env.VITE_API_URL || 'http://localhost:8000';

  fetch(`${baseURL}/llm/configs/compare/stream`, {
    method: 'POST',
    headers: getAuthHeaders(),
    body: JSON.stringify({
      llm_config_id: params.configId,
      message: params.message,
      system_prompt: params.systemPrompt,
      prompt_id: params.promptId,
      attachments: params.attachments.length > 0 ? params.attachments : null,
      tool_ids: params.toolIds.length > 0 ? params.toolIds : null,
    }),
    signal: controller.signal,
  })
    .then(async (response) => {
      if (!response.ok) {
        throw new Error(`LLM compare stream failed: ${response.status}`);
      }
      const reader = response.body?.getReader();
      if (!reader) throw new Error('No readable stream');

      const decoder = new TextDecoder();
      let buffer = '';

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;

        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split('\n');
        buffer = lines.pop() || '';

        for (const line of lines) {
          if (line.startsWith('data: ')) {
            try {
              const parsed = JSON.parse(line.slice(6)) as LLMCompareEvent;
              onEvent(parsed);
            } catch {
              /* skip non-JSON lines */
            }
          }
        }
      }
      onDone();
    })
    .catch((err) => {
      if (err.name !== 'AbortError') onError(err);
    });

  return controller;
}
