import type { useDeepAgentStore } from '../stores/deepAgentStore';

type Plan = Pick<ReturnType<typeof useDeepAgentStore.getState>, 'planStatus' | 'waiting' | 'runId' | 'messages'>;

/** Why a message from the conversation must not take the place of its plan. None when nothing would be lost. */
export function whyPlanStays({ planStatus, waiting, runId, messages }: Plan): string | null {
  const isNotLoaded = planStatus === 'error' && messages.length === 0;
  if (waiting) return 'The plan of this conversation waits for a reviewer.';
  if (planStatus === 'awaiting_approval') return 'The plan of this conversation waits for your approval.';
  if (planStatus === 'awaiting_step_clarification') return 'The plan of this conversation asks you a question.';
  if (planStatus === 'planning' || planStatus === 'executing') return 'The plan of this conversation is still at work.';
  if (planStatus === 'unknown' || isNotLoaded || (planStatus === 'error' && runId)) {
    return 'It is not known whether the plan of this conversation is still at work.';
  }
  return null;
}
