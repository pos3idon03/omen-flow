"""Which models make images, told by their names: some vendors serve the same model."""

_IMAGES_API = ("gpt-image-", "dall-e")
_BEGINNINGS = (*_IMAGES_API, "imagen-")
_PARTS = ("image-preview", "image-generation")


def _base(model_name: str) -> str:
    return model_name.lower().split("/")[-1]


def is_image_generation_model(model_name: str) -> bool:
    """Whether the model makes images, in its chat or otherwise."""
    base = _base(model_name)
    return base.startswith(_BEGINNINGS) or base.endswith("-image") or any(part in base for part in _PARTS)


def is_images_api_model(model_name: str) -> bool:
    """Whether the model is one of OpenAI that is asked at ``/v1/images/generations`` and cannot chat."""
    return _base(model_name).startswith(_IMAGES_API)
