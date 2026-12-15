"""The embedding model of the memories, which is the one of the settings."""

from app.features.settings.settings_manager import get_system_embedding_model_string
from app.utils.errors import NoEmbeddingModelError


async def memory_embedding_model() -> str:
    """Raise ``NoEmbeddingModelError`` when the settings have none: no vendor is asked that nobody chose."""
    model = await get_system_embedding_model_string()
    if not model:
        raise NoEmbeddingModelError()
    return model
