from abc import ABC, abstractmethod


class BaseAIProvider(ABC):
    @abstractmethod
    async def ask_lm(
        self,
        role: str,
        history: list[dict],
        is_short: bool = False,
        image_base64: str | None = None
    ) -> str:
        """Sends chat history to LLM and returns the generated answer."""
        pass

    @abstractmethod
    async def generate_quiz_poll(self, text: str) -> tuple[str, list[str], int] | None:
        """Generates a quiz poll with options and a correct option ID from user text."""
        pass
