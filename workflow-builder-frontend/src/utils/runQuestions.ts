/** The last event of a run. Nothing follows it on the same stream. */
const LAST_EVENTS = new Set(['done', 'interrupted', 'interrupt', 'terminated', 'error']);

export function isLastEvent(type: string): boolean {
  return LAST_EVENTS.has(type);
}

/** Whether a reviewer answers this question, so the person in the chat can only wait. */
export function isForReviewer(channel: unknown): boolean {
  return channel === 'slack' || channel === 'approvals_page';
}

/** Whether a refused answer or an error event says that no question is open any more. */
export function isNoQuestionLeft(refused: unknown): boolean {
  return (refused as { code?: string } | null)?.code === 'no_question_waiting';
}

export const LEFT_QUESTION = 'You left this question. A reviewer can still answer it under Approvals.';
