import apiClient from './client';
import type { SavedIn, StartRunResponse } from './runs';
import type { Attachment } from '../types/execution';
import type { ApprovalDecision } from '../types/approval';

/** Gives a message to an agent, which works on a run. `interruptId` names the question that it answers. */
export async function startAgentRun(
  agentId: string,
  message: string,
  threadId?: string,
  attachments?: Attachment[],
  interruptId?: string,
  savedIn?: SavedIn,
): Promise<StartRunResponse> {
  const { data } = await apiClient.post<StartRunResponse>(`/agents/${agentId}/chat/start`, {
    message,
    thread_id: threadId,
    attachments: attachments ?? [],
    interrupt_id: interruptId,
    ...savedIn,
  });
  return data;
}

/** Answers the question `interruptId` about a tool of the agent. The rest is on a new run. */
export async function resumeAgentRun(
  agentId: string,
  threadId: string,
  decision: ApprovalDecision,
  feedback?: string,
  interruptId?: string,
  savedIn?: SavedIn,
): Promise<StartRunResponse> {
  const { data } = await apiClient.post<StartRunResponse>(`/agents/${agentId}/chat/${threadId}/resume`, {
    decision,
    feedback,
    interrupt_id: interruptId,
    ...savedIn,
  });
  return data;
}
