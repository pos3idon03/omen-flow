"""Puts each span into the Phoenix project of its ``project_scope``. Phoenix reads the project from the resource of a span."""

from typing import Any

from openinference.semconv.resource import ResourceAttributes
from opentelemetry import trace
from opentelemetry.context import Context
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import SpanProcessor

from app.features.tracing.tracing_projects import current_project


class ProjectOfScope(SpanProcessor):
    def on_start(self, span: Any, parent_context: Context | None = None) -> None:
        project = current_project()
        if project is None:  # a thread that knows no scope: then as its parent, or the default of the provider
            parent = getattr(trace.get_current_span(parent_context), "resource", None)
            project = parent and parent.attributes.get(ResourceAttributes.PROJECT_NAME)
        if project:
            span._resource = span.resource.merge(Resource({ResourceAttributes.PROJECT_NAME: project}))
