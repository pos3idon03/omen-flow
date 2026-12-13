import type { Approval } from '../types/approval';

export function whoAnswers(approval: Approval): string {
  if (approval.operational_role_name) return `A member of ${approval.operational_role_name} answers this.`;
  return approval.operational_role_id
    ? 'A member of the chosen role answers this.'
    : 'Anyone with the Builder role can answer this.';
}

/** The description without the warning that the server puts before it: the page shows `metadata.note` on its own. */
export function descriptionOf({ description, metadata }: Approval): string {
  const before = metadata?.note ? `${metadata.note}\n\n` : '';
  return before && description.startsWith(before) ? description.slice(before.length) : description;
}
