"""Regression detection by comparing evaluation run summaries against a baseline."""

from typing import Any

from app.utils.logger import get_logger

logger = get_logger(__name__)

_TRACKED_METRICS = [
    "avg_graph_faithfulness",
    "avg_vector_faithfulness",
    "avg_graph_recall",
    "avg_graph_mrr",
    "avg_graph_ndcg",
    "avg_vector_recall",
    "avg_vector_mrr",
    "avg_vector_ndcg",
]

DEFAULT_THRESHOLD = 0.05


def detect_regressions(
    current_summary: dict[str, Any],
    baseline_summary: dict[str, Any] | None,
    *,
    threshold: float = DEFAULT_THRESHOLD,
) -> list[dict[str, Any]]:
    """Compare *current_summary* against *baseline_summary*.

    Returns a list of regression alerts for metrics that dropped by
    more than *threshold* (absolute).  Returns an empty list when no
    baseline exists.
    """
    if not baseline_summary:
        return []

    alerts: list[dict[str, Any]] = []
    for metric in _TRACKED_METRICS:
        baseline_val = baseline_summary.get(metric)
        current_val = current_summary.get(metric)
        if baseline_val is None or current_val is None:
            continue
        try:
            b = float(baseline_val)
            c = float(current_val)
        except (TypeError, ValueError):
            continue

        delta = c - b
        if delta < -threshold:
            alerts.append({
                "metric": metric,
                "baseline_value": round(b, 4),
                "current_value": round(c, 4),
                "delta": round(delta, 4),
            })

    if alerts:
        logger.warning(
            "Regression detected: %d metrics dropped vs baseline", len(alerts),
        )
    return alerts
