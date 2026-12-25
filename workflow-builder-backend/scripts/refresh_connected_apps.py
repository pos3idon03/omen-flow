"""Read the descriptions and arguments of the connected apps from Composio again, into ``definitions``.

Run it after a change of an app in ``catalogue.py``, such as another version: ``python scripts/refresh_connected_apps.py``
with COMPOSIO_API_KEY. It only reads there. It stops when Composio says of an action that it changes something and the
catalogue says that it only reads. Look at the difference before you commit it: agents read these texts.
"""

import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.features.tools.connected_apps.catalogue import _DEFINITIONS, APPS, READS, Action, App  # noqa: E402
from app.features.tools.connected_apps.composio import address  # noqa: E402

# Whose account is used is not for an agent to say, and it has no files to give.
_NEVER = {"user_id", "from_email", "from_address", "hs_attachment_ids"}


def _short(schema: Any) -> Any:
    """Without what is only for Composio's own pages: every agent pays for it in each call of its model."""
    if isinstance(schema, list):
        return [_short(part) for part in schema]
    if not isinstance(schema, dict):
        return schema
    return {
        key: _short(value) for key, value in schema.items()
        if not key.startswith("human_parameter_") and not (key == "title" and isinstance(value, str))
    }


def _arguments(action: Action, schema: dict[str, Any]) -> dict[str, Any]:
    properties = schema.get("properties") or {}
    if unknown := [name for name in action.only if name not in properties]:
        raise SystemExit(f"{action.slug} has no {unknown}")
    kept = {
        name: value for name, value in properties.items()
        if name not in _NEVER and "file_uploadable" not in json.dumps(value) and (not action.only or name in action.only)
    }
    required = [name for name in schema.get("required") or [] if name in kept]
    if missing := set(schema.get("required") or []) - set(kept):
        raise SystemExit(f"{action.slug} needs {missing}")
    made = {"type": "object", "properties": kept, "required": required}
    if "#/$defs/" in json.dumps(kept):
        made["$defs"] = schema["$defs"]
    return _short(made)


async def _of_app(http: httpx.AsyncClient, app: App) -> dict[str, Any]:
    slugs = [action.slug for action in app.actions]
    response = await http.get("/tools", params={
        "tool_slugs": ",".join(slugs), "toolkit_versions": app.version, "limit": 100,
    })
    response.raise_for_status()
    found = {tool["slug"]: tool for tool in response.json()["items"]}
    made = {}
    for action in app.actions:
        tool = found.get(action.slug)
        if not tool or tool["version"] != app.version or tool.get("is_deprecated"):
            raise SystemExit(f"{action.slug} is not there in version {app.version}, or is deprecated")
        if action.kind == READS and "readOnlyHint" not in tool["tags"]:
            raise SystemExit(f"{action.slug} changes something, but the catalogue says that it only reads")
        made[action.slug] = {
            "description": tool["description"].strip(), "input_schema": _arguments(action, tool["input_parameters"]),
        }
    return made


async def main() -> None:
    key = os.environ.get("COMPOSIO_API_KEY", "")
    async with httpx.AsyncClient(base_url=address(), headers={"x-api-key": key} if key else {}, timeout=60) as http:
        for app in APPS.values():
            text = json.dumps(await _of_app(http, app), indent=1, sort_keys=True, ensure_ascii=False)
            (_DEFINITIONS / f"{app.toolkit}.json").write_text(f"{text}\n", encoding="utf-8")
            print(f"{app.toolkit}: {len(app.actions)} actions, {len(text)} characters")


if __name__ == "__main__":
    asyncio.run(main())
