"""Strip sensitive and instance-specific data from export payloads."""

from __future__ import annotations

from copy import deepcopy
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from app.dtos.exchange_dto import ImportWarning
from app.features.tools.connection import ONLY_OF_SAVED_TOOLS
from app.models.agent_link import link_of, unlinked

_SENSITIVE_NODE_CONFIG_KEYS = {"api_key"}

_INSTANCE_SPECIFIC_NODE_FIELDS = {"department_id"}

_INSTANCE_SPECIFIC_CONFIG_KEYS = {
    "rag_store_id",
    "template_ids",
    "slack_channel_id",
    "slack_bot_id",
    "operational_role_id",
}


def sanitize_workflow_for_export(
    manifest: dict[str, Any],
) -> tuple[dict[str, Any], list[ImportWarning]]:
    """Return a deep-copied manifest with secrets and instance-specific refs removed.

    Also returns warnings describing what was stripped.
    """
    manifest = deepcopy(manifest)
    warnings: list[ImportWarning] = []
    wf_name = manifest.get("name", "")

    for node in manifest.get("nodes", []):
        node_name = node.get("name", "unknown")
        config = node.get("config") or {}
        if link_of(config):
            config = unlinked(config)
            warnings.append(ImportWarning(
                entity_type="node",
                entity_name=node_name,
                field="config.agent_link",
                message="The link to an agent became a copy of its settings",
            ))

        if node.get("department_id"):
            node["department_id"] = None
            warnings.append(ImportWarning(
                entity_type="node",
                entity_name=node_name,
                field="department_id",
                message="Cleared instance-specific department_id",
            ))

        _strip_config_secrets(config, node_name, warnings)
        _clear_instance_config_keys(config, node_name, warnings)
        _sanitize_skills(config, node_name, warnings)

        _sanitize_nested_approval_configs(config, node_name, warnings)
        _sanitize_nested_gate_config(config, node_name, warnings)

        node["config"] = config

    return manifest, warnings


def sanitize_agent_for_export(
    agent: dict[str, Any],
) -> tuple[dict[str, Any], list[ImportWarning]]:
    """Return a deep-copied agent dict with secrets and instance-specific refs removed."""
    agent = deepcopy(agent)
    warnings: list[ImportWarning] = []
    agent_name = agent.get("name", "unknown")

    if agent.get("department_id"):
        agent["department_id"] = None
        warnings.append(ImportWarning(
            entity_type="agent",
            entity_name=agent_name,
            field="department_id",
            message="Cleared instance-specific department_id",
        ))

    config = agent.get("config") or {}
    _strip_config_secrets(config, agent_name, warnings)
    _clear_instance_config_keys(config, agent_name, warnings)
    _sanitize_skills(config, agent_name, warnings)
    _sanitize_nested_approval_configs(config, agent_name, warnings)
    _sanitize_nested_gate_config(config, agent_name, warnings)
    agent["config"] = config

    return agent, warnings


def _strip_config_secrets(
    config: dict[str, Any],
    entity_name: str,
    warnings: list[ImportWarning],
) -> None:
    """Null out any secret fields found at the top level of config."""
    for key in _SENSITIVE_NODE_CONFIG_KEYS:
        if config.get(key):
            config[key] = None
            warnings.append(ImportWarning(
                entity_type="node",
                entity_name=entity_name,
                field=f"config.{key}",
                message=f"Stripped secret field '{key}'",
            ))

    llm_config = config.get("llm_config")
    if isinstance(llm_config, dict):
        llm = llm_config.get("llm")
        if isinstance(llm, dict) and llm.get("api_key"):
            llm["api_key"] = None
            warnings.append(ImportWarning(
                entity_type="node",
                entity_name=entity_name,
                field="config.llm_config.llm.api_key",
                message="Stripped LLM API key",
            ))


def _clear_instance_config_keys(
    config: dict[str, Any],
    entity_name: str,
    warnings: list[ImportWarning],
) -> None:
    """Clear instance-specific keys from node/agent config."""
    for key in _INSTANCE_SPECIFIC_CONFIG_KEYS:
        val = config.get(key)
        if val:
            if isinstance(val, list):
                config[key] = []
            else:
                config[key] = None
            warnings.append(ImportWarning(
                entity_type="node",
                entity_name=entity_name,
                field=f"config.{key}",
                message=f"Cleared instance-specific '{key}'",
            ))


def _sanitize_skills(
    config: dict[str, Any],
    entity_name: str,
    warnings: list[ImportWarning],
) -> None:
    """Strip secrets from skill/tool definitions embedded in config."""
    skills = config.get("skills")
    if not isinstance(skills, list):
        return
    for skill in skills:
        if not isinstance(skill, dict):
            continue
        skill_name = skill.get("name", "unknown")
        if isinstance(url := skill.get("url"), str) and (plain := plain_address(url)) != url:
            skill["url"] = plain
            warnings.append(ImportWarning(
                entity_type="node",
                entity_name=entity_name,
                field=f"config.skills[{skill_name}].url",
                message=f"Shortened the address of skill '{skill_name}' to what holds no secret",
            ))
        for key in ("api_key", *ONLY_OF_SAVED_TOOLS):
            if skill.get(key):
                skill[key] = None
                warnings.append(ImportWarning(
                    entity_type="node",
                    entity_name=entity_name,
                    field=f"config.skills[{skill_name}].{key}",
                    message=f"Stripped {'API key' if key == 'api_key' else key} from skill '{skill_name}'",
                ))


def plain_address(url: str) -> str:
    """Without what can hold a secret: the query, the fragment, a user and a password. Empty for what is no address."""
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return ""
    return urlunsplit((parts.scheme, parts.netloc.rpartition("@")[2], parts.path, "", ""))


def _sanitize_nested_approval_configs(
    config: dict[str, Any],
    entity_name: str,
    warnings: list[ImportWarning],
) -> None:
    """Clear instance-specific IDs inside skill_approval_configs."""
    approval_cfgs = config.get("skill_approval_configs")
    if not isinstance(approval_cfgs, dict):
        return
    for skill_id, acfg in approval_cfgs.items():
        if not isinstance(acfg, dict):
            continue
        for key in ("slack_channel_id", "slack_bot_id", "operational_role_id"):
            if acfg.get(key):
                acfg[key] = None
                warnings.append(ImportWarning(
                    entity_type="node",
                    entity_name=entity_name,
                    field=f"config.skill_approval_configs.{skill_id}.{key}",
                    message=f"Cleared instance-specific '{key}' in approval config",
                ))


def _sanitize_nested_gate_config(
    config: dict[str, Any],
    entity_name: str,
    warnings: list[ImportWarning],
) -> None:
    """Clear instance-specific IDs inside gate_config (supervisor nodes)."""
    gate = config.get("gate_config")
    if not isinstance(gate, dict):
        return
    for key in ("slack_channel_id", "slack_bot_id", "operational_role_id"):
        if gate.get(key):
            gate[key] = None
            warnings.append(ImportWarning(
                entity_type="node",
                entity_name=entity_name,
                field=f"config.gate_config.{key}",
                message=f"Cleared instance-specific '{key}' in gate config",
            ))
