"""An uploaded PDF or Word file is in the storage, and the document-reader has only its text under another name."""

import pytest

from app.features.workflow.human_message import build_human_message
from app.graph.nodes.document_ingestion_node import _extract_attachments


@pytest.mark.parametrize("kind", ["pdf", "document"])
def test_a_file_of_the_reader_is_taken_from_the_storage(kind):
    message = build_human_message("Read this", [{
        "file_type": kind, "original_name": "offer.pdf", "document_id": "d" * 32, "total_pages": 3,
        "storage_path": "pdf/abc/offer.pdf", "mime_type": "application/pdf",
    }])
    assert _extract_attachments([message]) == [{"storage_path": "pdf/abc/offer.pdf", "original_name": "offer.pdf"}]
