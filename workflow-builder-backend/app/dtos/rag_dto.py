"""DTOs for the RAG store API."""

from typing import Any, Optional

from pydantic import BaseModel, Field


class CreateRAGRequest(BaseModel):
    """Create a new RAG store (knowledge base)."""

    name: str = Field(
        ...,
        min_length=1,
        max_length=255,
        description="Human-readable name for the RAG store",
        examples=["Product Knowledge Base"],
    )
    description: str = Field(
        "",
        description="Optional explanation of the store's content and purpose",
        examples=["Contains all product documentation and FAQs"],
    )
    mode: str = Field(
        "graph",
        pattern="^(vector|graph)$",
        description="RAG store mode: 'vector' for simple semantic search, 'graph' for knowledge graph + vector",
        examples=["vector", "graph"],
    )
    config: dict[str, Any] = Field(
        default_factory=dict,
        description=(
            "Store-level configuration. Expected keys: "
            "'chunk_size' (int), 'chunk_overlap' (int), 'embedding_model' (str), "
            "'graph_extraction' (bool), 'extraction_model' (str)"
        ),
    )


class UpdateRAGRequest(BaseModel):
    """Partial update of a RAG store."""

    name: Optional[str] = Field(
        None,
        min_length=1,
        max_length=255,
        description="New store name (omit to keep current)",
    )
    description: Optional[str] = Field(
        None,
        description="New description (omit to keep current)",
    )
    config: Optional[dict[str, Any]] = Field(
        None,
        description=(
            "Replacement store config (merged at top level). "
            "Same keys as CreateRAGRequest.config"
        ),
    )


class RAGDocumentResponse(BaseModel):
    """Metadata for a single document uploaded to a RAG store."""

    id: str = Field(..., description="Document unique identifier")
    rag_store_id: str = Field(..., description="Parent RAG store ID")
    filename: str = Field(
        ...,
        description="Original filename as uploaded",
        examples=["product_manual.pdf"],
    )
    file_type: Optional[str] = Field(
        None,
        description="MIME type or extension of the file",
        examples=["application/pdf", "text/plain"],
    )
    file_size: Optional[int] = Field(
        None,
        description="File size in bytes",
        examples=[204800],
    )
    storage_path: Optional[str] = Field(
        None,
        description="Internal object-storage path (not exposed to end users)",
    )
    status: str = Field(
        "uploaded",
        description="Processing status. Allowed values: 'uploaded', 'processing', 'indexed', 'error'",
        examples=["uploaded", "indexed"],
    )
    chunk_count: int = Field(
        0,
        description="Number of text chunks produced after splitting",
        examples=[42],
    )
    created_at: Optional[str] = Field(
        None,
        description="ISO-8601 UTC timestamp of upload",
    )


class RAGResponse(BaseModel):
    """Full RAG store detail returned by the detail endpoint."""

    id: str = Field(..., description="RAG store unique identifier")
    name: str = Field(..., description="Store display name")
    description: str = Field("", description="Store description")
    mode: str = Field(
        "graph",
        description="RAG store mode: 'vector' or 'graph'",
    )
    status: str = Field(
        "draft",
        description="Overall store status. Allowed values: 'draft', 'indexing', 'ready', 'error'",
        examples=["draft", "ready"],
    )
    config: dict[str, Any] = Field(
        default_factory=dict,
        description="Store-level configuration (chunk_size, embedding_model, graph_extraction, etc.)",
    )
    neo4j_database: Optional[str] = Field(
        None,
        description="Neo4j database name used for graph storage, if graph extraction is enabled",
    )
    document_count: int = Field(0, description="Total documents in the store", examples=[5])
    triple_count: int = Field(0, description="Total knowledge-graph triples extracted", examples=[128])
    error_message: Optional[str] = Field(
        None,
        description="Last error message if status is 'error'",
    )
    documents: list[RAGDocumentResponse] = Field(
        default_factory=list,
        description="List of documents with their processing metadata",
    )
    created_at: Optional[str] = Field(None, description="ISO-8601 UTC creation timestamp")
    updated_at: Optional[str] = Field(None, description="ISO-8601 UTC last-update timestamp")


class RAGListResponse(BaseModel):
    """Lightweight RAG store info for list endpoints."""

    id: str = Field(..., description="RAG store unique identifier")
    name: str = Field(..., description="Store display name")
    description: str = Field("", description="Store description")
    mode: str = Field(
        "graph",
        description="RAG store mode: 'vector' or 'graph'",
    )
    status: str = Field(
        "draft",
        description="Overall store status. Allowed values: 'draft', 'indexing', 'ready', 'error'",
        examples=["ready"],
    )
    document_count: int = Field(0, description="Total documents in the store")
    triple_count: int = Field(0, description="Total knowledge-graph triples extracted")
    created_at: Optional[str] = Field(None, description="ISO-8601 UTC creation timestamp")
    updated_at: Optional[str] = Field(None, description="ISO-8601 UTC last-update timestamp")


class RAGQueryRequest(BaseModel):
    """Query a RAG store for relevant context and an LLM-generated answer."""

    query: str = Field(
        ...,
        min_length=1,
        description="Natural-language question to answer from the knowledge base",
        examples=["What is the return policy for electronics?"],
    )
    top_k: int = Field(
        default=5,
        ge=1,
        le=50,
        description="Maximum number of chunks / results to retrieve per source",
        examples=[5, 10],
    )
    use_graph: bool = Field(
        True,
        description="Include knowledge-graph (Neo4j) context in retrieval",
    )
    use_vector: bool = Field(
        True,
        description="Include vector-similarity context in retrieval",
    )
    use_keyword: Optional[bool] = Field(
        None,
        description="Include BM25 keyword search context (defaults to store config if omitted)",
    )
    use_multi_query: Optional[bool] = Field(
        None,
        description="Expand the query into multiple sub-queries for broader recall (defaults to store config if omitted)",
    )
    use_reranking: Optional[bool] = Field(
        None,
        description="Apply cross-encoder reranking to fused results (defaults to store config if omitted)",
    )


class RAGQueryResponse(BaseModel):
    """Answer and supporting contexts returned by a RAG query."""

    answer: str = Field(
        ...,
        description="LLM-generated answer grounded in the retrieved context",
    )
    graph_context: list[dict[str, Any]] = Field(
        default_factory=list,
        description="Knowledge-graph triples/subgraphs used. Each dict has 'subject', 'predicate', 'object' keys",
    )
    vector_context: list[dict[str, Any]] = Field(
        default_factory=list,
        description="Vector-similarity chunks. Each dict has 'chunk_id', 'text', 'score' keys",
    )
    keyword_context: list[dict[str, Any]] = Field(
        default_factory=list,
        description="BM25 keyword matches. Same shape as vector_context",
    )
    fused_results: list[dict[str, Any]] = Field(
        default_factory=list,
        description="Reciprocal-rank-fused results combining all retrieval sources",
    )
    metadata: dict[str, Any] = Field(
        default_factory=dict,
        description="Query-level metadata: latency_ms, sources_used, reranking_applied, etc.",
    )


class RAGStatusResponse(BaseModel):
    """Lightweight status check for a RAG store."""

    id: str = Field(..., description="RAG store unique identifier")
    status: str = Field(
        ...,
        description="Overall store status. Allowed values: 'draft', 'indexing', 'ready', 'error'",
        examples=["ready"],
    )
    document_count: int = Field(0, description="Total documents in the store")
    triple_count: int = Field(0, description="Total knowledge-graph triples extracted")
    error_message: Optional[str] = Field(
        None,
        description="Last error message if status is 'error'",
    )


class GraphSampleResponse(BaseModel):
    """Sample of the knowledge graph for visualisation."""

    nodes: list[dict[str, Any]] = Field(
        default_factory=list,
        description="Graph nodes. Each dict has 'id', 'label', and optional 'properties'",
    )
    links: list[dict[str, Any]] = Field(
        default_factory=list,
        description="Graph edges. Each dict has 'source', 'target', 'label'",
    )


class EvaluationQuestionItem(BaseModel):
    """A single question/answer pair for RAG evaluation."""

    question: str = Field(
        ...,
        min_length=1,
        description="Question to evaluate",
        examples=["What is the return window for electronics?"],
    )
    expected_answer: str = Field(
        ...,
        min_length=1,
        description="Ground-truth answer the RAG system should approximate",
        examples=["30 days from purchase date"],
    )
    relevant_chunk_ids: list[str] = Field(
        default_factory=list,
        description="Chunk IDs that contain the expected answer (for retrieval recall scoring)",
    )


class EvaluationRequest(BaseModel):
    """Run an evaluation suite against a RAG store."""

    questions: list[EvaluationQuestionItem] = Field(
        ...,
        min_length=1,
        description="List of question/expected_answer/relevant_chunk_ids items",
    )
    evaluator_model: Optional[str] = Field(
        None,
        description="LLM model used to judge answer quality (defaults to system primary LLM)",
        examples=["gpt-4o"],
    )
    run_label: Optional[str] = Field(
        None,
        description="Human-readable label for this evaluation run",
        examples=["post-reindex-v2"],
    )


class EvaluationResponse(BaseModel):
    """Results of a RAG evaluation run."""

    results: list[dict[str, Any]] = Field(
        default_factory=list,
        description=(
            "Per-question results. Each dict has 'question', 'expected_answer', 'actual_answer', "
            "'faithfulness' (0–1), 'answer_relevancy' (0–1), 'context_precision' (0–1)"
        ),
    )
    summary: dict[str, Any] = Field(
        default_factory=dict,
        description=(
            "Aggregate scores. Keys: 'mean_faithfulness', 'mean_answer_relevancy', "
            "'mean_context_precision', 'total_questions'"
        ),
    )
    regression_alerts: list[dict[str, Any]] = Field(
        default_factory=list,
        description="Metrics that regressed vs. baseline. Each dict has 'metric', 'baseline_value', 'current_value', 'delta'",
    )


class CreateGroundTruthRequest(BaseModel):
    """Add a ground-truth question to the evaluation dataset."""

    question: str = Field(
        ...,
        min_length=1,
        description="The question text",
        examples=["How do I reset my password?"],
    )
    expected_answer: str = Field(
        ...,
        min_length=1,
        description="The correct / expected answer",
        examples=["Go to Settings > Security > Reset Password"],
    )
    relevant_chunk_ids: list[str] = Field(
        default_factory=list,
        description="IDs of chunks that contain the answer",
    )
    category: str = Field(
        "general",
        description="Question category for filtering and reporting",
        examples=["general", "billing", "technical"],
    )


class UpdateGroundTruthRequest(BaseModel):
    """Partial update of a ground-truth question."""

    question: Optional[str] = Field(
        None,
        min_length=1,
        description="Updated question text (omit to keep current)",
    )
    expected_answer: Optional[str] = Field(
        None,
        min_length=1,
        description="Updated expected answer (omit to keep current)",
    )
    status: Optional[str] = Field(
        None,
        pattern="^(approved|pending|rejected)$",
        description="Review status. Allowed values: 'approved', 'pending', 'rejected'",
        examples=["approved", "pending", "rejected"],
    )


class GroundTruthQuestionResponse(BaseModel):
    """Full ground-truth question record."""

    id: str = Field(..., description="Question unique identifier")
    rag_store_id: str = Field(..., description="Parent RAG store ID")
    question: str = Field(..., description="The question text")
    expected_answer: str = Field(..., description="The correct / expected answer")
    relevant_chunk_ids: list[str] = Field(
        default_factory=list,
        description="IDs of chunks that contain the answer",
    )
    category: str = Field(
        "general",
        description="Question category for filtering",
        examples=["general", "billing"],
    )
    is_synthetic: bool = Field(
        False,
        description="True if this question was auto-generated by the synthetic data pipeline",
    )
    status: str = Field(
        "approved",
        description="Review status. Allowed values: 'approved', 'pending', 'rejected'",
        examples=["approved"],
    )
    difficulty: str = Field(
        "medium",
        description="Question difficulty. Allowed values: 'single_fact', 'multi_hop', 'ambiguous', 'unanswerable', 'easy', 'medium', 'hard'",
        examples=["medium", "multi_hop"],
    )
    source_chunk_ids: list[str] = Field(
        default_factory=list,
        description="Chunk IDs used to generate this question (synthetic questions only)",
    )
    generation_model: Optional[str] = Field(
        None,
        description="LLM model that generated this question (synthetic questions only)",
        examples=["gpt-4o"],
    )
    created_at: Optional[str] = Field(None, description="ISO-8601 UTC creation timestamp")


class LatestEvaluationResponse(BaseModel):
    """The most recent evaluation run for a RAG store."""

    id: str = Field(..., description="Evaluation run unique identifier")
    rag_store_id: str = Field(..., description="Parent RAG store ID")
    results: list[dict[str, Any]] = Field(
        default_factory=list,
        description="Per-question results (see EvaluationResponse.results for shape)",
    )
    summary: dict[str, Any] = Field(
        default_factory=dict,
        description="Aggregate scores (see EvaluationResponse.summary for keys)",
    )
    regression_alerts: list[dict[str, Any]] = Field(
        default_factory=list,
        description="Metrics that regressed vs. baseline",
    )
    run_label: Optional[str] = Field(
        None,
        description="Human-readable label for this run",
        examples=["post-reindex-v2"],
    )
    is_baseline: bool = Field(
        False,
        description="True if this run is marked as the regression baseline",
    )
    created_at: Optional[str] = Field(None, description="ISO-8601 UTC creation timestamp")


class EvaluationRunListItem(BaseModel):
    """Summary of an evaluation run for list endpoints."""

    id: str = Field(..., description="Evaluation run unique identifier")
    rag_store_id: str = Field(..., description="Parent RAG store ID")
    run_label: Optional[str] = Field(
        None,
        description="Human-readable label for this run",
    )
    is_baseline: bool = Field(
        False,
        description="True if this run is the regression baseline",
    )
    summary: dict[str, Any] = Field(
        default_factory=dict,
        description="Aggregate scores (mean_faithfulness, mean_answer_relevancy, etc.)",
    )
    created_at: Optional[str] = Field(None, description="ISO-8601 UTC creation timestamp")


class SyntheticGenRequest(BaseModel):
    """Generate synthetic evaluation questions from indexed chunks."""

    count: int = Field(
        default=10,
        ge=1,
        le=100,
        description="Number of synthetic questions to generate",
        examples=[10, 25],
    )
    difficulty_mix: dict[str, float] = Field(
        default_factory=lambda: {
            "single_fact": 0.4,
            "multi_hop": 0.3,
            "unanswerable": 0.1,
            "ambiguous": 0.2,
        },
        description=(
            "Proportion of each difficulty type. Keys: 'single_fact', 'multi_hop', "
            "'unanswerable', 'ambiguous'. Values are floats that should sum to 1.0"
        ),
    )
    llm_model: Optional[str] = Field(
        None,
        description="LLM model used for question generation (defaults to system primary)",
        examples=["gpt-4o"],
    )
    validator_model: Optional[str] = Field(
        None,
        description="LLM model used to validate generated questions (defaults to system secondary)",
        examples=["gpt-4o-mini"],
    )
    auto_approve: bool = Field(
        False,
        description="If true, generated questions are auto-approved; otherwise they start as 'pending'",
    )


class SyntheticGenResponse(BaseModel):
    """Result of a synthetic question generation run."""

    generated: int = Field(0, description="Total questions generated before validation", examples=[25])
    accepted: int = Field(0, description="Questions that passed validation", examples=[20])
    rejected: int = Field(0, description="Questions that failed validation", examples=[5])
    items: list[GroundTruthQuestionResponse] = Field(
        default_factory=list,
        description="The accepted ground-truth questions",
    )


class ExtractionStatusResponse(BaseModel):
    """Status of a RAG extraction job."""

    status: str = Field(
        ...,
        description="Extraction status: started, already_running, or cancel_requested",
        examples=["started"],
    )
    job_id: str | None = Field(
        default=None,
        description="Queue job ID when status is 'started'",
        examples=["job_abc123"],
    )


class BaselineResponse(BaseModel):
    """Acknowledgement of baseline update."""

    status: str = Field(
        default="ok",
        description="Always 'ok' on success",
        examples=["ok"],
    )


class RegressionAlert(BaseModel):
    """A single metric regression detected between the current run and the baseline."""

    metric: str = Field(
        ...,
        description="Name of the regressed metric",
        examples=["mean_faithfulness", "mean_context_precision"],
    )
    baseline_value: float = Field(
        ...,
        description="Metric value from the baseline run (0–1 scale)",
        examples=[0.85],
    )
    current_value: float = Field(
        ...,
        description="Metric value from the current run (0–1 scale)",
        examples=[0.72],
    )
    delta: float = Field(
        ...,
        description="Difference (current − baseline); negative means regression",
        examples=[-0.13],
    )
