import apiClient from './client';
import type { Approval, ApprovalDecision, ApprovalLists } from '../types/approval';

export async function listApprovals(): Promise<ApprovalLists> {
  const { data } = await apiClient.get<ApprovalLists>('/approvals/categorised');
  return data;
}

export async function resolveApproval(
  approvalId: string,
  decision: ApprovalDecision,
  feedback?: string,
): Promise<Approval> {
  const body: Record<string, string> = { decision };
  if (feedback) body.feedback = feedback;
  const { data } = await apiClient.post(`/approvals/${approvalId}/resolve`, body);
  return data;
}
