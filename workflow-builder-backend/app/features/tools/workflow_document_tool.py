"""LangChain tool for querying pre-ingested workflow documents.

Created by the agent node factory when a ``document_ingestion`` node has
populated the ``__doc_ingestion__`` key in ``agent_data``.  The tool uses
``vector_only_search`` for lightweight retrieval against the document
store, filtering by ``thread_id`` to scope results to the current
conversation.
"""

from typing import Any

from langchain_core.tools import tool

from app.utils.logger import get_logger

logger = get_logger(__name__)

WORKFLOW_DOC_QUERY_INSTRUCTIONS = (
    "## Pre-Processed Document Retrieval\n"
    "Documents attached to this workflow have been pre-processed, chunked, "
    "and indexed. Use the `query_workflow_documents` tool to search for "
    "relevant information instead of reading documents manually.\n\n"
    "Guidelines:\n"
    "- Formulate specific queries about what you need from the documents.\n"
    "- You may call the tool multiple times with different queries.\n"
    "- The tool returns the most relevant chunks — use them to build "
    "your response.\n"
    "- Do NOT attempt to read the full document; query only what you need."
)


def create_workflow_document_query_tool(
    store_id: str,
    embedding_model: str,
    thread_id: str | None = None,
) -> Any:
    """Return a LangChain tool that queries the document store.

    Uses vector-only cosine similarity search for fast, lightweight
    retrieval.  When *thread_id* is provided, results are restricted
    to embeddings belonging to the current conversation thread.
    """

    @tool
    async def query_workflow_documents(query: str, top_k: int = 10) -> str:
        """Search the pre-processed workflow documents for relevant information.

        Args:
            query: Natural language question or search terms describing
                   what information you need from the documents.
            top_k: Maximum number of relevant chunks to return (default 10,
                   minimum 3).

        Returns:
            Relevant document excerpts matching your query with source metadata.
        """
        from app.features.rag.rag_query import vector_only_search

        effective_top_k = max(top_k, 3)

        try:
            result = await vector_only_search(
                store_id,
                query,
                top_k=effective_top_k,
                embedding_model=embedding_model,
                thread_id=thread_id,
            )
            context_text = result.get("context_text", "")
        except Exception as exc:
            logger.error(
                "query_workflow_documents failed for store %s (thread %s): %s",
                store_id, thread_id, type(exc).__name__,
            )
            return f"Error searching documents: {exc}"

        if not context_text:
            return (
                "No relevant information found for your query. "
                "Try rephrasing or using different search terms."
            )

        vector_count = len(result.get("vector_context", []))
        header = f"[Found {vector_count} matching chunks]\n\n"
        return header + context_text

    return query_workflow_documents
