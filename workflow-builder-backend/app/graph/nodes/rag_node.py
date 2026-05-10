"""RAGNode: retrieves context from a GraphRAG store and injects it into the workflow state.

At runtime the node extracts the latest user query from the conversation
history, runs a hybrid search (graph traversal + vector similarity)
against the configured RAG store, and appends the retrieved context as
a new HumanMessage for downstream agent nodes to consume.
"""

from typing import Any, Callable

from langchain_core.messages import AIMessage, HumanMessage

from app.dal import rag_dal
from app.features.rag.model_resolver import resolve_rag_embedding_model, resolve_rag_llm_model
from app.features.rag.rag_query import hybrid_search
from app.graph.state import WorkflowState
from app.utils.logger import get_logger

logger = get_logger(__name__)


async def create_rag_node(config: dict[str, Any]) -> Callable:
    """Factory: returns a callable that queries a RAG store within the graph."""
    rag_store_id = config.get("rag_store_id", "")
    top_k = config.get("top_k", 5)
    use_graph = config.get("use_graph", True)
    use_vector = config.get("use_vector", True)
    node_name = config.get("node_name", "rag")

    store = await rag_dal.get_store(rag_store_id) if rag_store_id else None
    neo4j_db = (store.get("neo4j_database", "neo4j") if store else "neo4j")
    store_name = store.get("name", "Unknown") if store else "Unknown"
    store_config = store.get("config", {}) if store else {}
    embedding_model = await resolve_rag_embedding_model(
        store_config.get("embedding_model") if isinstance(store_config, dict) else None,
    )
    llm_model = await resolve_rag_llm_model(
        store_config.get("extraction_llm_model")
        or (store_config.get("llm_model") if isinstance(store_config, dict) else None),
    )

    retrieval_cfg = (
        store_config.get("retrieval", {}) if isinstance(store_config, dict) else {}
    )
    use_keyword = retrieval_cfg.get("use_keyword_search", False)
    use_multi_query = retrieval_cfg.get("use_multi_query", False)
    multi_query_count = retrieval_cfg.get("multi_query_count", 3)
    multi_query_llm = retrieval_cfg.get("multi_query_llm_model")
    use_reranking = retrieval_cfg.get("use_reranking", False)
    rerank_llm = retrieval_cfg.get("rerank_llm_model") or retrieval_cfg.get("rerank_model")
    rrf_constant = retrieval_cfg.get("rrf_constant", 60)

    async def rag_node(state: WorkflowState) -> dict[str, Any]:
        messages = list(state.get("messages", []))

        query = _extract_latest_query(messages)
        if not query:
            logger.warning("RAG node '%s': no query found in messages", node_name)
            response = AIMessage(
                content="No query found to search the knowledge graph.",
            )
            response.additional_kwargs["agent"] = node_name
            return {"messages": [response]}

        if not rag_store_id:
            logger.warning("RAG node '%s': no rag_store_id configured", node_name)
            response = AIMessage(
                content="RAG node is not configured with a knowledge graph store.",
            )
            response.additional_kwargs["agent"] = node_name
            return {"messages": [response]}

        logger.info(
            "RAG node '%s' querying store '%s' (db=%s) for: %s",
            node_name, store_name, neo4j_db, query[:100],
        )

        try:
            result = await hybrid_search(
                rag_store_id,
                query,
                database=neo4j_db,
                top_k=top_k,
                use_graph=use_graph,
                use_vector=use_vector,
                embedding_model=embedding_model,
                use_keyword=use_keyword,
                use_multi_query=use_multi_query,
                multi_query_count=multi_query_count,
                multi_query_llm_model=multi_query_llm,
                use_reranking=use_reranking,
                rerank_llm_model=rerank_llm,
                rrf_constant=rrf_constant,
                llm_model=llm_model,
            )
            context_text = result.get("context_text", "")
        except Exception as e:
            logger.error("RAG node '%s' search failed: %s", node_name, e)
            context_text = ""
            result = {}

        if context_text:
            context_message = HumanMessage(
                content=(
                    f"[Knowledge Graph Context from '{store_name}']\n\n"
                    f"{context_text}\n\n"
                    f"[Original Query: {query}]"
                ),
            )
            meta = result.get("metadata", {})
            response = AIMessage(
                content=f"Retrieved context from knowledge graph '{store_name}' "
                f"({len(result.get('graph_context', []))} graph triples, "
                f"{len(result.get('vector_context', []))} vector chunks, "
                f"{len(result.get('keyword_context', []))} keyword matches, "
                f"reranked={meta.get('reranked', False)}).",
            )
            response.additional_kwargs["agent"] = node_name
            return {"messages": [context_message, response]}

        response = AIMessage(
            content=f"No relevant context found in knowledge graph '{store_name}' "
            f"for the query.",
        )
        response.additional_kwargs["agent"] = node_name
        return {"messages": [response]}

    return rag_node


def _extract_latest_query(messages: list) -> str:
    """Walk messages in reverse to find the most recent user query."""
    for msg in reversed(messages):
        if isinstance(msg, HumanMessage):
            content = msg.content
            if isinstance(content, str) and content.strip():
                if not content.startswith("[Knowledge Graph Context"):
                    return content.strip()
    return ""
