import apiClient from './client';
import type {
  RAGStore,
  RAGStoreDetail,
  RAGDocument,
  RAGStatus,
  GraphSample,
  RAGQueryResult,
  EvaluationResult,
  EvaluationRun,
  GroundTruthQuestion,
  SyntheticGenRequest,
  SyntheticGenResponse,
} from '../types/rag';

export async function listRAGStores(
  opts?: { include_thread_scoped?: boolean },
): Promise<RAGStore[]> {
  const params: Record<string, string> = {};
  if (opts?.include_thread_scoped) {
    params.include_thread_scoped = 'true';
  }
  const { data } = await apiClient.get('/rag', { params });
  return data;
}

export async function createRAGStore(req: {
  name: string;
  description: string;
  mode?: 'vector' | 'graph';
  config: Record<string, unknown>;
}): Promise<RAGStoreDetail> {
  const { data } = await apiClient.post('/rag', req);
  return data;
}

export async function getRAGStore(id: string): Promise<RAGStoreDetail> {
  const { data } = await apiClient.get(`/rag/${id}`);
  return data;
}

export async function updateRAGStore(
  id: string,
  req: { name?: string; description?: string; config?: Record<string, unknown> },
): Promise<RAGStoreDetail> {
  const { data } = await apiClient.put(`/rag/${id}`, req);
  return data;
}

export async function deleteRAGStore(id: string): Promise<void> {
  await apiClient.delete(`/rag/${id}`);
}

export async function uploadDocument(
  storeId: string,
  file: File,
): Promise<RAGDocument> {
  const formData = new FormData();
  formData.append('file', file);
  const { data } = await apiClient.post(`/rag/${storeId}/documents`, formData, {
    headers: { 'Content-Type': 'multipart/form-data' },
  });
  return data;
}

export async function deleteDocument(
  storeId: string,
  docId: string,
): Promise<void> {
  await apiClient.delete(`/rag/${storeId}/documents/${docId}`);
}

export async function triggerExtraction(
  storeId: string,
): Promise<{ status: string }> {
  const { data } = await apiClient.post(`/rag/${storeId}/extract`);
  return data;
}

export async function cancelExtraction(
  storeId: string,
): Promise<{ status: string }> {
  const { data } = await apiClient.post(`/rag/${storeId}/extract/cancel`);
  return data;
}

export async function getRAGStatus(storeId: string): Promise<RAGStatus> {
  const { data } = await apiClient.get(`/rag/${storeId}/status`);
  return data;
}

export async function queryRAG(
  storeId: string,
  req: { query: string; top_k?: number; use_graph?: boolean; use_vector?: boolean },
): Promise<RAGQueryResult> {
  const { data } = await apiClient.post(`/rag/${storeId}/query`, req);
  return data;
}

export async function getGraphSample(storeId: string): Promise<GraphSample> {
  const { data } = await apiClient.get(`/rag/${storeId}/graph-sample`);
  return data;
}

export function getExtractionProgressUrl(storeId: string): string {
  const base = import.meta.env.VITE_API_URL || 'http://localhost:8000';
  return `${base}/rag/${storeId}/progress`;
}

// ---------------------------------------------------------------------------
// Evaluation
// ---------------------------------------------------------------------------

export async function evaluateRAG(
  storeId: string,
  questions: { question: string; expected_answer: string; relevant_chunk_ids?: string[] }[],
  opts?: { evaluator_model?: string; run_label?: string },
): Promise<EvaluationResult> {
  const { data } = await apiClient.post(`/rag/${storeId}/evaluate`, {
    questions,
    ...opts,
  });
  return data;
}

export async function getLatestEvaluation(storeId: string): Promise<EvaluationResult | null> {
  const { data } = await apiClient.get(`/rag/${storeId}/evaluate/latest`);
  return data;
}

export async function listEvaluationHistory(
  storeId: string,
  opts?: { limit?: number; offset?: number },
): Promise<EvaluationRun[]> {
  const params = new URLSearchParams();
  if (opts?.limit) params.set('limit', String(opts.limit));
  if (opts?.offset) params.set('offset', String(opts.offset));
  const { data } = await apiClient.get(
    `/rag/${storeId}/evaluate/history?${params.toString()}`,
  );
  return data;
}

export async function getEvaluationRun(
  storeId: string,
  runId: string,
): Promise<EvaluationResult> {
  const { data } = await apiClient.get(`/rag/${storeId}/evaluate/${runId}`);
  return data;
}

export async function setEvaluationBaseline(
  storeId: string,
  runId: string,
): Promise<void> {
  await apiClient.post(`/rag/${storeId}/evaluate/${runId}/baseline`);
}

export async function deleteEvaluationRun(
  storeId: string,
  runId: string,
): Promise<void> {
  await apiClient.delete(`/rag/${storeId}/evaluate/${runId}`);
}

// ---------------------------------------------------------------------------
// Ground truth
// ---------------------------------------------------------------------------

export async function listGroundTruth(
  storeId: string,
  status?: string,
): Promise<GroundTruthQuestion[]> {
  const params = status ? `?status=${status}` : '';
  const { data } = await apiClient.get(`/rag/${storeId}/ground-truth${params}`);
  return data;
}

export async function addGroundTruth(
  storeId: string,
  question: string,
  expectedAnswer: string,
  opts?: { relevant_chunk_ids?: string[]; category?: string },
): Promise<GroundTruthQuestion> {
  const { data } = await apiClient.post(`/rag/${storeId}/ground-truth`, {
    question,
    expected_answer: expectedAnswer,
    ...opts,
  });
  return data;
}

export async function updateGroundTruth(
  storeId: string,
  questionId: string,
  update: { question?: string; expected_answer?: string; status?: string },
): Promise<GroundTruthQuestion> {
  const { data } = await apiClient.patch(
    `/rag/${storeId}/ground-truth/${questionId}`,
    update,
  );
  return data;
}

export async function deleteGroundTruth(storeId: string, questionId: string): Promise<void> {
  await apiClient.delete(`/rag/${storeId}/ground-truth/${questionId}`);
}

// ---------------------------------------------------------------------------
// Synthetic ground-truth generation
// ---------------------------------------------------------------------------

export async function generateSyntheticGroundTruth(
  storeId: string,
  request: SyntheticGenRequest,
): Promise<SyntheticGenResponse> {
  const { data } = await apiClient.post(
    `/rag/${storeId}/ground-truth/generate`,
    request,
  );
  return data;
}
