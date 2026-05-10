import { getAuthHeaders } from './client';
import type { Attachment } from '../types/execution';

export interface AgentChatSSEEvent {
  type:
    | 'chunk'
    | 'done'
    | 'error'
    | 'interrupt'
    | 'thinking'
    | 'tool_call'
    | 'thread_id'
    | 'terminated';
  content?: string;
  response?: string;
  message?: string;
  node?: string;
  name?: string;
  thread_id?: string;
  workflow_name?: string;
  attachments?: Attachment[];
  interrupt_prompt?: string;
  interrupt_node?: string;
  interrupt_content?: string;
  interrupt_type?: string;
  notification_channel?: string;
  path_taken?: string[];
  trace_id?: string;
}

export function streamAgentChat(
  agentId: string,
  message: string,
  onEvent: (event: AgentChatSSEEvent) => void,
  onError: (err: Error) => void,
  onDone: () => void,
  threadId?: string,
  attachments?: Attachment[],
): AbortController {
  const controller = new AbortController();
  const baseURL = import.meta.env.VITE_API_URL || 'http://localhost:8000';

  fetch(`${baseURL}/agents/${agentId}/chat/stream`, {
    method: 'POST',
    headers: getAuthHeaders(),
    body: JSON.stringify({
      message,
      thread_id: threadId ?? null,
      attachments: attachments ?? [],
    }),
    signal: controller.signal,
  })
    .then(async (response) => {
      if (!response.ok) throw new Error(`Agent chat stream failed: ${response.status}`);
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
              onEvent(JSON.parse(line.slice(6)));
            } catch {
              /* skip non-JSON */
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
