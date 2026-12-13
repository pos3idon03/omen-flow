import apiClient from './client';
import { streamPost } from './sse';
import type { Attachment } from '../types/execution';
import type {
  GoldenScenario,
  AccuracyRun,
  AccuracyRunListItem,
  RunProgressEvent,
} from '../types/simulator';

// ---------------------------------------------------------------------------
// Golden scenarios
// ---------------------------------------------------------------------------

export async function listScenarios(workflowId: string): Promise<GoldenScenario[]> {
  const { data } = await apiClient.get(`/workflows/${workflowId}/scenarios`);
  return data;
}

export async function addScenario(
  workflowId: string,
  payload: {
    input_message: string;
    expected_output: string;
    tags?: string[];
    input_attachments?: Attachment[];
    expected_output_attachments?: Attachment[];
  },
): Promise<GoldenScenario> {
  const { data } = await apiClient.post(`/workflows/${workflowId}/scenarios`, payload);
  return data;
}

export async function updateScenario(
  workflowId: string,
  scenarioId: string,
  payload: { input_message?: string; expected_output?: string; status?: string; tags?: string[] },
): Promise<GoldenScenario> {
  const { data } = await apiClient.put(
    `/workflows/${workflowId}/scenarios/${scenarioId}`,
    payload,
  );
  return data;
}

export async function deleteScenario(
  workflowId: string,
  scenarioId: string,
): Promise<void> {
  await apiClient.delete(`/workflows/${workflowId}/scenarios/${scenarioId}`);
}

// ---------------------------------------------------------------------------
// Accuracy runs
// ---------------------------------------------------------------------------

export async function listAccuracyRuns(workflowId: string): Promise<AccuracyRunListItem[]> {
  const { data } = await apiClient.get(`/workflows/${workflowId}/accuracy/runs`);
  return data;
}

export async function getAccuracyRun(
  workflowId: string,
  runId: string,
): Promise<AccuracyRun> {
  const { data } = await apiClient.get(`/workflows/${workflowId}/accuracy/runs/${runId}`);
  return data;
}

export async function setBaseline(
  workflowId: string,
  runId: string,
): Promise<void> {
  await apiClient.post(`/workflows/${workflowId}/accuracy/runs/${runId}/baseline`);
}

export async function startAccuracyRun(
  workflowId: string,
  onEvent: (event: RunProgressEvent) => void,
  options?: { run_label?: string; scenario_ids?: string[] },
): Promise<void> {
  const body = {
    run_label: options?.run_label ?? null,
    scenario_ids: options?.scenario_ids ?? null,
  };

  return new Promise((resolve, reject) => {
    streamPost(`/workflows/${workflowId}/accuracy/run`, body, onEvent, reject, resolve, 'Accuracy run failed');
  });
}
