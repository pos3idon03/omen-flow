import type { Approval } from '../types/approval';

/** The approval whose answer this run goes on with: they have the same id. */
export function approvalOfRun(approvals: Approval[], runId: string | undefined): Approval | undefined {
  return runId ? approvals.find((a) => a.id.replace(/-/g, '') === runId) : undefined;
}
