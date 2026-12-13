"""What a request carries when its text may answer a question of a paused run."""

from typing import Optional

from pydantic import BaseModel, Field


class AnswerRequest(BaseModel):
    """Base of every request with which a person sends a message or an answer."""

    interrupt_id: Optional[str] = Field(
        None,
        description=(
            "The interrupt_id of the question on the screen that this answers. Without it an action that waits "
            "for an answer can only be rejected. Omit it when no question is shown."
        ),
    )
