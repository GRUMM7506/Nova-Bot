import re
import json
import logging
from telegram import Update
from telegram.ext import ContextTypes
from telegram.constants import ChatAction

logger = logging.getLogger(__name__)


def build_poll_from_text(text: str) -> tuple[str, list[str], bool, bool, str, int | None] | None:
    raw = text.strip()
    lowered = raw.lower()
    is_anonymous = "--anon" in raw
    allows_multiple_answers = "--multi" in raw
    raw = raw.replace("--anon", "").replace("--multi", "").strip()

    if "🏀" in raw or "баскет" in lowered or "баскетбол" in lowered:
        return "Кто завтра идёт на баскет?", ["Иду", "Не иду"], False, False, "regular", None

    if "|" in raw:
        parts = [part.strip(" :—-") for part in raw.split("|") if part.strip(" :—-")]
        if len(parts) >= 3:
            question = re.sub(
                r"(?i).*(?:создай|сделай|запусти|открой|придумай)\s+опрос(?:ник)?\s*:?", "", parts[0]
            ).strip()
            return (
                question[:300] or parts[0][:300],
                [option[:100] for option in parts[1:11]],
                is_anonymous,
                allows_multiple_answers,
                "regular",
                None,
            )

    question = re.sub(r"(?i).*(?:создай|сделай|запусти|открой)\s+опрос(?:ник)?\s*:?", "", raw).strip()
    question = question.strip(" :—-") or "Голосуем?"
    return question[:300], ["Да", "Нет"], is_anonymous, allows_multiple_answers, "regular", None


def parse_poll_json(text: str) -> tuple[str, list[str], int] | None:
    cleaned = text.strip()
    match = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
    if match:
        cleaned = match.group(0)

    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError:
        return None

    question = str(data.get("question", "")).strip()[:300]
    options = [str(option).strip()[:100] for option in data.get("options", []) if str(option).strip()]
    correct_option_id = data.get("correct_option_id", data.get("correct"))
    try:
        correct_option_id = int(correct_option_id)
    except (TypeError, ValueError):
        correct_option_id = 0

    if not question or len(options) < 2:
        return None
    correct_option_id = max(0, min(correct_option_id, len(options) - 1))
    return question, options[:10], correct_option_id


def is_generated_poll_request(text: str) -> bool:
    lowered = text.lower()
    return (
        ("опрос" in lowered or "опросник" in lowered or "тест" in lowered)
        and any(word in lowered for word in ("придумай", "сгенерируй", "составь"))
    )


def is_poll_request(text: str) -> bool:
    lowered = text.lower()
    return (
        ("опрос" in lowered or "опросник" in lowered)
        and any(word in lowered for word in ("создай", "сделай", "запусти", "открой", "придумай"))
    ) or "🏀" in text


async def send_poll_from_request(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    text: str,
    ai_provider
) -> bool:
    if is_generated_poll_request(text):
        await context.bot.send_chat_action(chat_id=update.effective_chat.id, action=ChatAction.TYPING)
        generated_poll = await ai_provider.generate_quiz_poll(text)
        if generated_poll:
            question, options, correct_option_id = generated_poll
            await context.bot.send_poll(
                chat_id=update.effective_chat.id,
                question=question,
                options=options,
                type="quiz",
                correct_option_id=correct_option_id,
                is_anonymous=False,
            )
            return True
        await update.message.reply_text(
            "Не смог придумать тест-опрос: ИИ не вернул понятный JSON. Попробуй ещё раз."
        )
        return True

    poll = build_poll_from_text(text)
    if not poll:
        return False

    question, options, is_anonymous, allows_multiple_answers, poll_type, correct_option_id = poll
    try:
        poll_kwargs = {
            "chat_id": update.effective_chat.id,
            "question": question,
            "options": options,
            "is_anonymous": is_anonymous,
            "allows_multiple_answers": allows_multiple_answers,
            "type": poll_type,
        }
        if poll_type == "quiz" and correct_option_id is not None:
            poll_kwargs["correct_option_id"] = correct_option_id

        await context.bot.send_poll(**poll_kwargs)
        return True
    except Exception as e:
        logger.error(f"Ошибка создания опроса из сообщения: {e}")
        await update.message.reply_text(f"❌ Не получилось создать опрос: {e}")
        return True
