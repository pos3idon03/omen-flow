"""LangChain tools for iterative document reading via the documents-reader service.

These tools are auto-injected into agent nodes when attachments with a
``document_id`` are detected (PDF or DOCX).  They call the documents-reader
microservice to fetch pages on demand so the agent can read large documents
incrementally.
"""

import httpx
from langchain_core.tools import tool

from app.utils.config import get_documents_reader_url
from app.utils.logger import get_logger

logger = get_logger(__name__)

_TIMEOUT = 60


def create_read_document_pages_tool():
    """Return a LangChain tool that reads a page range from a stored document."""

    @tool
    async def read_document_pages(document_id: str, start_page: int = 1, count: int = 10) -> str:
        """Read pages from an uploaded document (PDF or DOCX).

        Args:
            document_id: The document handle returned when the file was uploaded.
            start_page: 1-indexed page number to start reading from (default 1).
            count: Number of pages to read in this chunk (default 10, max 50).

        Returns:
            Extracted text for each requested page, plus pagination info.
        """
        url = f"{get_documents_reader_url()}/pdf/{document_id}/pages"
        try:
            async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
                resp = await client.get(url, params={"start": start_page, "count": count})
                resp.raise_for_status()
                data = resp.json()
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404:
                return f"Error: document '{document_id}' not found. It may have expired."
            return f"Error reading pages: {exc}"
        except Exception as exc:
            logger.error("read_document_pages failed: %s", type(exc).__name__)
            return f"Error reading pages: {exc}"

        parts: list[str] = []
        for page in data["pages"]:
            text = page["text"] or "(empty page)"
            parts.append(f"--- Page {page['page']} ---\n{text}")

        total = data["total_pages"]
        has_more = data["has_more"]
        end_page = data["pages"][-1]["page"] if data["pages"] else start_page
        parts.append(
            f"\n[Showing pages {start_page}-{end_page} of {total}. "
            f"{'More pages available.' if has_more else 'No more pages.'}]"
        )
        return "\n\n".join(parts)

    return read_document_pages


def create_get_document_info_tool():
    """Return a LangChain tool that retrieves metadata for a stored document."""

    @tool
    async def get_document_info(document_id: str) -> str:
        """Get metadata for an uploaded document (PDF or DOCX).

        Args:
            document_id: The document handle returned when the file was uploaded.

        Returns:
            Document filename and total page count.
        """
        url = f"{get_documents_reader_url()}/pdf/{document_id}/metadata"
        try:
            async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
                resp = await client.get(url)
                resp.raise_for_status()
                data = resp.json()
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404:
                return f"Error: document '{document_id}' not found. It may have expired."
            return f"Error fetching document info: {exc}"
        except Exception as exc:
            logger.error("get_document_info failed: %s", type(exc).__name__)
            return f"Error fetching document info: {exc}"

        return (
            f"Document: {data['filename']}\n"
            f"Total pages: {data['total_pages']}\n"
            f"Document ID: {data['document_id']}"
        )

    return get_document_info


async def delete_document(document_id: str) -> bool:
    """Delete a document from the documents-reader store. Called on cleanup."""
    url = f"{get_documents_reader_url()}/pdf/{document_id}"
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            resp = await client.delete(url)
            return resp.status_code == 204
    except Exception as exc:
        logger.warning("Failed to delete document %s: %s", document_id, type(exc).__name__)
        return False
