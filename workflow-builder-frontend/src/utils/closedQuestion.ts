import type { Approval } from '../types/approval';

/** Why a question was closed without an answer. Only the first two say that its run has ended. */
export function closedReason({ metadata }: Approval): string {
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
