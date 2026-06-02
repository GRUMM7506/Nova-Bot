import os
import re
import logging
from datetime import datetime
from telegram import Update
from src import config

logger = logging.getLogger(__name__)


def get_chat_log_path(chat_id: int) -> str:
    return os.path.join("chat_logs", f"chat_{chat_id}.log")


def log_incoming_message(update: Update, text: str, has_photo: bool):
    """Логирует абсолютно все входящие сообщения в отдельные файлы для каждого чата."""
    msg = update.message
    if not msg:
        return

    chat = update.effective_chat
    chat_id = chat.id
    is_group = chat.type in ("group", "supergroup")

    # Создаем папку chat_logs, если её еще нет
    os.makedirs("chat_logs", exist_ok=True)
    filename = get_chat_log_path(chat_id)

    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    chat_type = f"GROUP ({chat.title})" if is_group else "PRIVATE"

    user = msg.from_user
    user_name = user.first_name or "Без имени"
    if user.last_name:
        user_name += f" {user.last_name}"
    username = f"@{user.username}" if user.username else "без юзернейма"

    photo_mark = " [ФОТО]" if has_photo else ""
    log_entry = f"[{timestamp}] [{chat_type}] {user_name} ({username}): {text}{photo_mark}\n"

    try:
        with open(filename, "a", encoding="utf-8") as f:
            f.write(log_entry)
    except Exception as e:
        logger.error(f"Ошибка записи лога для чата {chat_id}: {e}")


def extract_search_terms(text: str) -> list[str]:
    """Берём значимые слова из вопроса, чтобы найти похожие старые сообщения."""
    stop_words = {
        "что", "кто", "где", "когда", "как", "какой", "какая", "какие", "почему",
        "зачем", "это", "тот", "там", "тут", "про", "для", "или", "мне", "нам",
        "меня", "тебя", "его", "её", "они", "она", "оно", "был", "была", "были",
        "скажи", "напомни", "найди", "вспомни", "сообщения", "сообщениях", "чате",
        "старых", "раньше", "писали", "говорили", "обсуждали", "бот", "nova",
    }
    words = re.findall(r"[a-zA-Zа-яА-ЯёЁ0-9_@#-]{2,}|[+✅👍🏀]", text.lower())
    terms = [word for word in words if word not in stop_words]
    return list(dict.fromkeys(terms))[:8]


def read_relevant_chat_log(chat_id: int, query: str) -> str:
    """
    Достаём из файла чата строки, которые могут относиться к вопросу.
    Если совпадений мало, добавляем последние сообщения как общий фон.
    """
    filename = get_chat_log_path(chat_id)
    if not os.path.exists(filename):
        return ""

    try:
        with open(filename, "r", encoding="utf-8") as f:
            lines = f.readlines()[-config.LOG_SEARCH_LIMIT:]
    except Exception as e:
        logger.error(f"Ошибка чтения лога для чата {chat_id}: {e}")
        return ""

    terms = extract_search_terms(query)
    scored_lines: list[tuple[int, int, str]] = []
    for index, line in enumerate(lines):
        lower_line = line.lower()
        score = sum(1 for term in terms if term in lower_line)
        if score:
            scored_lines.append((score, index, line.strip()))

    selected = [
        line for _, _, line in sorted(scored_lines, key=lambda item: (-item[0], -item[1]))[:config.LOG_CONTEXT_LINES]
    ]
    if len(selected) < 5:
        selected.extend(line.strip() for line in lines[-config.LOG_CONTEXT_LINES:])

    unique_lines = list(dict.fromkeys(line for line in selected if line))
    return "\n".join(unique_lines[-config.LOG_CONTEXT_LINES:])


def read_recent_chat_log(chat_id: int, limit: int = config.LOG_CONTEXT_LINES) -> str:
    filename = get_chat_log_path(chat_id)
    if not os.path.exists(filename):
        return ""

    try:
        with open(filename, "r", encoding="utf-8") as f:
            lines = f.readlines()[-limit:]
    except Exception as e:
        logger.error(f"Ошибка чтения последних строк лога для чата {chat_id}: {e}")
        return ""

    return "\n".join(line.strip() for line in lines if line.strip())


def get_seen_chat_participants(chat_id: int, limit: int = 80) -> list[str]:
    filename = get_chat_log_path(chat_id)
    if not os.path.exists(filename):
        return []

    try:
        with open(filename, "r", encoding="utf-8") as f:
            lines = f.readlines()[-config.LOG_SEARCH_LIMIT:]
    except Exception as e:
        logger.error(f"Ошибка чтения участников из лога для чата {chat_id}: {e}")
        return []

    participants: dict[str, str] = {}
    pattern = re.compile(r"^\[[^\]]+\] \[[^\]]+\] (?P<name>.+?) \((?P<username>[^)]*)\):")
    for line in lines:
        match = pattern.match(line)
        if not match:
            continue
        name = match.group("name").strip()
        username = match.group("username").strip()
        label = f"{name} ({username})" if username and username != "без юзернейма" else name
        participants[label.lower()] = label

    return list(participants.values())[-limit:]


def should_use_chat_log_context(text: str) -> bool:
    lowered = text.lower()
    real_triggers = (
        "в лог", "из лог", "стар", "раньше", "до этого", "писал", "писали", "говорил", "говорили",
        "обсуждал", "обсуждали", "напомни", "вспомни", "найди", "кто сказал", "что сказал",
        "кто поставил", "сколько человек", "кто я", "кто мы", "истори", "сообщени", "в чате",
        "участник", "участники", "кто тут", "кто здесь", "кто в группе", "+",
    )
    triggers = (
        "в лог", "из лог", "стар", "раньше", "до этого", "до этого",
        "писал", "писали", "говорил", "говорили", "обсуждал", "обсуждали",
        "напомни", "вспомни", "найди", "кто сказал", "что сказал",
        "кто поставил", "сколько человек", "кто я", "кто мы",
        "истори", "сообщени", "в чате", "+",
    )
    return any(trigger in lowered for trigger in real_triggers + triggers)


def is_participants_question(text: str) -> bool:
    lowered = text.lower()
    return any(word in lowered for word in ("участник", "участники", "люди", "кто в группе", "кто тут", "кто здесь"))


def is_plus_voters_question(text: str) -> bool:
    lowered = text.lower()
    return "+" in lowered and any(word in lowered for word in ("кто", "сколько", "назови", "поставил", "проголосовал"))


def get_plus_voters_from_log(chat_id: int) -> list[str]:
    filename = get_chat_log_path(chat_id)
    if not os.path.exists(filename):
        return []

    try:
        with open(filename, "r", encoding="utf-8") as f:
            lines = f.readlines()[-config.LOG_SEARCH_LIMIT:]
    except Exception as e:
        logger.error(f"Ошибка чтения плюсов из лога для чата {chat_id}: {e}")
        return []

    voters: dict[str, str] = {}
    last_non_empty_voters: dict[str, str] = {}
    pattern = re.compile(r"\]\s+\[[^]]+\]\s+(.+?)\s+\(([^)]*)\):\s*(.*)$")
    for line in lines:
        lowered = line.lower()
        if "опрос" in lowered or "опросник" in lowered:
            if voters:
                last_non_empty_voters = voters.copy()
            voters = {}
            continue

        match = pattern.search(line.strip())
        if not match:
            continue
        name, username, message = match.groups()
        if message.strip() == "+":
            voters[username or name] = f"{name} ({username})"

    return list((voters or last_non_empty_voters).values())
