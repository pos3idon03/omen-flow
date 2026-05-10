import apiClient from './client';
import type { AgentEvaluation } from '../types/evaluation';

interface RawEvaluation {
  thread_id: string;
  trace_id: string | null;
  overall_score: number | null;
  dimensions: { name: string; score: number; explanation: string }[];
  path_taken: string[];
  status: 'pending' | 'completed' | 'failed';
}

function toAgentEvaluation(raw: RawEvaluation): AgentEvaluation {
  return {
    threadId: raw.thread_id,
    traceId: raw.trace_id,
    overallScore: raw.overall_score,
    dimensions: raw.dimensions,
    pathTaken: raw.path_taken,
    status: raw.status,
  };
}

export async function fetchEvaluation(threadId: string): Promise<AgentEvaluation> {
  const { data } = await apiClient.get<RawEvaluation>(`/evaluations/${threadId}`);
  return toAgentEvaluation(data);
}

export async function pollEvaluation(
  threadId: string,
  maxAttempts = 6,
  intervalMs = 2000,
): Promise<AgentEvaluation | null> {
  for (let i = 0; i < maxAttempts; i++) {
    try {
      const evaluation = await fetchEvaluation(threadId);
      if (evaluation.status !== 'pending') {
        return evaluation;
      }
    } catch {
      if (i === maxAttempts - 1) return null;
    }
    await new Promise((r) => setTimeout(r, intervalMs * Math.min(2 ** i, 4)));
  }
  return null;
}
