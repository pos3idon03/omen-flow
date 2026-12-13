import apiClient from './client';
import type { Approval, ApprovalDecision, ApprovalLists } from '../types/approval';

export async function listApprovals(): Promise<ApprovalLists> {
  const { data } = await apiClient.get<ApprovalLists>('/approvals/categorised');
  return data;
}

export async function resolveApproval(
  id: string,
  decision: ApprovalDecision,
  feedback?: string,
): Promise<Approval> {
  const { data } = await apiClient.post<Approval>(`/approvals/${id}/resolve`, { decision, feedback });
  return data;
}
