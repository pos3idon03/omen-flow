import type { Approval } from '../types/approval';

/** To whom it goes, and what the page says of who answers. A role without a name is not the Builders. */
function reviewerOf(approval: Approval): { to: string; answers: string } {
  const role = approval.operational_role_name?.trim();
  if (role) return { to: role, answers: `A member of ${role} answers this.` };
  return approval.operational_role_id
    ? { to: 'The chosen role', answers: 'A member of the chosen role answers this.' }
    : { to: 'Anyone with the Builder role', answers: 'Anyone with the Builder role can answer this.' };
}

export const whoAnswers = (approval: Approval): string => reviewerOf(approval).answers;
export const recipientOf = (approval: Approval): string => reviewerOf(approval).to;

/** When an open request expires, or an empty text. It stays open for a moment after its deadline. */
export function deadlineOf({ status, expires_at }: Approval): string {
  if (status !== 'pending' || !expires_at) return '';
  const end = new Date(expires_at);
  const now = new Date();
  const when = end.toLocaleString('en-US', {
    month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit',
    ...(end.getFullYear() === now.getFullYear() ? {} : { year: 'numeric' }),
  });
  return `${end > now ? 'Expires' : 'Time to answer ended'} ${when}`;
}

export const UNKNOWN_SENDER = 'Unknown sender';

/** Without a name when that is the address, which would be there twice. */
export function senderOf(approval: Approval): { name: string; email: string } {
  const name = approval.requested_by_name?.trim() ?? '';
  const email = approval.requested_by_email?.trim() ?? '';
  return { name: name.toLowerCase() === email.toLowerCase() ? '' : name, email };
}

/** The description without the warning that the server puts before it: the page shows `metadata.note` on its own. */
export function descriptionOf({ description, metadata }: Approval): string {
  const before = metadata?.note ? `${metadata.note}\n\n` : '';
  return before && description.startsWith(before) ? description.slice(before.length) : description;
}
