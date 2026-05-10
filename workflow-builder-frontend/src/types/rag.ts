export type RAGStoreMode = 'vector' | 'graph';

export interface RAGStore {
  id: string;
  name: string;
  description: string;
  mode: RAGStoreMode;
  status: string;
  document_count: number;
  triple_count: number;
  created_at: string | null;
  updated_at: string | null;
}

export interface RAGDocument {
  id: string;
  rag_store_id: string;
  filename: string;
  file_type: string | null;
  file_size: number | null;
  storage_path: string | null;
  status: string;
  chunk_count: number;
  created_at: string | null;
}

export interface RAGStoreConfig {
  chunking: {
    strategy: string;
    chunk_size: number;
    chunk_overlap: number;
    semantic_threshold: number;
  };
  ontology: {
    entity_types: string[];
    relationship_types: string[];
    custom_schema: Record<string, unknown>;
  };
  preprocessing: {
    clean_whitespace: boolean;
    remove_stop_words: boolean;
    ocr_images: boolean;
  };
  extraction_llm_model: string;
  embedding_model: string;
  evaluator_llm_model?: string | null;
  synthetic_llm_model?: string | null;
  /** @deprecated Use extraction_llm_model instead */
  llm_model?: string;
  /** @deprecated Use evaluator_llm_model instead */
  evaluator_model?: string;
  retrieval: {
    use_keyword_search: boolean;
    use_multi_query: boolean;
    multi_query_count: number;
    multi_query_llm_model?: string | null;
    use_reranking: boolean;
    rerank_llm_model?: string | null;
    rrf_constant: number;
  };
}

export interface RAGStoreDetail extends RAGStore {
  config: RAGStoreConfig;
  neo4j_database: string | null;
  error_message: string | null;
  documents: RAGDocument[];
}

export interface RAGStatus {
  id: string;
  status: string;
  document_count: number;
  triple_count: number;
  error_message: string | null;
}

export interface GraphSample {
  nodes: { id: string; label: string; type: string }[];
  links: { source: string; target: string; label: string }[];
}

export interface RAGQueryResult {
  answer: string;
  graph_context: Record<string, unknown>[];
  vector_context: Record<string, unknown>[];
  metadata: Record<string, unknown>;
}

export interface GroundTruthQuestion {
  id: string;
  rag_store_id: string;
  question: string;
  expected_answer: string;
  relevant_chunk_ids: string[];
  category: string;
  is_synthetic: boolean;
  status: string;
  difficulty: string;
  source_chunk_ids: string[];
  generation_model: string | null;
  created_at: string | null;
}

export interface RetrievedChunkArtifact {
  id: string;
  chunk_text_preview: string;
  rank: number;
  rrf_score: number | null;
  rerank_score: number | null;
  source_type: string | null;
}

export interface RetrievalMetrics {
  recall_at_k: number;
  mrr: number;
  ndcg_at_k: number;
}

export interface EvaluationResultItem {
  question: string;
  expected_answer: string;
  graph_rag: {
    answer: string;
    faithfulness: number;
    latency_s: number;
    tokens: number;
    retrieved_chunks: RetrievedChunkArtifact[];
    retrieval_metrics: RetrievalMetrics | null;
    citation_precision?: number;
    citation_recall?: number;
    cited_chunk_ids?: string[];
  };
  vector_rag: {
    answer: string;
    faithfulness: number;
    latency_s: number;
    tokens: number;
    retrieved_chunks: RetrievedChunkArtifact[];
    retrieval_metrics: RetrievalMetrics | null;
    citation_precision?: number;
    citation_recall?: number;
    cited_chunk_ids?: string[];
  };
}

export interface RegressionAlert {
  metric: string;
  baseline_value: number;
  current_value: number;
  delta: number;
}

export interface EvaluationSummary {
  total_questions: number;
  avg_graph_faithfulness: number;
  avg_vector_faithfulness: number;
  total_graph_latency_s: number;
  total_vector_latency_s: number;
  total_graph_tokens: number;
  total_vector_tokens: number;
  avg_graph_recall?: number;
  avg_graph_mrr?: number;
  avg_graph_ndcg?: number;
  avg_vector_recall?: number;
  avg_vector_mrr?: number;
  avg_vector_ndcg?: number;
}

export interface EvaluationResult {
  results: EvaluationResultItem[];
  summary: EvaluationSummary;
  regression_alerts?: RegressionAlert[];
}

export interface EvaluationRun {
  id: string;
  rag_store_id: string;
  run_label: string | null;
  is_baseline: boolean;
  summary: EvaluationSummary;
  created_at: string | null;
}

export interface SyntheticGenRequest {
  count: number;
  difficulty_mix: Record<string, number>;
  llm_model?: string;
  validator_model?: string;
  auto_approve: boolean;
}

export interface SyntheticGenResponse {
  generated: number;
  accepted: number;
  rejected: number;
  items: GroundTruthQuestion[];
}

// ---------------------------------------------------------------------------
// SSE extraction progress events (from GET /rag/{id}/progress)
// ---------------------------------------------------------------------------

export type DocumentStage =
  | 'downloading'
  | 'extracting_text'
  | 'chunking'
  | 'embedding'
  | 'indexed'
  | 'error';

export interface DocumentProgressEvent {
  type: 'document_progress';
  stage: DocumentStage;
  document_index: number;
  document_total: number;
  document_name: string;
  chunk_count?: number;
  embeddings_stored?: number;
  elapsed_ms?: number;
  overall_elapsed_ms?: number;
  eta_remaining_docs_ms?: number;
  error_message?: string;
  timestamp: number;
}

export type ExtractionStage =
  | 'started'
  | 'graph_building'
  | 'completed'
  | 'cancelled'
  | 'error';

export interface ExtractionStatusEvent {
  type: 'extraction_status';
  stage: ExtractionStage;
  document_total?: number;
  total_chunks?: number;
  total_chars?: number;
  processed_documents?: number;
  triple_count?: number;
  elapsed_ms?: number;
  error_message?: string;
  timestamp: number;
}

export interface GraphProgressEvent {
  type: 'graph_progress';
  stage: 'graph_building';
  batch_index: number;
  batch_total: number;
  triple_count: number;
  new_triples: number;
  elapsed_ms: number;
  eta_ms: number;
  percent: number;
  timestamp: number;
}

export type ExtractionProgressEvent =
  | DocumentProgressEvent
  | ExtractionStatusEvent
  | GraphProgressEvent;
