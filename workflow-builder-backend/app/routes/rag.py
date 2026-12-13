"""RAG store management endpoints."""

import json
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, UploadFile, File
from fastapi.responses import StreamingResponse

from app.dal import neo4j_dal, evaluation_dal
from app.dal.neo4j_dal import get_database_name
from app.dtos.rag_dto import (
    BaselineResponse,
    CreateRAGRequest,
    UpdateRAGRequest,
    RAGResponse,
    RAGListResponse,
    RAGDocumentResponse,
    RAGQueryRequest,
    RAGQueryResponse,
    RAGStatusResponse,
    GraphSampleResponse,
    ExtractionStatusResponse,
    EvaluationRequest,
    EvaluationResponse,
    CreateGroundTruthRequest,
    UpdateGroundTruthRequest,
    GroundTruthQuestionResponse,
    LatestEvaluationResponse,
    EvaluationRunListItem,
    SyntheticGenRequest,
    SyntheticGenResponse,
)
from app.features.auth.context import AuthContext
from app.features.auth.dependencies import get_auth_context, require_builder_dep
from app.features.rag import rag_manager
from app.features.rag.model_resolver import resolve_rag_embedding_model, resolve_rag_llm_model
from app.features.rag.rag_query import hybrid_search
from app.features.rag.rag_evaluator import evaluate_rag
from app.routes.owned import own_store
from app.routes.refusal import Refusal
from app.utils.errors import WorkflowBuilderError
from app.utils.logger import get_logger

logger = get_logger(__name__)
Caller = Annotated[AuthContext, Depends(get_auth_context)]
router = APIRouter()

# Knowledge bases are used by everybody's agents, so only a Builder changes them.
_BUILDER = [Depends(require_builder_dep)]
_OF_STORE = [Depends(own_store)]  # on every route with a ``store_id``
_BUILDER_OF_STORE = _BUILDER + _OF_STORE
_BAD_CONFIG = "The configuration of the knowledge base is not valid."


@router.post("", response_model=RAGResponse, status_code=201, dependencies=_BUILDER)
async def create_rag(request: CreateRAGRequest):
    """Create a new RAG store."""
    try:
        store = await rag_manager.create_store(
            request.name, request.description, request.config,
            mode=request.mode,
        )
        return _to_response(store)
    except ValueError:
        raise HTTPException(status_code=422, detail=_BAD_CONFIG)
    except Exception as e:
        logger.error("Failed to create RAG store: %s", type(e).__name__)
        raise HTTPException(status_code=500, detail="The knowledge base could not be created.")


@router.get("", response_model=list[RAGListResponse])
async def list_rags(
    ctx: Caller,
    include_thread_scoped: bool = Query(default=False),
):
    """List RAG stores.

    By default thread-scoped stores created by document ingestion are
    excluded.  Pass ``include_thread_scoped=true`` to include those of the
    caller's own conversations, or all of them for an administrator.
    """
    stores = await rag_manager.list_stores(
        ctx, include_thread_scoped=include_thread_scoped,
    )
    return [_to_list_response(s) for s in stores]


@router.get("/{store_id}", response_model=RAGResponse, dependencies=_OF_STORE)
async def get_rag(store_id: str):
    """Return a RAG store with its documents."""
    store = await rag_manager.get_store(store_id)
    if not store:
        raise HTTPException(status_code=404, detail="RAG store not found")
    return _to_response(store)


@router.put("/{store_id}", response_model=RAGResponse, dependencies=_BUILDER_OF_STORE)
async def update_rag(store_id: str, request: UpdateRAGRequest):
    """Update a RAG store's name, description, or configuration."""
    data = request.model_dump(exclude_none=True)
    try:
        store = await rag_manager.update_store(store_id, data)
    except ValueError:
        raise HTTPException(status_code=422, detail=_BAD_CONFIG)
    if not store:
        raise HTTPException(status_code=404, detail="RAG store not found")
    full = await rag_manager.get_store(store_id)
    return _to_response(full or store)


@router.delete("/{store_id}", status_code=204, dependencies=_BUILDER_OF_STORE)
async def delete_rag(store_id: str):
    """Delete a RAG store and its documents."""
    deleted = await rag_manager.delete_store(store_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="RAG store not found")


@router.post("/{store_id}/documents", response_model=RAGDocumentResponse, dependencies=_BUILDER_OF_STORE)
async def upload_document(store_id: str, file: UploadFile = File(...)):
    """Upload a document to a RAG store for indexing."""
    try:
        file_bytes = await file.read()
        doc = await rag_manager.upload_document(
            store_id,
            file_bytes,
            file.filename or "unknown",
            file.content_type or "application/octet-stream",
        )
        return _to_doc_response(doc)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except WorkflowBuilderError as e:
        raise Refusal(e)
    except Exception as e:
        logger.error("Document upload failed: %s", type(e).__name__)
        raise HTTPException(status_code=500, detail="The document could not be stored.")


@router.delete("/{store_id}/documents/{doc_id}", status_code=204, dependencies=_BUILDER_OF_STORE)
async def delete_document(store_id: str, doc_id: str):
    """Delete a document from a RAG store."""
    deleted = await rag_manager.delete_document(store_id, doc_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Document not found")


@router.post("/{store_id}/extract", response_model=ExtractionStatusResponse, dependencies=_BUILDER_OF_STORE)
async def trigger_extraction(store_id: str):
    """Start document extraction for a RAG store."""
    try:
        result = await rag_manager.trigger_extraction(store_id)
        return ExtractionStatusResponse(**result)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error("Extraction trigger failed: %s", type(e).__name__)
        raise HTTPException(status_code=500, detail="The extraction could not be started.")


@router.post("/{store_id}/extract/cancel", response_model=ExtractionStatusResponse, dependencies=_BUILDER_OF_STORE)
async def cancel_extraction(store_id: str):
    """Cancel an in-progress extraction job."""
    try:
        result = await rag_manager.cancel_extraction(store_id)
        return ExtractionStatusResponse(**result)
    except Exception as e:
        logger.error("Extraction cancel failed: %s", type(e).__name__)
        raise HTTPException(status_code=500, detail="The extraction could not be stopped.")


@router.get("/{store_id}/status", response_model=RAGStatusResponse, dependencies=_OF_STORE)
async def get_status(store_id: str):
    """Return the current processing status of a RAG store."""
    status = await rag_manager.get_status(store_id)
    if not status:
        raise HTTPException(status_code=404, detail="RAG store not found")
    return status


@router.get("/{store_id}/progress", dependencies=_OF_STORE)
async def stream_extraction_progress(store_id: str, request: Request):
    """SSE endpoint streaming granular extraction progress events.

    Supports reconnection via the standard ``Last-Event-ID`` header.
    """
    from app.features.rag.rag_event_stream import (
        subscribe_events,
        KEEPALIVE_EVENT_TYPE,
    )

    store = await rag_manager.get_store(store_id)
    if not store:
        raise HTTPException(status_code=404, detail="RAG store not found")

    last_event_id = request.headers.get("Last-Event-ID", "0")

    async def event_generator():
        async for entry_id, event in subscribe_events(store_id, last_event_id):
            if await request.is_disconnected():
                break
            if event.get("type") == KEEPALIVE_EVENT_TYPE:
                yield ": keepalive\n\n"
                continue
            yield f"id: {entry_id}\ndata: {json.dumps(event, default=str)}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive"},
    )


@router.post("/{store_id}/query", response_model=RAGQueryResponse, dependencies=_OF_STORE)
async def query_rag(store_id: str, request: RAGQueryRequest):
    """Query a RAG store using vector, graph, and keyword retrieval."""
    store = await rag_manager.get_store(store_id)
    if not store:
        raise HTTPException(status_code=404, detail="RAG store not found")

    store_mode = store.get("mode", "graph")
    neo4j_db = get_database_name()
    config = store.get("config", {}) if isinstance(store.get("config"), dict) else {}

    embedding_model = await resolve_rag_embedding_model(config.get("embedding_model"))
    extraction_llm = await resolve_rag_llm_model(config.get("extraction_llm_model") or config.get("llm_model"))

    use_graph = request.use_graph if store_mode == "graph" else False

    retrieval_cfg = config.get("retrieval", {}) if isinstance(config, dict) else {}
    use_keyword = (
        request.use_keyword if request.use_keyword is not None
        else retrieval_cfg.get("use_keyword_search", False)
    )
    use_multi_query = (
        request.use_multi_query if request.use_multi_query is not None
        else retrieval_cfg.get("use_multi_query", False)
    )
    use_reranking = (
        request.use_reranking if request.use_reranking is not None
        else retrieval_cfg.get("use_reranking", False)
    )
    multi_query_llm = retrieval_cfg.get("multi_query_llm_model")
    rerank_llm = retrieval_cfg.get("rerank_llm_model") or retrieval_cfg.get("rerank_model")
    rrf_constant = retrieval_cfg.get("rrf_constant", 60)
    multi_query_count = retrieval_cfg.get("multi_query_count", 3)

    result = await hybrid_search(
        store_id,
        request.query,
        database=neo4j_db,
        top_k=request.top_k,
        use_graph=use_graph,
        use_vector=request.use_vector,
        embedding_model=embedding_model,
        use_keyword=use_keyword,
        use_multi_query=use_multi_query,
        multi_query_count=multi_query_count,
        multi_query_llm_model=multi_query_llm,
        use_reranking=use_reranking,
        rerank_llm_model=rerank_llm,
        rrf_constant=rrf_constant,
        llm_model=extraction_llm,
    )

    return RAGQueryResponse(
        answer=result.get("context_text", ""),
        graph_context=result.get("graph_context", []),
        vector_context=result.get("vector_context", []),
        keyword_context=result.get("keyword_context", []),
        fused_results=result.get("fused_results", []),
        metadata=result.get("metadata", {}),
    )


@router.get("/{store_id}/graph-sample", response_model=GraphSampleResponse, dependencies=_OF_STORE)
async def get_graph_sample(store_id: str):
    """Return a sample of knowledge graph nodes and links."""
    store = await rag_manager.get_store(store_id)
    if not store:
        raise HTTPException(status_code=404, detail="RAG store not found")

    neo4j_db = get_database_name()
    try:
        sample = await neo4j_dal.get_graph_sample(
            database=neo4j_db, store_id=store_id,
        )
        return GraphSampleResponse(**sample)
    except Exception as e:
        logger.error("Failed to get graph sample: %s", type(e).__name__)
        return GraphSampleResponse(nodes=[], links=[])


@router.post("/{store_id}/evaluate", response_model=EvaluationResponse, dependencies=_BUILDER_OF_STORE)
async def evaluate(store_id: str, request: EvaluationRequest):
    """Run evaluation against ground-truth questions."""
    store = await rag_manager.get_store(store_id)
    if not store:
        raise HTTPException(status_code=404, detail="RAG store not found")

    neo4j_db = get_database_name()
    config = store.get("config", {}) if isinstance(store.get("config"), dict) else {}

    extraction_llm = config.get("extraction_llm_model") or config.get("llm_model")
    eval_embedding_model = await resolve_rag_embedding_model(config.get("embedding_model"))
    evaluator_model = (
        request.evaluator_model
        or config.get("evaluator_llm_model")
        or config.get("evaluator_model")
    )

    retrieval_cfg = config.get("retrieval", {}) if isinstance(config, dict) else {}
    use_keyword = retrieval_cfg.get("use_keyword_search", False)
    use_multi_query = retrieval_cfg.get("use_multi_query", False)
    multi_query_count = retrieval_cfg.get("multi_query_count", 3)
    multi_query_llm = retrieval_cfg.get("multi_query_llm_model")
    use_reranking = retrieval_cfg.get("use_reranking", False)
    rerank_llm = retrieval_cfg.get("rerank_llm_model") or retrieval_cfg.get("rerank_model")
    rrf_constant = retrieval_cfg.get("rrf_constant", 60)

    try:
        result = await evaluate_rag(
            store_id,
            [q.model_dump() for q in request.questions],
            database=neo4j_db,
            llm_model=extraction_llm,
            evaluator_model=evaluator_model,
            embedding_model=eval_embedding_model,
            use_keyword=use_keyword,
            use_multi_query=use_multi_query,
            multi_query_count=multi_query_count,
            multi_query_llm_model=multi_query_llm,
            use_reranking=use_reranking,
            rerank_llm_model=rerank_llm,
            rrf_constant=rrf_constant,
        )

        from app.features.rag.regression_detector import detect_regressions
        baseline = await evaluation_dal.get_baseline(store_id)
        regression_alerts = detect_regressions(
            result["summary"],
            baseline.get("summary", {}) if baseline else None,
        )

        save_data: dict = {
            "results": result["results"],
            "summary": result["summary"],
            "regression_alerts": regression_alerts,
        }
        if request.run_label:
            save_data["run_label"] = request.run_label

        config_snapshot = {
            "llm_model": extraction_llm,
            "evaluator_model": evaluator_model,
            "embedding_model": eval_embedding_model,
            "use_keyword": use_keyword,
            "use_multi_query": use_multi_query,
            "use_reranking": use_reranking,
        }
        save_data["config_snapshot"] = config_snapshot

        await evaluation_dal.save_evaluation_result(store_id, save_data)

        return EvaluationResponse(
            results=result["results"],
            summary=result["summary"],
            regression_alerts=regression_alerts,
        )
    except Exception as e:
        logger.error("Evaluation failed: %s", type(e).__name__)
        raise HTTPException(status_code=500, detail="The evaluation could not be finished.")


# ---------------------------------------------------------------------------
# Evaluation history & baseline
# ---------------------------------------------------------------------------

@router.get(
    "/{store_id}/evaluate/history",
    response_model=list[EvaluationRunListItem],
    dependencies=_OF_STORE,
)
async def list_evaluation_history(
    store_id: str,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
):
    """List past evaluation runs for a RAG store."""
    store = await rag_manager.get_store(store_id)
    if not store:
        raise HTTPException(status_code=404, detail="RAG store not found")
    rows = await evaluation_dal.list_evaluation_runs(
        store_id, limit=limit, offset=offset,
    )
    return [
        EvaluationRunListItem(
            id=str(r["id"]),
            rag_store_id=str(r["rag_store_id"]),
            run_label=r.get("run_label"),
            is_baseline=r.get("is_baseline", False),
            summary=r.get("summary", {}),
            created_at=str(r["created_at"]) if r.get("created_at") else None,
        )
        for r in rows
    ]


@router.get("/{store_id}/evaluate/latest", response_model=LatestEvaluationResponse | None, dependencies=_OF_STORE)
async def get_latest_evaluation(store_id: str):
    """Return the most recent evaluation run for a store."""
    store = await rag_manager.get_store(store_id)
    if not store:
        raise HTTPException(status_code=404, detail="RAG store not found")
    row = await evaluation_dal.get_latest_evaluation(store_id)
    if not row:
        return None
    return _to_eval_response(row)


@router.get("/{store_id}/evaluate/{run_id}", response_model=LatestEvaluationResponse, dependencies=_OF_STORE)
async def get_evaluation_run(store_id: str, run_id: str):
    """Return a specific evaluation run by ID."""
    row = await evaluation_dal.get_evaluation_run(run_id)
    if not row or str(row.get("rag_store_id")) != store_id:
        raise HTTPException(status_code=404, detail="Evaluation run not found")
    return _to_eval_response(row)


@router.post("/{store_id}/evaluate/{run_id}/baseline", response_model=BaselineResponse, dependencies=_BUILDER_OF_STORE)
async def set_evaluation_baseline(store_id: str, run_id: str):
    """Mark an evaluation run as the regression baseline."""
    row = await evaluation_dal.get_evaluation_run(run_id)
    if not row or str(row.get("rag_store_id")) != store_id:
        raise HTTPException(status_code=404, detail="Evaluation run not found")
    success = await evaluation_dal.set_baseline(run_id, store_id)
    if not success:
        raise HTTPException(status_code=500, detail="Failed to set baseline")
    return BaselineResponse(status="ok")


@router.delete("/{store_id}/evaluate/{run_id}", status_code=204, dependencies=_BUILDER_OF_STORE)
async def delete_evaluation_run(store_id: str, run_id: str):
    """Delete an evaluation run."""
    row = await evaluation_dal.get_evaluation_run(run_id)
    if not row or str(row.get("rag_store_id")) != store_id:
        raise HTTPException(status_code=404, detail="Evaluation run not found")
    await evaluation_dal.delete_evaluation_run(run_id)


# ---------------------------------------------------------------------------
# Ground truth CRUD
# ---------------------------------------------------------------------------

@router.get(
    "/{store_id}/ground-truth",
    response_model=list[GroundTruthQuestionResponse],
    dependencies=_OF_STORE,
)
async def list_ground_truth(
    store_id: str,
    status: Optional[str] = Query(default=None),
):
    """List ground-truth questions for a RAG store."""
    store = await rag_manager.get_store(store_id)
    if not store:
        raise HTTPException(status_code=404, detail="RAG store not found")
    rows = await evaluation_dal.list_questions(store_id, status=status)
    return [_to_gt_response(r) for r in rows]


@router.post(
    "/{store_id}/ground-truth",
    response_model=GroundTruthQuestionResponse,
    status_code=201,
    dependencies=_BUILDER_OF_STORE,
)
async def add_ground_truth(store_id: str, request: CreateGroundTruthRequest):
    """Add a ground-truth question and expected answer."""
    store = await rag_manager.get_store(store_id)
    if not store:
        raise HTTPException(status_code=404, detail="RAG store not found")
    row = await evaluation_dal.create_question({
        "rag_store_id": store_id,
        "question": request.question,
        "expected_answer": request.expected_answer,
        "relevant_chunk_ids": request.relevant_chunk_ids,
        "category": request.category,
    })
    return _to_gt_response(row)


@router.patch(
    "/{store_id}/ground-truth/{question_id}",
    response_model=GroundTruthQuestionResponse,
    dependencies=_BUILDER_OF_STORE,
)
async def update_ground_truth(
    store_id: str,
    question_id: str,
    request: UpdateGroundTruthRequest,
):
    """Update a ground-truth question."""
    data = request.model_dump(exclude_none=True)
    if not data:
        raise HTTPException(status_code=400, detail="No fields to update")
    row = await evaluation_dal.update_question(store_id, question_id, data)
    if not row:
        raise HTTPException(status_code=404, detail="Question not found")
    return _to_gt_response(row)


@router.delete("/{store_id}/ground-truth/{question_id}", status_code=204, dependencies=_BUILDER_OF_STORE)
async def delete_ground_truth(store_id: str, question_id: str):
    """Delete a ground-truth question."""
    deleted = await evaluation_dal.delete_question(store_id, question_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Question not found")


# ---------------------------------------------------------------------------
# Synthetic ground-truth generation
# ---------------------------------------------------------------------------

@router.post(
    "/{store_id}/ground-truth/generate",
    response_model=SyntheticGenResponse,
    dependencies=_BUILDER_OF_STORE,
)
async def generate_synthetic_ground_truth(
    store_id: str,
    request: SyntheticGenRequest,
):
    """Generate synthetic evaluation questions from indexed content."""
    store = await rag_manager.get_store(store_id)
    if not store:
        raise HTTPException(status_code=404, detail="RAG store not found")
    try:
        from app.features.rag.synthetic_eval_data import generate_synthetic_questions
        config = store.get("config", {}) if isinstance(store.get("config"), dict) else {}
        synthetic_llm = (
            request.llm_model
            or config.get("synthetic_llm_model")
            or config.get("extraction_llm_model")
            or config.get("llm_model")
        )
        validator_model = request.validator_model
        result = await generate_synthetic_questions(
            store_id,
            count=request.count,
            difficulty_mix=request.difficulty_mix,
            llm_model=synthetic_llm,
            validator_model=validator_model,
            auto_approve=request.auto_approve,
        )
        return SyntheticGenResponse(**result)
    except Exception as e:
        logger.error("Synthetic generation failed: %s", type(e).__name__)
        raise HTTPException(status_code=500, detail="The questions could not be generated.")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _to_eval_response(row: dict) -> LatestEvaluationResponse:
    return LatestEvaluationResponse(
        id=str(row["id"]),
        rag_store_id=str(row["rag_store_id"]),
        results=row.get("results", []),
        summary=row.get("summary", {}),
        regression_alerts=row.get("regression_alerts", []),
        run_label=row.get("run_label"),
        is_baseline=row.get("is_baseline", False),
        created_at=str(row["created_at"]) if row.get("created_at") else None,
    )


def _to_gt_response(row: dict) -> GroundTruthQuestionResponse:
    return GroundTruthQuestionResponse(
        id=str(row["id"]),
        rag_store_id=str(row.get("rag_store_id", "")),
        question=row.get("question", ""),
        expected_answer=row.get("expected_answer", ""),
        relevant_chunk_ids=row.get("relevant_chunk_ids") or [],
        category=row.get("category", "general"),
        is_synthetic=row.get("is_synthetic", False),
        status=row.get("status", "approved"),
        difficulty=row.get("difficulty", "medium"),
        source_chunk_ids=row.get("source_chunk_ids") or [],
        generation_model=row.get("generation_model"),
        created_at=str(row["created_at"]) if row.get("created_at") else None,
    )


def _to_response(row: dict) -> RAGResponse:
    docs = row.get("documents", [])
    return RAGResponse(
        id=str(row["id"]),
        name=row.get("name", ""),
        description=row.get("description", ""),
        mode=row.get("mode", "graph"),
        status=row.get("status", "draft"),
        config=row.get("config", {}),
        neo4j_database=row.get("neo4j_database"),
        document_count=row.get("document_count", 0),
        triple_count=row.get("triple_count", 0),
        error_message=row.get("error_message"),
        documents=[_to_doc_response(d) for d in docs],
        created_at=str(row["created_at"]) if row.get("created_at") else None,
        updated_at=str(row["updated_at"]) if row.get("updated_at") else None,
    )


def _to_list_response(row: dict) -> RAGListResponse:
    return RAGListResponse(
        id=str(row["id"]),
        name=row.get("name", ""),
        description=row.get("description", ""),
        mode=row.get("mode", "graph"),
        status=row.get("status", "draft"),
        document_count=row.get("document_count", 0),
        triple_count=row.get("triple_count", 0),
        created_at=str(row["created_at"]) if row.get("created_at") else None,
        updated_at=str(row["updated_at"]) if row.get("updated_at") else None,
    )


def _to_doc_response(row: dict) -> RAGDocumentResponse:
    return RAGDocumentResponse(
        id=str(row["id"]),
        rag_store_id=str(row.get("rag_store_id", "")),
        filename=row.get("filename", ""),
        file_type=row.get("file_type"),
        file_size=row.get("file_size"),
        status=row.get("status", "uploaded"),
        chunk_count=row.get("chunk_count", 0),
        created_at=str(row["created_at"]) if row.get("created_at") else None,
    )
