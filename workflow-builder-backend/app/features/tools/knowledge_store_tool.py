"""LangChain tool for querying a connected knowledge store during agent execution.

Created by the agent node factory when ``rag_runtime`` is available (i.e. the
agent has a knowledge store connected via ``rag_config``).  The tool uses
``hybrid_search`` which combines graph traversal, vector similarity, keyword
search, RRF fusion, and optional reranking based on the store's configuration.
"""

from typing import Any

from langchain_core.tools import tool

from app.dtos.rag_dto import MAX_TOP_K
from app.utils.logger import get_logger

logger = get_logger(__name__)

KNOWLEDGE_STORE_QUERY_INSTRUCTIONS = (
    "## Knowledge Store Retrieval\n"
    "You have access to a knowledge store connected to this agent. Use the "
    "`query_knowledge_store` tool to search for relevant information at any "
    "point during your work.\n\n"
    "Guidelines:\n"
    "- Formulate specific, targeted queries about what you need.\n"
    "- You may call the tool multiple times with different queries to gather "
    "comprehensive information.\n"
    "- The tool returns the most relevant knowledge chunks — use them to "
    "inform your reasoning and responses.\n"
    "- If your initial query returns insufficient results, try rephrasing "
    "or breaking down your question into sub-queries."
)


def create_knowledge_store_query_tool(rag_runtime: dict[str, Any]) -> Any:
    """Return a LangChain tool that queries the connected knowledge store.

    Uses ``hybrid_search`` for full retrieval including graph traversal,
    vector similarity, keyword search, RRF fusion, and optional reranking.
    """

    store_name = rag_runtime.get("store_name", "Unknown")

    @tool
    async def query_knowledge_store(query: str, top_k: int = 5) -> str:
        """Search the connected knowledge store for relevant information.

        Args:
            query: Natural language question or search terms describing
                   what information you need from the knowledge store.
            top_k: Maximum number of relevant chunks to return (default 5,
                   minimum 3, maximum 50).

        Returns:
            Relevant knowledge excerpts matching your query with source metadata.
        """
        from app.features.rag.rag_query import both_ends, hybrid_search

        effective_top_k = min(max(top_k, 3), MAX_TOP_K)

        try:
            result = await hybrid_search(
                rag_runtime["rag_store_id"],
                both_ends(query),
                database=rag_runtime["database"],
                top_k=effective_top_k,
                use_graph=rag_runtime["use_graph"],
                use_vector=rag_runtime["use_vector"],
                embedding_model=rag_runtime["embedding_model"],
                use_keyword=rag_runtime.get("use_keyword", False),
                use_multi_query=rag_runtime.get("use_multi_query", False),
                multi_query_count=rag_runtime.get("multi_query_count", 3),
                multi_query_llm_model=rag_runtime.get("multi_query_llm_model"),
                use_reranking=rag_runtime.get("use_reranking", False),
                rerank_llm_model=(
                    rag_runtime.get("rerank_llm_model")
                    or rag_runtime.get("rerank_model")
                ),
                rrf_constant=rag_runtime.get("rrf_constant", 60),
                llm_model=rag_runtime.get("llm_model", ""),
            )
            context_text = result.get("context_text", "")
        except Exception as exc:
            logger.error(
                "query_knowledge_store failed for store '%s': %s",
                rag_runtime.get("rag_store_id"), type(exc).__name__,
            )
            return f"Error searching knowledge store: {exc}"

        if not context_text:
            return (
                "No relevant information found for your query. "
                "Try rephrasing or using different search terms."
            )

        graph_context = result.get("graph_context", [])
        vector_context = result.get("vector_context", [])

        parts = []
        if vector_context:
            parts.append(f"{len(vector_context)} vector matches")
        if graph_context:
            parts.append(f"{len(graph_context)} graph matches")
        summary = ", ".join(parts) if parts else "results"

        header = f"[Knowledge Store '{store_name}' — {summary}]\n\n"
        return header + context_text

    return query_knowledge_store
