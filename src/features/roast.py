import re
import random

ROAST_TRIGGERS = (
    "прожарь", "заовни", "уничтожь", "разнеси", "казни", "накажи",
    "roast", "own",
)

ROAST_TEMPLATES = [
    "{target} официально получил критический урон по самолюбию. Рекомендую перезагрузить личность и попробовать зайти в чат заново.",
    "{target} был признан главным багом этого чата. Фикса пока нет, только сочувствие и строгий code review характера.",
    "{target} словил публичный debuff на харизму. Длительность: до следующего нормального сообщения.",
    "{target} настолько уверенно вошел в чат, что здравый смысл тихо вышел через запасной выход.",
    "{target} отправлен на внеплановую переустановку репутации. Прогресс: 1%, ошибок: слишком много.",
]


def build_roast_reply(text: str) -> str | None:
    cleaned = text.strip(" ,:")
    trigger_pattern = "|".join(re.escape(trigger) for trigger in ROAST_TRIGGERS)
    match = re.search(
        rf"^(?:@\w+\s+)?(?:бот\s+)?(?P<trigger>{trigger_pattern})\s+(?P<target>@?\w+)",
        cleaned,
        flags=re.IGNORECASE
    )
    if not match:
        return None

    target = match.group("target").strip(" :,-")
    if not target:
        return "Кого прожарить? Напиши, например: `прожарь @username`"

    template = random.choice(ROAST_TEMPLATES)
    return template.format(target=target)
