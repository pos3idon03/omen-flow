import type { Attachment } from '../types/execution';
import type { TrajectoryStep } from '../types/evaluation';

const ACTIVE_RUN_STORAGE_KEY = 'chat-active-run';

/** The run that is shown again after a reload. */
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

export function persistActiveRun(run: PersistedRun): void {
  try {
    localStorage.setItem(ACTIVE_RUN_STORAGE_KEY, JSON.stringify(run));
  } catch { /* no-op */ }
}

export function getPersistedActiveRun(): PersistedRun | null {
  try {
    return JSON.parse(localStorage.getItem(ACTIVE_RUN_STORAGE_KEY) ?? 'null');
  } catch {
    return null;
  }
}

/** Another tab can have started a run in the meantime: that one stays. */
export function clearActiveRun(runId: string): void {
  if (getPersistedActiveRun()?.runId !== runId) return;
  try {
    localStorage.removeItem(ACTIVE_RUN_STORAGE_KEY);
  } catch { /* no-op */ }
}

export function updatePersistedRunProgress(runId: string, activeNodeName: string, activeTrajectory: TrajectoryStep[]): void {
  const run = getPersistedActiveRun();
  if (run?.runId === runId) persistActiveRun({ ...run, activeNodeName, activeTrajectory });
}
