"""Only the kept tool sources may load or be seeded."""

import json
from pathlib import Path

import pytest

from app.features.tools import tool_manager, tool_seeder
from app.features.tools.loaders import mcp

KEPT = {
    "searxng_search", "searxng_news_search", "searxng_image_search",
    "searxng_academic_search", "searxng_discussion_search",
    "google_search", "google_maps", "url_context", "code_execution",
    "word_toolkit", "excel_toolkit", "powerpoint_toolkit", "pdf_toolkit",
    "drawio_toolkit", "markitdown_toolkit", "file_download_toolkit", "sandbox_toolkit",
}


def _instruction_sources() -> set[str]:
    folder = Path(tool_seeder.__file__).parent / "instructions"
    return {json.loads(p.read_text())["source_tool"] for p in folder.glob("*.json")}


def test_only_kept_sources_have_loaders():
    tool_manager._register_builtin_loaders()
    assert set(tool_manager.BUILTIN_LOADERS) <= KEPT


def test_every_kept_source_still_has_a_loader():
    tool_manager._register_builtin_loaders()
    assert KEPT <= set(tool_manager.BUILTIN_LOADERS)


def test_only_kept_sources_are_seeded():
    assert _instruction_sources() <= KEPT


def test_seeder_builtin_tools_match_instruction_files():
    assert {t["source_tool"] for t in tool_seeder.BUILTIN_TOOLS} == _instruction_sources()


@pytest.mark.parametrize(
    ("auth_method", "api_key", "expected"),
    [
        ("none", "", {"url": "https://mcp.example/mcp", "transport": "streamable_http"}),
        ("none", "secret", {"url": "https://mcp.example/mcp", "transport": "streamable_http"}),
        (
            "bearer", "secret",
            {
                "url": "https://mcp.example/mcp", "transport": "streamable_http",
                "headers": {"Authorization": "Bearer secret"},
            },
        ),
        (
            "api_key_query", "secret",
            {"url": "https://mcp.example/mcp?apikey=secret", "transport": "streamable_http"},
        ),
    ],
)
def test_custom_mcp_connection_by_auth_method(auth_method, api_key, expected):
    conn = mcp.build_mcp_connection("https://mcp.example/mcp", api_key, auth_method)
    assert conn.pop("httpx_client_factory")
    assert conn == expected


def test_custom_mcp_query_key_appends_to_existing_query():
    conn = mcp.build_mcp_connection("https://mcp.example/mcp?v=1", "k", "api_key_query")
    assert conn["url"] == "https://mcp.example/mcp?v=1&apikey=k"
