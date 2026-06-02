import re
import logging
from datetime import datetime, timedelta
from src import config
from src.services.web_search import fetch_page_text
from src.services.chat_logger import read_relevant_chat_log

logger = logging.getLogger(__name__)


def is_schedule_question(text: str) -> bool:
    lowered = text.lower()
    return "распис" in lowered and any(
        word in lowered for word in ("завтра", "сегодня", "пар", "занят", "урок")
    )


def extract_schedule_day(schedule_text: str, target_date: datetime) -> str:
    months = {
        1: "января", 2: "февраля", 3: "марта", 4: "апреля",
        5: "мая", 6: "июня", 7: "июля", 8: "августа",
        9: "сентября", 10: "октября", 11: "ноября", 12: "декабря",
    }
    weekdays = (
        "понедельник", "вторник", "среда", "четверг",
        "пятница", "суббота", "воскресенье",
    )
    weekday_pattern = "|".join(weekdays)
    month_pattern = "|".join(months.values())
    date_marker = f"{target_date.day} {months[target_date.month]} {target_date.year}"
    start_match = re.search(rf"(?:{weekday_pattern})\s+{re.escape(date_marker)}", schedule_text, flags=re.IGNORECASE)
    if not start_match:
        start_match = re.search(re.escape(date_marker), schedule_text, flags=re.IGNORECASE)
    if not start_match:
        return ""

    next_match = re.search(
        rf"\s(?:{weekday_pattern})\s+\d{{1,2}}\s+(?:{month_pattern})\s+\d{{4}}",
        schedule_text[start_match.end():],
        flags=re.IGNORECASE,
    )
    end = start_match.end() + next_match.start() if next_match else min(len(schedule_text), start_match.start() + 1800)
    day_text = schedule_text[start_match.start():end]
    day_text = re.sub(r"(\d\s+\d{2}:\d{2}‑\d{2}:\d{2})(?=\s+\1)", "", day_text)
    return day_text.strip()


async def build_schedule_context(chat_id: int, query: str) -> str:
    target_date = datetime.now()
    if "завтра" in query.lower():
        target_date += timedelta(days=1)
    target_date_iso = target_date.strftime("%Y-%m-%d")
    parts = [
        f"Целевая дата по локальной дате сервера: {target_date_iso}.",
        "Это вопрос именно про учебное расписание/пары. Не спрашивай, какое расписание имеется в виду.",
    ]

    found_schedule_source = False
    for url in config.SCHEDULE_URLS:
        page_text = await fetch_page_text(url)
        if page_text:
            found_schedule_source = True
            day_schedule = extract_schedule_day(page_text, target_date)
            if day_schedule:
                parts.append(f"Расписание на нужный день из источника {url}:\n{day_schedule}")
            else:
                parts.append(f"Источник расписания: {url}\n{page_text}")

    if config.SCHEDULE_URLS and not found_schedule_source:
        parts.append(
            "Ссылки на расписание настроены, но страницы не удалось прочитать. "
            "Скажи пользователю, что источник может быть динамическим/закрытым, и нужна прямая HTML/PDF/таблица-ссылка."
        )
    elif not config.SCHEDULE_URLS:
        parts.append(
            "Источник расписания не настроен в SCHEDULE_URLS. "
            "Скажи пользователю добавить ссылку на расписание в bot.py."
        )

    homework_context = read_relevant_chat_log(chat_id, f"{query} дз домашка задание")
    if homework_context:
        parts.append(f"Упоминания ДЗ/заданий из логов чата:\n{homework_context}")

    return "\n\n".join(parts)
