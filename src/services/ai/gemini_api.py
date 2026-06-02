import httpx
import logging
from src import config
from src.services.ai.base import BaseAIProvider
from src.features import polls

logger = logging.getLogger(__name__)


class GeminiProvider(BaseAIProvider):
    def _build_system_prompt(self, role: str, is_short: bool) -> str:
        prompt = role + config.FORMATTING_INSTRUCTIONS
        if is_short:
            prompt += "\n\nТекущее сообщение очень короткое — отвечай кратко и по-человечески, без лишних слов."
        return prompt

    async def ask_lm(
        self,
        role: str,
        history: list[dict],
        is_short: bool = False,
        image_base64: str | None = None
    ) -> str:
        system = self._build_system_prompt(role, is_short)
        messages = [{"role": "system", "content": system}]
        messages.extend([dict(msg) for msg in history])

        if image_base64 and messages:
            last_user_msg_idx = None
            for i in range(len(messages) - 1, -1, -1):
                if messages[i].get("role") == "user":
                    last_user_msg_idx = i
                    break

            if last_user_msg_idx is not None:
                content = messages[last_user_msg_idx].get("content", "")
                if isinstance(content, str):
                    messages[last_user_msg_idx]["content"] = [
                        {"type": "text", "text": content if content else "Что на этой картинке?"},
                        {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{image_base64}"}}
                    ]

        url = "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
        headers = {
            "Authorization": f"Bearer {config.GEMINI_API_KEY}",
            "Content-Type": "application/json"
        }
        payload = {
            "model": config.GEMINI_MODEL,
            "messages": messages,
            "temperature": config.TEMPERATURE,
            "max_tokens": config.MAX_TOKENS,
            "stream": False,
        }

        if not config.GEMINI_API_KEY:
            return "⚠️ *Gemini API Key не задан!*\n\nПожалуйста, укажите `GEMINI_API_KEY` в файле `.env`."

        try:
            async with httpx.AsyncClient(timeout=120.0) as client:
                resp = await client.post(url, headers=headers, json=payload)
                resp.raise_for_status()
                data = resp.json()
                choice = data["choices"][0]
                text = choice["message"]["content"].strip()

                if choice.get("finish_reason") == "length":
                    text += "\n\n⚠️ _Ответ обрезан — достигнут лимит токенов. Уточни вопрос или попроси продолжить._"

                return text

        except httpx.HTTPStatusError as e:
            logger.error(f"Gemini API error status {e.response.status_code}: {e.response.text}")
            return f"❌ Ошибка Gemini API ({e.response.status_code}): `{e.response.text}`"
        except Exception as e:
            logger.error(f"Gemini error: {e}")
            return f"❌ Ошибка подключения к Gemini: `{e}`"

    async def generate_quiz_poll(self, text: str) -> tuple[str, list[str], int] | None:
        prompt = (
            "Создай один Telegram quiz-опрос по просьбе пользователя. "
            "Не задавай уточняющих вопросов. Верни только JSON без Markdown. "
            "Формат: {\"question\":\"...\",\"options\":[\"...\",\"...\",\"...\",\"...\"],\"correct_option_id\":0}. "
            "Вопрос до 300 символов, варианты до 100 символов. "
            "correct_option_id - индекс правильного ответа с нуля.\n\n"
            f"Просьба пользователя: {text}"
        )
        url = "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
        headers = {
            "Authorization": f"Bearer {config.GEMINI_API_KEY}",
            "Content-Type": "application/json"
        }
        payload = {
            "model": config.GEMINI_MODEL,
            "messages": [
                {"role": "system", "content": "Ты составляешь короткие тестовые опросы для Telegram и отвечаешь только валидным JSON."},
                {"role": "user", "content": prompt},
            ],
            "temperature": 0.8,
            "max_tokens": 700,
            "stream": False,
        }

        if not config.GEMINI_API_KEY:
            return None

        try:
            async with httpx.AsyncClient(timeout=60.0) as client:
                resp = await client.post(url, headers=headers, json=payload)
                resp.raise_for_status()
                data = resp.json()
                content = data["choices"][0]["message"]["content"]
                return polls.parse_poll_json(content)
        except Exception as e:
            logger.error(f"Ошибка генерации quiz-опроса через Gemini: {e}")
            return None
