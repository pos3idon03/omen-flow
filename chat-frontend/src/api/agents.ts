import { streamPost } from './sse';
import type { Attachment, SSEEvent } from '../types/execution';
import type { ApprovalDecision } from '../types/approval';

/** `interruptId` names the question that the message answers. A new request has none. */
export function streamAgentChat(
  agentId: string,
  message: string,
  onEvent: (event: SSEEvent) => void,
  onError: (err: Error) => void,
  onDone: () => void,
  threadId?: string,
  attachments?: Attachment[],
  interruptId?: string,
): AbortController {
  return streamPost(
    `/agents/${agentId}/chat/stream`,
    { message, thread_id: threadId ?? null, attachments: attachments ?? [], interrupt_id: interruptId },
    onEvent,
    onError,
    onDone,
    'Agent chat stream failed',
  );
}

/** Answers the question `interruptId` about a tool of the agent. */
export function resumeAgentChat(
  agentId: string,
  threadId: string,
  decision: ApprovalDecision,
  feedback: string | undefined,
  onEvent: (event: SSEEvent) => void,
  onError: (err: Error) => void,
  onDone: () => void,
  interruptId?: string,
): AbortController {
  return streamPost(
    `/agents/${agentId}/chat/${threadId}/resume`,
    { decision, feedback, interrupt_id: interruptId },
    onEvent,
    onError,
    onDone,
    'Agent resume stream failed',
  );
}
