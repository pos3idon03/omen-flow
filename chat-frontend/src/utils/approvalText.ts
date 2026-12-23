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
