"""What a request carries when its run is a turn in a conversation that the server keeps."""

import uuid
from typing import Optional

from pydantic import Field

from app.dtos.answer_dto import AnswerRequest


class TurnRequest(AnswerRequest):
    """Base of every request that queues a run for a person."""

    conversation_id: Optional[uuid.UUID] = Field(
        None,
        description="The caller's chat conversation that keeps the question and the result. Without it only the events of the run have them",
    )
    message_id: Optional[uuid.UUID] = Field(
        None,
        description=(
            "A message of that conversation to go on in, such as a proposed workflow that is confirmed. One that waits for "
            "an answer or has one is refused, as an answer has a message of its own. Without it one is added"
        ),
    )
    request_id: Optional[uuid.UUID] = Field(
        None,
        description="Made by the client for one press of Send. A second request with it starts nothing and gets the first answer",
    )
