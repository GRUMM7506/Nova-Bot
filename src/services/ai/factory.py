import logging
from src import config
from src.services.ai.base import BaseAIProvider
from src.services.ai.lm_studio import LMStudioProvider
from src.services.ai.openai_api import OpenAIProvider
from src.services.ai.gemini_api import GeminiProvider

logger = logging.getLogger(__name__)


def get_ai_provider() -> BaseAIProvider:
    provider_name = config.AI_PROVIDER
    logger.info(f"Инициализация AI-провайдера: {provider_name}")
    if provider_name == "openai":
        return OpenAIProvider()
    elif provider_name == "gemini":
        return GeminiProvider()
    else:
        if provider_name != "lm_studio":
            logger.warning(
                f"Неизвестный AI-провайдер '{provider_name}'. Использую lm_studio по умолчанию."
            )
        return LMStudioProvider()
