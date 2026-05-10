import apiClient from './client';
import type { Approval } from '../types/approval';

interface CategorisedApprovals {
  to_give: Approval[];
  to_receive: Approval[];
  done: Approval[];
}

export async function fetchApprovalsCategorised(): Promise<CategorisedApprovals> {
  const { data } = await apiClient.get('/approvals/categorised');
  return data;
}

export async function resolveApproval(
  approvalId: string,
  decision: 'approved' | 'rejected',
  feedback?: string,
): Promise<Approval> {
  const body: Record<string, string> = { decision };
  if (feedback) body.feedback = feedback;
  const { data } = await apiClient.post(`/approvals/${approvalId}/resolve`, body);
  return data;
}
