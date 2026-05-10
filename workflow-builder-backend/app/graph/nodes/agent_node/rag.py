"""RAG (Retrieval-Augmented Generation) integration for agent nodes."""

from typing import Any

from langchain_core.messages import HumanMessage

from app.utils.logger import get_logger

logger = get_logger(__name__)


async def load_rag_config(
    rag_config: dict[str, Any] | None,
) -> dict[str, Any] | None:
    """Pre-load RAG store metadata at factory time.

    Returns a runtime-ready dict with all parameters needed by
    ``prepend_rag_context``, or ``None`` if no RAG is configured.
    """
    if not rag_config:
        return None

    store_id = rag_config.get("rag_store_id", "")
    if not store_id:
        return None

    from app.dal import rag_dal

    try:
        store = await rag_dal.get_store(store_id)
    except Exception as exc:
        logger.warning("Failed to load RAG store '%s': %s", store_id, exc)
        return None

    if not store:
        logger.warning("RAG store '%s' not found", store_id)
        return None

    from app.features.rag.model_resolver import (
        resolve_rag_embedding_model,
        resolve_rag_llm_model,
    )

    store_config = store.get("config", {}) if store else {}
    raw_embedding = (
        store_config.get("embedding_model") if isinstance(store_config, dict) else None
    )
    raw_llm = (
        store_config.get("llm_model") if isinstance(store_config, dict) else None
    )
    embedding_model = await resolve_rag_embedding_model(raw_embedding)
    llm_model = await resolve_rag_llm_model(raw_llm)
    retrieval_cfg = (
        store_config.get("retrieval", {}) if isinstance(store_config, dict) else {}
    )

    return {
        "rag_store_id": store_id,
        "store_name": store.get("name", "Unknown"),
        "database": store.get("neo4j_database", "neo4j"),
        "top_k": rag_config.get("top_k", 5),
        "use_graph": rag_config.get("use_graph", True),
        "use_vector": rag_config.get("use_vector", True),
        "embedding_model": embedding_model,
        "llm_model": llm_model,
        "use_keyword": retrieval_cfg.get("use_keyword_search", False),
        "use_multi_query": retrieval_cfg.get("use_multi_query", False),
        "multi_query_count": retrieval_cfg.get("multi_query_count", 3),
        "use_reranking": retrieval_cfg.get("use_reranking", False),
        "rerank_model": retrieval_cfg.get("rerank_model") or llm_model,
        "rrf_constant": retrieval_cfg.get("rrf_constant", 60),
    }


def extract_rag_query(messages: list) -> str:
    """Extract the best query for RAG from the conversation context."""
    for msg in reversed(messages):
        if isinstance(msg, HumanMessage):
            content = msg.content
            if isinstance(content, str) and content.strip():
                if not content.startswith("[Knowledge Graph Context"):
                    return content.strip()
    return ""


async def prepend_rag_context(
    messages: list,
    rag_rt: dict[str, Any],
    node_name: str,
) -> list:
    """Query the RAG store and prepend retrieved context to messages."""
    query = extract_rag_query(messages)
    if not query:
        logger.warning("Agent '%s': no query found for RAG lookup", node_name)
        return messages

    from app.features.rag.rag_query import hybrid_search

    store_name = rag_rt["store_name"]
    logger.info(
        "Agent '%s' querying RAG store '%s' for: %s",
        node_name, store_name, query[:100],
    )

    try:
        result = await hybrid_search(
            rag_rt["rag_store_id"],
            query,
            database=rag_rt["database"],
            top_k=rag_rt["top_k"],
            use_graph=rag_rt["use_graph"],
            use_vector=rag_rt["use_vector"],
            embedding_model=rag_rt["embedding_model"],
            use_keyword=rag_rt["use_keyword"],
            use_multi_query=rag_rt["use_multi_query"],
            multi_query_count=rag_rt["multi_query_count"],
            multi_query_llm_model=rag_rt.get("multi_query_llm_model"),
            use_reranking=rag_rt["use_reranking"],
            rerank_llm_model=rag_rt.get("rerank_llm_model") or rag_rt.get("rerank_model"),
            rrf_constant=rag_rt["rrf_constant"],
            llm_model=rag_rt["llm_model"],
        )
        context_text = result.get("context_text", "")
    except Exception as exc:
        logger.error("Agent '%s' RAG search failed: %s", node_name, exc)
        return messages

    if not context_text:
        logger.info("Agent '%s': RAG returned no context", node_name)
        return messages

    context_msg = HumanMessage(
        content=(
            f"[Knowledge Graph Context from '{store_name}']\n\n"
            f"{context_text}\n\n"
            f"[Original Query: {query}]"
        ),
    )
    return [context_msg] + messages
