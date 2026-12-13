import type { Approval } from '../types/approval';

/** The approval whose answer this run goes on with: they have the same id. */
export function approvalOfRun(approvals: Approval[], runId: string | undefined): Approval | undefined {
  return runId ? approvals.find((a) => a.id.replace(/-/g, '') === runId) : undefined;
}

export function whoAnswers(approval: Approval): string {
  if (approval.operational_role_name) return `A member of ${approval.operational_role_name} answers this.`;
  return approval.operational_role_id
    ? 'A member of the chosen role answers this.'
    : 'Anyone with the Builder role can answer this.';
}
