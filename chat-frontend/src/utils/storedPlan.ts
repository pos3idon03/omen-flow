import type { DeepAgentConversation, DeepAgentMessage } from '../api/deepAgent';

/** Types in the metadata of saved messages that are only for the page. Their twins are in plan_conversation.py of the backend. */
export const NOTE = { run: 'run_id', approved: 'plan_approved', dismissed: 'plan_dismissed', attachments: 'attachments' } as const;
const NOTES: unknown[] = Object.values(NOTE);

/** How a planning has ended that made nothing, by the type in the metadata of its message. */
export const NO_PLAN: Record<string, 'error' | 'stopped' | undefined> = { plan_error: 'error', plan_stopped: 'stopped' };

export const isNote = ({ metadata }: Pick<DeepAgentMessage, 'metadata'>) => NOTES.includes(metadata?.type);
const isNoteOf = (type: string) => (m: DeepAgentMessage) => m.metadata?.type === type;

function newestPlan({ messages }: DeepAgentConversation): DeepAgentMessage | undefined {
  return messages.filter((m) => m.message_type === 'plan').pop();
}

/**
 * How the newest plan stands that has no run:
 * - `waiting`: for an approval
 * - `unknown`: it was approved, but nobody has said whether its run has begun
 * - `dropped`: the person asked for another one, or began anew
 *
 * Null for any other plan: its run or its conversation says how it stands. Of one without `saves_approval`, which
 * is an old one, the run can have been lost.
 */
export function approvalOf(conv: DeepAgentConversation): 'waiting' | 'unknown' | 'dropped' | null {
  const plan = newestPlan(conv);
  if (!plan?.metadata?.saves_approval) return null;
  const at = conv.messages.indexOf(plan);
  const after = conv.messages.slice(at + 1);
  if (after.some(isNoteOf(NOTE.run))) return null;
  // `taken_by`: a run is just being queued for it.
  if (after.some(isNoteOf(NOTE.approved)) || plan.metadata.taken_by) {
    const older = runsBefore(conv, at);
    const hasEnded = after.some((m) => m.message_type === 'execution_done' && !older.has(m.metadata?.run_id));
    return hasEnded ? null : 'unknown';
  }
  return after.some((m) => m.role === 'user' || isNoteOf(NOTE.dismissed)(m)) ? 'dropped' : 'waiting';
}

function runsBefore({ messages }: DeepAgentConversation, at: number): Set<unknown> {
  return new Set(messages.slice(0, at).filter(isNoteOf(NOTE.run)).map((m) => m.metadata?.run_id));
}

/** The id of the plan of each run. A run is of the newest plan before it. */
export function plansOfRuns({ messages }: DeepAgentConversation): Map<unknown, string> {
  const plans = new Map<unknown, string>();
  let plan: string | undefined;
  for (const m of messages) {
    if (m.message_type === 'plan') plan = m.id;
    else if (plan && isNoteOf(NOTE.run)(m)) plans.set(m.metadata?.run_id, plan);
  }
  return plans;
}
