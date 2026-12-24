import { getWorkflowPlannerConversation, startWorkflowPlanner } from '../api/workflowPlanner';
import type {
  WorkflowPlannerEvent, WorkflowPlannerLine, WorkflowPlannerRow, WorkflowPlannerTalk,
} from '../types/workflowPlanner';
import { usePlanner } from './usePlanner';

const lineOf = ({ id, role, content, metadata }: WorkflowPlannerRow): WorkflowPlannerLine => ({
  id,
  role,
  content,
  proposal: metadata?.proposal,
  changes: metadata?.changes,
  // The planner often lists them in its answer already.
  problems: metadata?.problems?.filter((problem) => !content.includes(problem)),
});

/** The last event brings the message that was saved. */
const resultIn = ({ type, message }: WorkflowPlannerEvent) =>
  (type === 'done' && message && typeof message === 'object' ? lineOf(message) : undefined);

/** The chat with the planner of workflows: about a saved one, or without `workflowId` about a new one. */
export function useWorkflowPlanner(
  conversationId: string | null, onConversationCreated: (id: string) => void, workflowId?: string, initialText?: string,
) {
  const chat = usePlanner<string, WorkflowPlannerTalk, WorkflowPlannerLine, WorkflowPlannerEvent>({
    conversationId,
    onConversationCreated,
    initialText,
    start: workflowId
      ? (text, talk, requestId) => startWorkflowPlanner(text, talk, requestId, workflowId)
      : startWorkflowPlanner,
    read: getWorkflowPlannerConversation,
    lineOf,
    resultIn,
  });
  return {
    chat,
    /** False when it cannot be sent now. */
    send: (text = chat.input) => chat.say(text, (written) => written),
    doing: chat.progress.filter(({ content }) => content).pop()?.content ?? '',
  };
}
