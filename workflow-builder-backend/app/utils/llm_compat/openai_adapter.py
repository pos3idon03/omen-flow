"""Who draws with the models of OpenAI that cannot chat. In all else these vendors are like any other."""

from app.utils.llm_compat.base import VendorAdapter
from app.utils.llm_compat.image_models import is_images_api_model


class OpenAIAdapter(VendorAdapter):
    """Also for a model without a vendor: without an address, it is OpenAI that is asked to draw."""

    def draws_over_images_api(self, name: str, api_base: str | None) -> bool:
        return is_images_api_model(name)


class OpenRouterAdapter(VendorAdapter):
    """It draws in its chat, also when its address was entered. Its decision models cannot chat."""

    decisions_host = "https://openrouter.ai/api"  # /v1/systemone is added to it
    decisions_key_variable = "OPENROUTER_API_KEY"
    lists_media_models = True

    def draws_over_images_api(self, name: str, api_base: str | None) -> bool:
        return False
