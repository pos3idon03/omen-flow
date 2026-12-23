import type { Approval } from '../types/approval';

/** Whether its deadline went by. The server stores it as rejected, but nobody rejected it. */
export function isTimedOut({ status, metadata }: Approval): boolean {
  return status === 'rejected' && metadata?.resolved_via === 'expired';
}

/** Whether it ended without an answer: its deadline went by, or it was closed. The page calls both Expired. */
export function isExpired(approval: Approval): boolean {
  return approval.status === 'superseded' || isTimedOut(approval);
}

/** Why a question ended without an answer. Only `plan_stopped` and `plan_ended` say that its run has ended. */
export function closedReason(approval: Approval): string {
  if (isTimedOut(approval)) return 'No answer in time.';
  const { metadata } = approval;
  switch (metadata?.closed_by) {
    case 'plan_stopped':
      return metadata.closed_reason || 'The run was stopped.';
    case 'plan_ended':
      return metadata.closed_reason || 'The run has ended.';
    case 'new_pause':
      return 'The question was replaced by a newer one.';
    case 'answered_elsewhere':
      return 'The question was closed: it was answered in another place.';
    case 'plan_went_on':
      return 'The question was closed: the plan went on without it.';
    default:
      return 'The question was closed because it was out of date.';
  }
}
