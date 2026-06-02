import re
import logging

logger = logging.getLogger(__name__)

CUSTOM_COMMAND_TRIGGERS = [
    "ping",
    "бот ping",
    "тест",
    "бот тест",
]

CUSTOM_COMMAND_REPLIES = [
    "pong",
    "pong",
    "Шаблонный обработчик работает. Автор: {author}",
    "Шаблонный обработчик работает. Автор: {author}",
]


def build_custom_command_reply(text: str, author: str = "") -> str | None:
    if len(CUSTOM_COMMAND_TRIGGERS) != len(CUSTOM_COMMAND_REPLIES):
        logger.warning("CUSTOM_COMMAND_TRIGGERS and CUSTOM_COMMAND_REPLIES length mismatch")

    lowered = text.lower().strip()

    # Check if text starts with any trigger first (allow additional args like a target)
    for trigger, reply in zip(CUSTOM_COMMAND_TRIGGERS, CUSTOM_COMMAND_REPLIES):
        trigger_lower = trigger.lower().strip()
        if lowered.startswith(trigger_lower):
            # Only parse target if trigger matched
            cleaned = text.strip(" ,:")
            # Try to find a target immediately after the trigger text
            pattern = rf"{re.escape(trigger)}\b\s*(?P<target>@?\w+)"
            match = re.search(pattern, cleaned, flags=re.IGNORECASE)

            if not match:
                # Fallback: try to find the first @username or word token in the message
                fallback = re.search(r"(?P<target>@?\w+)", cleaned)
                if not fallback:
                    logger.debug("Trigger '%s' matched but no target found in text: '%s'", trigger, text)
                    return "Кого трахнуть? Напиши, например: `трахни @username`"
                target = fallback.group("target").strip(" :,-")
            else:
                target = match.group("target").strip(" :,-")

            if not target:
                return "Кого трахнуть? Напиши, например: `трахни @username`"

            return reply.format(author=author, text=text, trigger=trigger, target=target)

    return None
