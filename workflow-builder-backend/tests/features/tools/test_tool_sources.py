"""Only the kept tool sources may load or be seeded."""

import hashlib
import json
from pathlib import Path

import pytest

from app.features.tools import tool_manager, tool_seeder
from app.features.tools.loaders import mcp

KEPT = {
    "searxng_search", "searxng_news_search", "searxng_image_search",
    "searxng_academic_search", "searxng_discussion_search",
    "crawl4ai", "google_maps_toolkit",
    "word_toolkit", "excel_toolkit", "powerpoint_toolkit", "pdf_toolkit",
    "drawio_toolkit", "markitdown_toolkit", "file_download_toolkit", "sandbox_toolkit",
    "yahoo_finance_toolkit",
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


# The md5 of description and instructions of the tools whose texts no migration has changed, as first shipped.
FIRST_TEXTS = {
    "dabfcd36a56b1eb905710ac800f4093f", "c711c36b46b907dd40888c8965255db6",  # crawl4ai
    "51b19974b8da2cc436feff5ff04dcd27", "a754359c8fbdda7e64d3ad1954c84fd8",  # drawio_toolkit
    "d5003e6e3af9fe870a5bd7ba44658c51", "be055a86ba97e1af47b72bcc1d3ad904",  # file_download_toolkit
    "42bde837f8aa83d8f396b48ba47c03ea", "4428d85b79bf1a2d26a61ecdcc91cf34",  # google_maps_toolkit
    "19efa83e5a1071516c36949ecb64b4e9", "7457bbbdf42ce5e4be4fe32ad0239b39",  # markitdown_toolkit
    "0f05598a349b58609dcbe1dac1ff5917", "a9a7b0e300f12807f72c049ae1a840b2",  # yahoo_finance_toolkit
}


@pytest.mark.parametrize("part", ["description", "instructions"])
@pytest.mark.parametrize("tool", tool_seeder.BUILTIN_TOOLS, ids=lambda tool: tool["source_tool"])
def test_a_changed_text_has_a_migration(tool, part):
    """The seeder never changes a tool that exists, so databases keep the old text without one."""
    migrations = "".join(p.read_text(encoding="utf-8") for p in (Path(__file__).parents[3] / "migrations").glob("*.sql"))
    md5 = hashlib.md5(tool[part].encode()).hexdigest()
    assert f"$t${tool[part]}$t$" in migrations or md5 in FIRST_TEXTS, (
        f"The {part} of {tool['source_tool']} changed: add a migration that replaces the last shipped text, as 089 does. "
        f"Only for a new tool: add {md5} to FIRST_TEXTS. Never change the md5 of an existing tool."
    )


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
