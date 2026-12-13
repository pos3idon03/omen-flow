/** The last event of a run. Nothing follows it on the same stream. */
const LAST_EVENTS = new Set(['done', 'interrupted', 'interrupt', 'terminated', 'error']);

export function isLastEvent(type: string): boolean {
  return LAST_EVENTS.has(type);
}

/** Whether a reviewer answers this question, so the person in the chat can only wait. */
export function isForReviewer(channel: unknown): boolean {
  return channel === 'slack' || channel === 'approvals_page';
}

/** Whether a refused answer or an error event says that the open question is not the one on the screen, or that none is. */
export function isQuestionOutdated(refused: unknown): boolean {
  const code = (refused as { code?: string } | null)?.code;
  return code === 'no_question_waiting' || code === 'question_not_shown';
}

/** The question that is open instead, as its event. Null when there is none, or when this person may not read it. */
export function openQuestionOf<T extends object>(refused: T): (T & { type: 'interrupt' }) | null {
  const { code, question } = refused as { code?: string; question?: T };
  return code === 'question_not_shown' && question ? { ...question, type: 'interrupt' } : null;
}

export const LEFT_QUESTION = 'You left this question. A reviewer can still answer it under Approvals.';
