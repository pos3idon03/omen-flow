"""Phoenix Integration: exports traces and evaluations to Phoenix for deep analysis.

Dual-mode approach:
- In-app evaluation engine provides real-time results (trace_evaluator.py)
- This module exports trace data and evaluation annotations to Phoenix
  for persistent trace visualization and historical analysis.
"""

from __future__ import annotations

import os
from typing import Any

from app.features.tracing.tracing_projects import project_scope
from app.utils.logger import get_logger

logger = get_logger(__name__)

PHOENIX_API_URL = os.environ.get("PHOENIX_API_URL", "http://phoenix:6006")
PHOENIX_ENABLED = os.environ.get("PHOENIX_ENABLED", "true").lower() in ("true", "1", "yes")


def get_simulator_project_name(entity_name: str, entity_id: str) -> str:
    """Generate a Phoenix project name for simulator traces."""
    safe_name = entity_name.lower().replace(" ", "-")[:20]
    id_short = entity_id[:8] if entity_id else "unknown"
    return f"sim-{safe_name}-{id_short}"


async def export_run_to_phoenix(
    run_data: dict[str, Any],
    entity_name: str,
    entity_id: str,
) -> str | None:
    """Export a simulator run's trace data to Phoenix as annotations.

    Creates spans in a dedicated simulator project so they appear
    in the Phoenix UI for deep inspection.

    Returns the Phoenix project name if export was successful.
    """
    if not PHOENIX_ENABLED:
        logger.debug("Phoenix disabled — skipping simulator trace export")
        return None

    project_name = get_simulator_project_name(entity_name, entity_id)

    try:
        results = run_data.get("results", [])
        eval_results = run_data.get("eval_results", {})
        static_analysis = run_data.get("static_analysis")

        annotations = _build_annotations(results, eval_results, static_analysis)

        await _push_annotations_to_phoenix(project_name, annotations)

        logger.info(
            "Exported simulator run to Phoenix project '%s' (%d annotations)",
            project_name, len(annotations),
        )
        return project_name

    except Exception as exc:
        logger.warning("Failed to export simulator run to Phoenix: %s", type(exc).__name__)
        return None


def _build_annotations(
    results: list[dict[str, Any]],
    eval_results: dict[str, Any],
    static_analysis: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    """Build Phoenix-compatible annotation payloads from run results."""
    annotations: list[dict[str, Any]] = []

    for idx, scenario in enumerate(results):
        annotation = {
            "name": f"scenario_{idx}",
            "annotator_kind": "HUMAN",
            "label": "PASS" if scenario.get("passed") else "FAIL",
            "score": scenario.get("eval_score", 0.0),
            "explanation": f"Scenario {idx}: {scenario.get('input_message', '')[:80]}",
            "metadata": {
                "latency_s": scenario.get("latency_s", 0),
                "tool_count": len(scenario.get("traces", [])),
                "tool_sequence": scenario.get("tool_sequence", []),
            },
        }
        annotations.append(annotation)

    per_scenario_evals = eval_results.get("per_scenario", [])
    for idx, eval_data in enumerate(per_scenario_evals):
        if not eval_data:
            continue
        for result in eval_data.get("results", []):
            annotations.append({
                "name": f"eval_{result.get('evaluator_type', 'unknown')}_{idx}",
                "annotator_kind": "LLM",
                "label": "PASS" if result.get("passed") else "FAIL",
                "score": result.get("score", 0.0),
                "explanation": result.get("explanation", ""),
                "metadata": result.get("details", {}),
            })

    if static_analysis:
        for issue in static_analysis.get("issues", []):
            annotations.append({
                "name": f"static_{issue.get('category', 'unknown')}",
                "annotator_kind": "CODE",
                "label": issue.get("severity", "info").upper(),
                "score": 0.0 if issue.get("severity") == "error" else 0.5,
                "explanation": issue.get("message", ""),
                "metadata": issue.get("details", {}),
            })

    return annotations


async def _push_annotations_to_phoenix(
    project_name: str,
    annotations: list[dict[str, Any]],
) -> None:
    """Push annotations to Phoenix via GraphQL API.

    Uses the same Phoenix GraphQL endpoint that llm_judge.py uses.
    If Phoenix is unreachable, the failure is logged but not raised.
    """
    if not annotations:
        return

    try:
        import httpx

        mutation = """
        mutation CreateAnnotations($projectName: String!, $annotations: [AnnotationInput!]!) {
            createAnnotations(input: {projectName: $projectName, annotations: $annotations}) {
                annotations {
                    id
                }
            }
        }
        """

        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(
                f"{PHOENIX_API_URL}/graphql",
                json={
                    "query": mutation,
                    "variables": {
                        "projectName": project_name,
                        "annotations": annotations,
                    },
                },
            )
            if resp.status_code != 200:
                logger.warning(
                    "Phoenix annotation push returned %d",
                    resp.status_code,
                )
    except ImportError:
        logger.debug("httpx not available — skipping Phoenix annotation push")
    except Exception as exc:
        logger.warning("Phoenix annotation push failed: %s", type(exc).__name__)


async def get_health_score_from_phoenix(
    entity_name: str,
    entity_id: str,
) -> dict[str, Any] | None:
    """Fetch the latest health score from Phoenix for an entity.

    Queries Phoenix for recent annotations and computes a health
    summary. Returns None if Phoenix is unavailable.
    """
    if not PHOENIX_ENABLED:
        return None

    project_name = get_simulator_project_name(entity_name, entity_id)

    try:
        import httpx

        query = """
        query GetProjectAnnotations($projectName: String!) {
            project(name: $projectName) {
                annotations(first: 100) {
                    edges {
                        node {
                            name
                            label
                            score
                        }
                    }
                }
            }
        }
        """

        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(
                f"{PHOENIX_API_URL}/graphql",
                json={
                    "query": query,
                    "variables": {"projectName": project_name},
                },
            )
            if resp.status_code != 200:
                return None

            data = resp.json()
            project_data = data.get("data", {}).get("project")
            if not project_data:
                return None

            edges = project_data.get("annotations", {}).get("edges", [])
            if not edges:
                return None

            scores = [e["node"]["score"] for e in edges if e["node"].get("score") is not None]
            labels = [e["node"]["label"] for e in edges if e["node"].get("label")]

            pass_count = sum(1 for l in labels if l == "PASS")
            total = len(labels)

            return {
                "phoenix_project": project_name,
                "avg_score": round(sum(scores) / len(scores), 4) if scores else 0.0,
                "pass_rate": round(pass_count / total, 4) if total else 0.0,
                "total_annotations": len(edges),
            }

    except Exception as exc:
        logger.debug("Phoenix health score fetch failed: %s", type(exc).__name__)
        return None
