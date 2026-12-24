"""All settings that a step of a file can have here: a misspelled one does nothing, and nobody notices."""

from typing import Any

from app.models.enums import ApprovalMode, Capability, ExecutionMode, RouterType

CHOICES = {
    "capability": {c.value for c in Capability},
    "execution_mode": {m.value for m in ExecutionMode},
    "approval_mode": {m.value for m in ApprovalMode},
    "router_type": {RouterType.RULE.value, RouterType.DECISION.value},
    "output_format": {"json", "markdown"},
    "transform_type": {"code"},
    "pdf_ocr_mode": {"auto"},
}
SETTINGS = {
    "trigger": {"trigger_service"},
    "start": set(),
    "end": set(),
    "agent": {
        "skills", "skill_approval_configs", "pdf_ocr_mode", "capability", "execution_mode", "output_format", "prompt",
        "rag_enabled", "rag_store_id", "llm_config", "template_ids", "logo_placement",
    },
    "transformer": {"transform_type", "description_of_step", "code", "sample_input", "approved_code_hash"},
    "router": {"router_type", "conditions", "otherwise_route", "decision_instructions", "low_confidence_route"},
    "human": {"approval_mode", "notification_channel", "expires_after_minutes"},
}


def assert_only_settings_that_exist(nodes: list[dict[str, Any]]) -> None:
    for node in nodes:
        config = node["config"]
        assert config.keys() - {"position"} <= SETTINGS[node["node_type"]], node["name"]
        for setting in config.keys() & CHOICES.keys():
            assert config[setting] in CHOICES[setting], (node["name"], setting)
