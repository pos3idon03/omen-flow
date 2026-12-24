"""Templates / Artifacts in a file: it names those that an agent had, and the import finds them here, or says which to choose again."""

from __future__ import annotations

from typing import Any

from app.dal import templates_dal
from app.dtos.exchange_dto import ImportWarning
from app.features.templates.catalogue import artifacts_here, find_artifact
from app.features.templates.placement import is_id
from app.features.templates.template_manager import kind_of

_IDS, _NAMES = "template_ids", "template_names"
_MOST, _LONGEST = 50, 255


async def name_artifacts(exported: list[dict[str, Any]], originals: list[dict[str, Any]]) -> None:
    """Write the names and categories into these configs. The ``originals`` still have the ids."""
    ids = [one for config in originals for one in config.get(_IDS) or []]
    rows = {str(row["id"]): row for row in await templates_dal.get_templates_by_ids(ids)}
    for config, original in zip(exported, originals, strict=True):
        if found := [{"name": rows[one]["name"], "category": rows[one]["category"]} for one in original.get(_IDS) or [] if one in rows]:
            config[_NAMES] = found


async def find_artifacts(config: dict[str, Any], owner: str, kind: str, warnings: list[ImportWarning]) -> dict[str, Any]:
    """The config with the artifacts that are here: by id those of a plan that was made here, by name and kind those of a file."""
    said, ids = _list_in(config, _NAMES), list(dict.fromkeys(one for one in _list_in(config, _IDS) if isinstance(one, str)))
    here = {str(row["id"]) for row in await templates_dal.get_templates_by_ids([one for one in ids if is_id(one)])}
    found, missing = [one for one in ids if one in here], []
    named = [one for one in said if isinstance(one, dict) and isinstance(one.get("name"), str)]
    artifacts = await artifacts_here() if named else []
    for one in named:
        same = [own for own in find_artifact(one["name"], artifacts) if _is_of_kind(own, one.get("category"))]
        if len(same) == 1:
            found.append(str(same[0]["id"]))
        else:
            missing.append(f"'{one['name'][:_LONGEST]}'")
    if len(here) < len(ids):
        missing.append("what the agent had")
    warnings += [
        ImportWarning(
            entity_type=kind, entity_name=owner, field=f"config.{_IDS}",
            message=f"Choose {name} again under Templates / Artifacts. None, or more than one, fits here",
        ) for name in dict.fromkeys(missing)
    ]
    config = {key: value for key, value in config.items() if key != _NAMES}
    return {**config, _IDS: list(dict.fromkeys(found))} if found or _IDS in config else config


def _list_in(config: dict[str, Any], key: str) -> list[Any]:
    """The file can be of anybody, and have anything there."""
    return value[:_MOST] if isinstance(value := config.get(key), list) else []


def _is_of_kind(artifact: dict[str, Any], category: Any) -> bool:
    return isinstance(category, str) and kind_of(artifact["category"]) == kind_of(category)
