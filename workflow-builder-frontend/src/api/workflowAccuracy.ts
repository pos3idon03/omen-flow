import apiClient, { getAuthHeaders } from './client';
import type { Attachment } from '../types/execution';
import type {
  GoldenScenario,
  AccuracyRun,
  AccuracyRunListItem,
  RunProgressEvent,
} from '../types/simulator';

const BASE_URL = import.meta.env.VITE_API_URL || 'http://localhost:8000';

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

  const response = await fetch(`${BASE_URL}/workflows/${workflowId}/accuracy/run`, {
    method: 'POST',
    headers: getAuthHeaders(),
    body: JSON.stringify(body),
  });

  if (!response.ok) {
    throw new Error(`Accuracy run failed: ${response.statusText}`);
  }

  const reader = response.body?.getReader();
  if (!reader) throw new Error('No response body');

  const decoder = new TextDecoder();
  let buffer = '';

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;

    buffer += decoder.decode(value, { stream: true });
    const lines = buffer.split('\n');
    buffer = lines.pop() || '';

    for (const line of lines) {
      const trimmed = line.trim();
      if (trimmed.startsWith('data: ')) {
        try {
          const parsed: RunProgressEvent = JSON.parse(trimmed.slice(6));
          onEvent(parsed);
        } catch {
          // skip unparseable lines
        }
      }
    }
  }
}
