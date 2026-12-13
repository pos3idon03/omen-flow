import type { Attachment } from '../types/execution';
import type { TrajectoryStep } from '../types/evaluation';

const ACTIVE_RUN_STORAGE_KEY = 'chat-active-run';

/** A run that is shown again after a reload. */
export interface PersistedRun {
  conversationId: string;
  runId: string;
  startedAt?: number;
  workflowId?: string;
  message?: string;
  messageRecordId?: string;
  attachments?: Attachment[];
  activeNodeName?: string;
  activeTrajectory?: TrajectoryStep[];
}

/** The runs that were at work, the latest one last. */
export function getPersistedRuns(): PersistedRun[] {
  try {
    const saved = JSON.parse(localStorage.getItem(ACTIVE_RUN_STORAGE_KEY) ?? '[]');
    // Until now one run was kept here, without a list.
    return Array.isArray(saved) ? saved : [saved];
  } catch {
    return [];
  }
}

function persist(runs: PersistedRun[]): void {
  try {
    if (runs.length > 0) localStorage.setItem(ACTIVE_RUN_STORAGE_KEY, JSON.stringify(runs));
    else localStorage.removeItem(ACTIVE_RUN_STORAGE_KEY);
  } catch { /* no-op */ }
}

export function persistActiveRun(run: PersistedRun): void {
  persist([...getPersistedRuns().filter((r) => r.conversationId !== run.conversationId), run]);
}

export function clearActiveRun(runId: string): void {
  persist(getPersistedRuns().filter((r) => r.runId !== runId));
}

/** Forgets the run of this conversation, or all of them. */
export function forgetActiveRuns(conversationId?: string): void {
  persist(conversationId ? getPersistedRuns().filter((r) => r.conversationId !== conversationId) : []);
}

export function updatePersistedRunProgress(runId: string, activeNodeName: string, activeTrajectory: TrajectoryStep[]): void {
  const runs = getPersistedRuns();
  if (!runs.some((r) => r.runId === runId)) return;
  persist(runs.map((r) => (r.runId === runId ? { ...r, activeNodeName, activeTrajectory } : r)));
}
