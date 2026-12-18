import type { DeepAgentConversation, DeepAgentMessage, DeepAgentPlan } from '../api/deepAgent';

/**
 * Types in the metadata of saved messages that are only for the page.
 * `attachments` must equal ATTACHMENTS_NOTE of the backend (workflow-builder-backend/app/features/agents/).
 */
export const NOTE = { run: 'run_id', approved: 'plan_approved', dismissed: 'plan_dismissed', attachments: 'attachments' } as const;
const NOTES: unknown[] = Object.values(NOTE);

/**
 * In the metadata of a plan whose approval is saved before its run starts. Only with it does a plan
 * without an approval certainly not run: of an older one the run can have been lost.
 */
export const SAVES_APPROVAL = { saves_approval: true };

export const isNote = ({ metadata }: Pick<DeepAgentMessage, 'metadata'>) => NOTES.includes(metadata?.type);
const isNoteOf = (type: string) => (m: DeepAgentMessage) => m.metadata?.type === type;

export function newestPlan({ messages }: DeepAgentConversation): DeepAgentMessage | undefined {
  return messages.filter((m) => m.message_type === 'plan').pop();
}

export function isSamePlan(stored: DeepAgentMessage | undefined, plan: DeepAgentPlan): boolean {
  try {
    return !!stored && JSON.stringify(JSON.parse(stored.content)) === JSON.stringify(plan);
  } catch {
    return false;
  }
}

/**
 * How the newest plan stands that has no run:
 * - `waiting`: for an approval
 * - `unknown`: it was approved, but nobody saved whether its run has begun
 * - `dropped`: the person asked for another one, or began anew
 *
 * Null for any other plan: its run or its conversation says how it stands.
 */
export function approvalOf(conv: DeepAgentConversation): 'waiting' | 'unknown' | 'dropped' | null {
  const plan = newestPlan(conv);
  if (!plan?.metadata?.saves_approval) return null;
  const at = conv.messages.indexOf(plan);
  const after = conv.messages.slice(at + 1);
  if (after.some(isNoteOf(NOTE.run))) return null;
  if (after.some(isNoteOf(NOTE.approved))) {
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
