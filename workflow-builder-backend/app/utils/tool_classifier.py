"""Classify tool calls as read or write based on name patterns, to judge what a run has done.

A name is only a guess, so it never decides whether a guarded tool needs a
reviewer. ``READ_ONLY_TOOLS`` does.

Tool names from MCP servers often carry a service
prefix (e.g. ``gdrive_google_drive_read_file``, ``slack_send_message``).
The classifier strips common separators and checks every segment so
that ``gdrive_google_drive_read_file`` is correctly recognised as a
read operation even though its raw prefix is ``gdrive_``.
"""

READ_KEYWORDS = (
    "get", "search", "list", "read", "fetch", "query",
    "find", "browse", "check", "view", "lookup", "retrieve",
    "describe", "show", "count", "exists", "is", "has",
)

WRITE_KEYWORDS = (
    "send", "create", "add", "update", "delete", "post",
    "put", "write", "remove", "submit", "publish", "move",
    "set", "modify", "insert", "patch", "upload", "approve",
    "reject", "assign", "unassign", "archive", "restore",
    "execute", "run", "trigger", "invoke", "deploy",
    "reply", "forward", "share", "transfer", "notify",
    "compose", "draft", "broadcast", "tweet", "comment",
    "invite", "revoke", "cancel", "close", "reopen",
    "trash", "star", "label",
)

# The project's own tools that only read, by the built-in source (``source_tool``)
# that provides them. Exact names, chosen by reading each tool down to the service
# that does the work: leave one out when in doubt, then it asks. The file services'
# tools here open a file and report on it. No sandbox tool is here: the sandbox
# builds a shell command from the path that it is told to read. Nor is the
# reader of web pages, nor Google Maps, nor the search of Yahoo Finance: an address
# or a question can carry data out.
READ_ONLY_TOOLS: dict[str, frozenset[str]] = {
    "searxng_search": frozenset({"searxng_search"}),
    "searxng_academic_search": frozenset({"searxng_academic_search"}),
    "searxng_news_search": frozenset({"searxng_news_search"}),
    "searxng_image_search": frozenset({"searxng_image_search"}),
    "searxng_discussion_search": frozenset({"searxng_discussion_search"}),
    "excel_toolkit": frozenset({
        "excel_validate_workbook_integrity", "excel_summarize_structure_for_agent", "excel_read_workbook_plan",
    }),
    "word_toolkit": frozenset({
        "word_validate_document_accessibility", "word_summarize_structure_for_agent", "word_read_document_plan",
    }),
    "pdf_toolkit": frozenset({"pdf_read_pdf_plan"}),
    "powerpoint_toolkit": frozenset({
        "powerpoint_inspect_presentation", "powerpoint_validate_presentation_integrity", "powerpoint_read_presentation_plan",
    }),
    "yahoo_finance_toolkit": frozenset({
        "yahoo_finance_get_quote", "yahoo_finance_get_price_history", "yahoo_finance_get_financial_statements",
        "yahoo_finance_get_company_news",
    }),
}


def _action_segment(tool_name: str) -> str | None:
    """Return the first segment that matches a known read or write keyword."""
    if tool_name == "google_maps_compute_routes":  # says nothing of reading, but does nothing else
        return "lookup"
    segments = tool_name.lower().replace("-", "_").split("_")
    for seg in segments:
        if seg in READ_KEYWORDS:
            return seg
        if seg in WRITE_KEYWORDS:
            return seg
    return None


def is_read_tool(tool_name: str) -> bool:
    seg = _action_segment(tool_name)
    return seg is not None and seg in READ_KEYWORDS


def is_write_tool(tool_name: str) -> bool:
    seg = _action_segment(tool_name)
    if seg is None:
        return True  # in doubt it may have changed something. It says nothing of an approval, see above
    return seg in WRITE_KEYWORDS


def classify_tool_action(tool_name: str) -> str:
    """Return ``'read'`` or ``'write'`` for the given tool name."""
    return "read" if is_read_tool(tool_name) else "write"
