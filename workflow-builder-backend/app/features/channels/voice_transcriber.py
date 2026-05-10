"""Voice transcription using OpenAI Whisper via LiteLLM."""

import io
import os
from typing import BinaryIO

from app.utils.logger import get_logger

logger = get_logger(__name__)

WHISPER_MODEL = os.getenv("WHISPER_MODEL", "whisper-1")


async def transcribe_audio(file_bytes: bytes, filename: str) -> str:
    """Transcribe an audio file and return the text.

    Uses ``litellm.atranscription`` which wraps OpenAI's Whisper API.
    Requires ``OPENAI_API_KEY`` to be set in the environment.
    """
    try:
        import litellm

        file_obj: BinaryIO = io.BytesIO(file_bytes)
        file_obj.name = filename

        response = await litellm.atranscription(
            model=WHISPER_MODEL,
            file=file_obj,
        )
        text = getattr(response, "text", "")
        logger.info(
            "Transcribed %s: %d chars", filename, len(text),
        )
        return text
    except Exception as e:
        logger.error("Voice transcription failed for %s: %s", filename, e)
        return f"[Transcription failed for {filename}: {e}]"
