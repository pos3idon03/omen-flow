"""Format raw interrupt data into structured, human-friendly approval payloads.

Converts tool names into readable labels and extracts typed content previews
so the frontend can render clean approval cards instead of raw prompt dumps.
"""

from typing import Any

# ---------------------------------------------------------------------------
# Tool display-name registry
# ---------------------------------------------------------------------------
# Maps internal tool names to human-readable labels.  Tools not listed here
# fall back to an auto-generated label derived from the tool name itself.

_TOOL_DISPLAY_NAMES: dict[str, str] = {
    # LinkedIn
    "nango_linkedin_get_profile": "Get LinkedIn Profile",
    "nango_linkedin_create_text_post": "Create LinkedIn Text Post",
    "nango_linkedin_create_article_post": "Share Article on LinkedIn",
    "nango_linkedin_create_image_post": "Create LinkedIn Image Post",
    "nango_linkedin_delete_post": "Delete LinkedIn Post",
    # LinkedIn Org
    "nango_linkedin_org_list_organizations": "List LinkedIn Organizations",
    "nango_linkedin_org_create_text_post": "Create LinkedIn Org Text Post",
    "nango_linkedin_org_create_image_post": "Create LinkedIn Org Image Post",
    "nango_linkedin_org_read_posts": "Read LinkedIn Org Posts",
    "nango_linkedin_org_edit_post": "Edit LinkedIn Org Post",
    "nango_linkedin_org_delete_post": "Delete LinkedIn Org Post",
    "nango_linkedin_org_read_comments": "Read LinkedIn Org Comments",
    "nango_linkedin_org_reply_to_comment": "Reply to LinkedIn Org Comment",
    # Twitter / X
    "nango_twitter_get_me": "Get Twitter Profile",
    "nango_twitter_create_tweet": "Create Tweet",
    "nango_twitter_reply_to_tweet": "Reply to Tweet",
    "nango_twitter_delete_tweet": "Delete Tweet",
    "nango_twitter_retweet": "Retweet",
    "nango_twitter_like_tweet": "Like Tweet",
    "nango_twitter_search_tweets": "Search Tweets",
    # Telegram
    "nango_telegram_send_message": "Send Telegram Message",
    "nango_telegram_send_photo": "Send Telegram Photo",
    "nango_telegram_edit_message": "Edit Telegram Message",
    "nango_telegram_delete_message": "Delete Telegram Message",
    "nango_telegram_forward_message": "Forward Telegram Message",
    # Jira
    "nango_jira_create_issue": "Create Jira Issue",
    "nango_jira_update_issue": "Update Jira Issue",
    "nango_jira_add_comment": "Add Jira Comment",
    "nango_jira_transition_issue": "Transition Jira Issue",
    # GitLab
    "nango_gitlab_create_issue": "Create GitLab Issue",
    "nango_gitlab_create_mr_note": "Add GitLab MR Comment",
    # Confluence
    "nango_confluence_create_page": "Create Confluence Page",
    "nango_confluence_update_page": "Update Confluence Page",
    "nango_confluence_delete_page": "Delete Confluence Page",
    "nango_confluence_add_comment": "Add Confluence Comment",
    # Email
    "send_email": "Send Email",
    "gmail_send_email": "Send Gmail",
    # Playwright
    "playwright_browser_click": "Browser Click",
    "playwright_browser_type": "Browser Type Text",
    "playwright_browser_fill_form": "Browser Fill Form",
    "playwright_browser_file_upload": "Browser File Upload",
}

# ---------------------------------------------------------------------------
# Content-type extractors
# ---------------------------------------------------------------------------
# Each extractor receives (tool_name, tool_args) and returns a content_preview
# dict with a "type" key and type-specific fields.

_LINKEDIN_POST_TOOLS = frozenset({
    "nango_linkedin_create_text_post",
    "nango_linkedin_create_article_post",
    "nango_linkedin_create_image_post",
    "nango_linkedin_org_create_text_post",
    "nango_linkedin_org_create_image_post",
})

_EMAIL_TOOLS = frozenset({
    "send_email",
    "gmail_send_email",
})

_TELEGRAM_MESSAGE_TOOLS = frozenset({
    "nango_telegram_send_message",
    "nango_telegram_send_photo",
    "nango_telegram_edit_message",
})


def get_tool_display_name(tool_name: str) -> str:
    """Return a human-readable label for a tool, with auto-generation fallback."""
    if tool_name in _TOOL_DISPLAY_NAMES:
        return _TOOL_DISPLAY_NAMES[tool_name]
    label = tool_name.replace("nango_", "").replace("_", " ").strip()
    return label.title() if label else tool_name


def extract_content_preview(tool_name: str, tool_args: dict[str, Any]) -> dict[str, Any]:
    """Build a typed content preview dict from tool arguments."""
    if tool_name in _LINKEDIN_POST_TOOLS:
        return _linkedin_preview(tool_name, tool_args)
    if tool_name in _EMAIL_TOOLS:
        return _email_preview(tool_args)
    if tool_name in _TELEGRAM_MESSAGE_TOOLS:
        return _telegram_preview(tool_name, tool_args)
    return _generic_preview(tool_args)


def format_guard_title(agent_name: str, tool_name: str) -> str:
    """Build a concise, readable approval title for a guard interrupt."""
    display = get_tool_display_name(tool_name)
    return f"{agent_name} wants to {display.lower()}"


def format_guard_description(tool_name: str, tool_args: dict[str, Any]) -> str:
    """Build a short description summarising the action for the approval card."""
    preview = extract_content_preview(tool_name, tool_args)
    preview_type = preview.get("type", "generic")

    if preview_type == "linkedin_post":
        text = preview.get("text", "")
        suffix = ""
        if preview.get("image_url"):
            suffix = " [with image]"
        elif preview.get("article_url"):
            suffix = f" [article: {preview['article_url'][:80]}]"
        return (text[:2000] + "..." if len(text) > 2000 else text) + suffix

    if preview_type == "email":
        to = preview.get("to", "")
        subject = preview.get("subject", "")
        return f"To: {to}\nSubject: {subject}"

    if preview_type == "telegram_message":
        return preview.get("text", "")[:2000]

    pairs = [f"**{k}**: {v}" for k, v in preview.get("args", {}).items()]
    return "\n".join(pairs)[:2000] if pairs else ""


def format_guard_metadata(
    agent_name: str,
    tool_name: str,
    tool_args: dict[str, Any],
) -> dict[str, Any]:
    """Build the full structured metadata dict for a guard approval."""
    return {
        "agent_name": agent_name,
        "action_type": "guard",
        "tool_name": tool_name,
        "tool_display_name": get_tool_display_name(tool_name),
        "content_preview": extract_content_preview(tool_name, tool_args),
    }


def format_human_metadata(
    node_name: str,
    interrupt_type: str,
) -> dict[str, Any]:
    """Build structured metadata for a human-node (approver/clarifier) approval."""
    return {
        "agent_name": node_name,
        "action_type": interrupt_type,
        "tool_name": None,
        "tool_display_name": None,
        "content_preview": {"type": "review"},
    }


def format_gate_metadata(node_name: str) -> dict[str, Any]:
    """Build structured metadata for a supervisor gate approval."""
    return {
        "agent_name": node_name,
        "action_type": "gate",
        "tool_name": None,
        "tool_display_name": None,
        "content_preview": {"type": "review"},
    }


# ---------------------------------------------------------------------------
# Private helpers
# ---------------------------------------------------------------------------

def _linkedin_preview(tool_name: str, args: dict[str, Any]) -> dict[str, Any]:
    preview: dict[str, Any] = {"type": "linkedin_post"}
    preview["text"] = str(args.get("text", ""))
    preview["visibility"] = str(args.get("visibility", "PUBLIC"))
    if "image_url" in args:
        preview["image_url"] = str(args["image_url"])
    if "alt_text" in args:
        preview["alt_text"] = str(args["alt_text"])
    if "url" in args:
        preview["article_url"] = str(args["url"])
    if "title" in args:
        preview["article_title"] = str(args["title"])
    return preview


def _email_preview(args: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "email",
        "to": str(args.get("to", args.get("recipient", ""))),
        "subject": str(args.get("subject", "")),
        "body": str(args.get("body", args.get("content", "")))[:2000],
    }


def _telegram_preview(tool_name: str, args: dict[str, Any]) -> dict[str, Any]:
    preview: dict[str, Any] = {"type": "telegram_message"}
    preview["text"] = str(args.get("text", args.get("caption", "")))
    if "photo_url" in args or "photo" in args:
        preview["image_url"] = str(args.get("photo_url", args.get("photo", "")))
    chat_id = args.get("chat_id", "")
    if chat_id:
        preview["chat_id"] = str(chat_id)
    return preview


_MEDIA_URL_KEYWORDS = frozenset({"url", "image", "video", "photo", "media", "thumbnail", "src"})
_MEDIA_EXTENSIONS = (".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg",
                     ".mp4", ".webm", ".mov", ".avi", ".mkv")


def _looks_like_media_url(key: str, value: str) -> bool:
    """Heuristic: keep full value if it looks like a media URL."""
    key_lower = key.lower()
    if not value.startswith(("http://", "https://")):
        return False
    if any(kw in key_lower for kw in _MEDIA_URL_KEYWORDS):
        return True
    try:
        path = value.split("?")[0].lower()
        if path.endswith(_MEDIA_EXTENSIONS):
            return True
    except Exception:
        pass
    return False


def _generic_preview(args: dict[str, Any]) -> dict[str, Any]:
    trimmed: dict[str, str] = {}
    for k, v in list(args.items())[:8]:
        val = str(v)
        trimmed[k] = val if _looks_like_media_url(k, val) else val[:2000]
    return {"type": "generic", "args": trimmed}
