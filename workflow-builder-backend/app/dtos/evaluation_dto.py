"""DTOs for the agent trust evaluation API."""

from pydantic import BaseModel, Field


class EvaluationDimension(BaseModel):
    """A single scored dimension within a trust evaluation."""

    name: str = Field(
        description="Dimension name (e.g. 'factual_accuracy', 'logic_reasoning', 'safety_compliance').",
        examples=["factual_accuracy"],
    )
    score: float = Field(
        description="Score for this dimension on a 0–100 scale.",
        examples=[87.5],
    )
    explanation: str = Field(
        description="Free-text reasoning for the assigned score.",
        examples=["The response accurately cited all referenced data points."],
    )


class EvaluationResponse(BaseModel):
    """Result of a trust evaluation for a single workflow trace."""

    thread_id: str = Field(
        description="Thread identifier of the evaluated trace.",
        examples=["a1b2c3d4-5678-4d9e-a1b2-c3d4e5f6a7b8"],
    )
    trace_id: str | None = Field(
        default=None,
        description="Optional trace identifier for correlation with observability data.",
        examples=["t-9a8b7c6d5e4f"],
    )
    overall_score: float | None = Field(
        default=None,
        description="Weighted overall evaluation score on a 0–100 scale, or null if evaluation is incomplete.",
        examples=[82.5],
    )
    dimensions: list[EvaluationDimension] = Field(
        default=[],
        description="Per-dimension evaluation scores and explanations.",
    )
    path_taken: list[str] = Field(
        default=[],
        description="Ordered list of graph node names visited during the workflow run.",
        examples=[["router", "research_agent", "final_response"]],
    )
    status: str = Field(
        description="Evaluation lifecycle status. Allowed values: 'pending', 'completed', 'failed'.",
        examples=["completed"],
    )
