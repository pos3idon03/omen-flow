/** The last event of a run. Nothing follows it on the same stream. */
const LAST_EVENTS = new Set(['done', 'interrupted', 'interrupt', 'terminated', 'error']);

export function isLastEvent(type: string): boolean {
  return LAST_EVENTS.has(type);
}

/** Whether a reviewer answers this question, so the person in the chat can only wait. */
export function isForReviewer(channel: unknown): boolean {
  return channel === 'slack' || channel === 'approvals_page';
}

/** The server's answer when the question was answered, stopped or replaced in the meantime. */
export function isNoQuestionLeft(message: string): boolean {
  return message.startsWith('There is no question waiting');
}

/** Whether a stop is complete. "Cancellation requested" is not: the run can still end in another way. */
export function isStopComplete(message: string): boolean {
  return message === 'Terminated';
}
