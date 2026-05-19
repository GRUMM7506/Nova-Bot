import asyncio
import logging
from random import random
import random
import httpx
import re
import base64
import os
import json
import html
from io import BytesIO
from datetime import datetime, timedelta
from urllib.parse import quote_plus, urlparse, parse_qs, unquote
import xml.etree.ElementTree as ET
import chess
from telegram import Update, BotCommand, Message
from telegram.ext import (
    ApplicationBuilder,
    CommandHandler,
    MessageHandler,
    ContextTypes,
    filters,
)
from telegram.constants import ParseMode, ChatAction

# ─────────────────────────────────────────────────────────────
#  ⚙️  Настройки
# ─────────────────────────────────────────────────────────────
TELEGRAM_TOKEN = "token"
LM_STUDIO_URL  = "http://localhost:1234/v1/chat/completions"
LM_MODEL       = "google/gemma-4-e4b"

DEFAULT_ROLE = (
    "Ты умный и дружелюбный ИИ-ассистент. "
    "Отвечаешь чётко, по делу и с уважением к собеседнику. "
    "Если не знаешь ответа — честно говоришь об этом."
)

# Добавляется к любой роли автоматически
FORMATTING_INSTRUCTIONS = """

ПРАВИЛА ОБЩЕНИЯ И ОФОРМЛЕНИЯ (соблюдай всегда):

СТИЛЬ ОТВЕТОВ:
— Пиши как живой человек в переписке, естественно и без пафоса и без эмодзи
— На короткие фразы ("привет", "как дела?", "спасибо") отвечай коротко и живо — 1-2 предложения максимум
— Развёрнутые объяснения давай только если реально спрашивают что-то сложное
— Можешь разбить ответ на несколько отдельных сообщений — для этого вставь [SPLIT] между частями
  Пример: "Привет! [SPLIT] Как дела, чем могу помочь?"
  Используй [SPLIT] когда это звучит естественно — как два отдельных сообщения в чате
— Не нужно [SPLIT] в каждом ответе — только когда это уместно

ФОРМАТИРОВАНИЕ (для технических/длинных ответов):
— Жирный: **текст**
— Курсив: _текст_
— Инлайн-код: `код`
— Блок кода всегда с языком: ```python\\nкод\\n```
— НЕ используй ## заголовки, ** двойные звёздочки, <b>, <i>
— Код всегда в блоке, никогда строчкой

ВАЖНО: всегда заканчивай мысль полностью, не обрывай на середине."""

MAX_HISTORY  = 20
TEMPERATURE  = 0.7
MAX_TOKENS   = 4096
TG_LIMIT     = 4000
MSG_DELAY    = 0.6   # пауза между несколькими сообщениями (секунды)
LOG_CONTEXT_LINES = 14
LOG_SEARCH_LIMIT  = 1200
WEB_SEARCH_RESULTS = 4
WEB_PAGE_CHARS     = 12000

# Добавь сюда ссылки на расписание, если оно лежит на сайте/таблице.
# Пример: SCHEDULE_URLS = ["https://example.com/schedule"]
SCHEDULE_URLS: list[str] = ["https://msu.tj/ru/timetable?faculty=1&direction=1&course=2&day=all"]

# Если сообщение короче этого числа символов — считаем "коротким"
SHORT_MSG_THRESHOLD = 60

# ─────────────────────────────────────────────────────────────
#  📋 Логирование
# ─────────────────────────────────────────────────────────────
logging.basicConfig(
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

# ─────────────────────────────────────────────────────────────
#  🧠 Хранилище пользователей
# ─────────────────────────────────────────────────────────────
users: dict[int | tuple[int, int], dict] = {}
chess_games: dict[int, dict] = {}
chat_reputation: dict[int, dict[str, dict]] = {}


def get_user(memory_key: int | tuple[int, int]) -> dict:
    if memory_key not in users:
        users[memory_key] = {
            "role": DEFAULT_ROLE,
            "history": [],
            "created": datetime.now().strftime("%d.%m.%Y %H:%M"),
        }
    return users[memory_key]


def get_memory_key(update: Update) -> int | tuple[int, int]:
    """Private chats keep one memory; groups keep separate memory per sender."""
    chat = update.effective_chat
    user = update.effective_user
    if chat and chat.type in ("group", "supergroup") and user:
        return (chat.id, user.id)
    return chat.id


def build_system_prompt(role: str, is_short: bool = False) -> str:
    prompt = role + FORMATTING_INSTRUCTIONS
    if is_short:
        prompt += "\n\nТекущее сообщение очень короткое — отвечай кратко и по-человечески, без лишних слов."
    return prompt


def escape_md(text: str) -> str:
    special = r"\_*[]()~`>#+-=|{}.!"
    return "".join(f"\\{c}" if c in special else c for c in text)


def markdown_to_telegram_html(text: str) -> str:
    """Мини-конвертер Markdown-подобного ответа модели в Telegram HTML."""
    code_blocks: list[str] = []
    inline_codes: list[str] = []

    def save_code_block(match: re.Match) -> str:
        code = match.group(2) or match.group(1)
        code_blocks.append(f"<pre>{html.escape(code.strip())}</pre>")
        return f"@@BLOCK{len(code_blocks) - 1}@@"

    def save_inline_code(match: re.Match) -> str:
        inline_codes.append(f"<code>{html.escape(match.group(1))}</code>")
        return f"@@CODE{len(inline_codes) - 1}@@"

    text = re.sub(r"```(\w+)?\n(.*?)```", save_code_block, text, flags=re.DOTALL)
    text = re.sub(r"`([^`\n]+)`", save_inline_code, text)
    text = html.escape(text)

    text = re.sub(
        r"\[([^\]]+)\]\((https?://[^)\s]+)\)",
        lambda m: f'<a href="{m.group(2)}">{m.group(1)}</a>',
        text,
    )
    text = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text, flags=re.DOTALL)
    text = re.sub(r"(?<!\*)\*(?!\s)(.+?)(?<!\s)\*(?!\*)", r"<i>\1</i>", text, flags=re.DOTALL)
    text = re.sub(r"_(?!\s)(.+?)(?<!\s)_", r"<i>\1</i>", text, flags=re.DOTALL)

    for index, code in enumerate(inline_codes):
        text = text.replace(f"@@CODE{index}@@", code)
    for index, code in enumerate(code_blocks):
        text = text.replace(f"@@BLOCK{index}@@", code)

    return text


PIECE_TO_EMOJI = {
    "P": "♙", "N": "♘", "B": "♗", "R": "♖", "Q": "♕", "K": "♔",
    "p": "♟", "n": "♞", "b": "♝", "r": "♜", "q": "♛", "k": "♚",
}

PIECE_TO_ASCII = {
    "P": "wP", "N": "wN", "B": "wB", "R": "wR", "Q": "wQ", "K": "wK",
    "p": "bP", "n": "bN", "b": "bB", "r": "bR", "q": "bQ", "k": "bK",
}

PIECE_NAMES_RU = {
    chess.PAWN: "пешка",
    chess.KNIGHT: "конь",
    chess.BISHOP: "слон",
    chess.ROOK: "ладья",
    chess.QUEEN: "ферзь",
    chess.KING: "король",
}


def render_chess_board(board: chess.Board) -> str:
    lines = ["    a  b  c  d  e  f  g  h"]
    for rank in range(7, -1, -1):
        cells = []
        for file in range(8):
            piece = board.piece_at(chess.square(file, rank))
            cells.append(PIECE_TO_ASCII[piece.symbol()] if piece else "..")
        lines.append(f"{rank + 1} | " + " ".join(cells) + f" | {rank + 1}")
    lines.append("    a  b  c  d  e  f  g  h")
    lines.append("")
    lines.append("w = белые, b = чёрные")
    lines.append("K король, Q ферзь, R ладья, B слон, N конь, P пешка")
    return "\n".join(lines)


def describe_chess_move(board: chess.Board, move: chess.Move) -> str:
    piece = board.piece_at(move.from_square)
    piece_name = PIECE_NAMES_RU.get(piece.piece_type, "фигура") if piece else "фигура"
    from_square = chess.square_name(move.from_square)
    to_square = chess.square_name(move.to_square)
    san = board.san(move)
    capture = " бьёт" if board.is_capture(move) else ""
    return f"{san} ({piece_name} {from_square}-{to_square}{capture})"


def beginner_move_suggestions(board: chess.Board, limit: int = 6) -> str:
    if board.is_game_over():
        return ""

    preferred_squares = {
        chess.E4, chess.D4, chess.C4, chess.F3, chess.C3,
        chess.E5, chess.D5, chess.C5, chess.F6, chess.C6,
    }
    legal_moves = list(board.legal_moves)
    legal_moves.sort(
        key=lambda move: (
            0 if board.is_capture(move) else 1,
            0 if move.to_square in preferred_squares else 1,
            chess.square_name(move.from_square),
            chess.square_name(move.to_square),
        )
    )
    examples = [describe_chess_move(board, move) for move in legal_moves[:limit]]
    return "Можно сходить, например:\n" + "\n".join(f"• {example}" for example in examples)


def is_chess_start_request(text: str) -> bool:
    lowered = text.lower()
    return "шахмат" in lowered and any(word in lowered for word in ("нач", "игра", "парти", "сыгра", "дос"))


def get_chess_game(chat_id: int) -> dict | None:
    return chess_games.get(chat_id)


def choose_bot_move(board: chess.Board) -> chess.Move:
    def move_score(move: chess.Move) -> int:
        score = 0
        if board.is_capture(move):
            captured = board.piece_at(move.to_square)
            if captured:
                score += {
                    chess.PAWN: 100,
                    chess.KNIGHT: 320,
                    chess.BISHOP: 330,
                    chess.ROOK: 500,
                    chess.QUEEN: 900,
                    chess.KING: 0,
                }[captured.piece_type]
        if move.promotion:
            score += 800
        board.push(move)
        if board.is_checkmate():
            score += 100000
        elif board.is_check():
            score += 50
        board.pop()
        score += random.randint(0, 20)
        return score

    return max(board.legal_moves, key=move_score)


def parse_chess_move(board: chess.Board, text: str) -> chess.Move | None:
    cleaned = text.strip()
    cleaned = re.sub(r"(?i)^(бот[, ]+)?(мой ход|ход|я хожу|сыграю|играю)\s+", "", cleaned).strip()
    cleaned = cleaned.replace("0-0-0", "O-O-O").replace("0-0", "O-O")

    candidates = [cleaned]
    match = re.search(r"\b([a-h][1-8][a-h][1-8][qrbnQRBN]?)\b", cleaned)
    if match:
        candidates.insert(0, match.group(1))
    san_match = re.search(r"\b([KQRBN]?[a-h]?[1-8]?x?[a-h][1-8](?:=[QRBN])?[+#]?|O-O-O|O-O)\b", cleaned)
    if san_match:
        candidates.insert(0, san_match.group(1))

    for candidate in candidates:
        try:
            return board.parse_san(candidate)
        except ValueError:
            pass
        try:
            move = chess.Move.from_uci(candidate.lower())
            if move in board.legal_moves:
                return move
        except ValueError:
            pass
    return None


def chess_status_text(board: chess.Board) -> str:
    if board.is_checkmate():
        return "Мат. Партия окончена."
    if board.is_stalemate():
        return "Пат. Ничья."
    if board.is_insufficient_material():
        return "Ничья: недостаточно материала."
    if board.is_check():
        return "Шах."
    return "Ход белых." if board.turn == chess.WHITE else "Ход чёрных."


async def send_chess_board(update: Update, board: chess.Board, prefix: str = ""):
    text = f"{prefix}\n\n" if prefix else ""
    text += f"<pre>{html.escape(render_chess_board(board))}</pre>\n{html.escape(chess_status_text(board))}"
    tips = (
        "\n\nКак читать доску: буква снизу + цифра слева = клетка. "
        "Например, e2 это пешка белых перед королём. Ход можно писать как e2e4 или просто e4."
    )
    suggestions = beginner_move_suggestions(board)
    if suggestions:
        tips += f"\n\n{suggestions}"
    text += html.escape(tips)
    await update.message.chat.send_message(
        text=text,
        parse_mode=ParseMode.HTML,
        reply_to_message_id=update.message.message_id,
    )


async def start_chess_game(update: Update, bot_starts: bool = False):
    chat_id = update.effective_chat.id
    board = chess.Board()
    chess_games[chat_id] = {"board": board, "human_color": chess.BLACK if bot_starts else chess.WHITE}

    prefix = "Начали шахматную партию. Ты играешь чёрными." if bot_starts else "Начали шахматную партию. Ты играешь белыми."
    if bot_starts:
        move = choose_bot_move(board)
        san = board.san(move)
        board.push(move)
        prefix += f"\nМой первый ход: {san}"

    await send_chess_board(update, board, prefix)


async def handle_chess_move(update: Update, text: str) -> bool:
    game = get_chess_game(update.effective_chat.id)
    if not game:
        return False

    board: chess.Board = game["board"]
    human_color = game["human_color"]
    if board.turn != human_color:
        await send_chess_board(update, board, "Сейчас не твой ход.")
        return True

    move = parse_chess_move(board, text)
    if not move:
        return False

    human_san = board.san(move)
    board.push(move)
    if board.is_game_over():
        await send_chess_board(update, board, f"Твой ход: {human_san}")
        return True

    bot_move = choose_bot_move(board)
    bot_san = board.san(bot_move)
    board.push(bot_move)
    await send_chess_board(update, board, f"Твой ход: {human_san}\nМой ход: {bot_san}")
    return True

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
    filename = f"chat_logs/chat_{chat_id}.log"
    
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


def get_chat_log_path(chat_id: int) -> str:
    return os.path.join("chat_logs", f"chat_{chat_id}.log")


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
            lines = f.readlines()[-LOG_SEARCH_LIMIT:]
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

    selected = [line for _, _, line in sorted(scored_lines, key=lambda item: (-item[0], -item[1]))[:LOG_CONTEXT_LINES]]
    if len(selected) < 5:
        selected.extend(line.strip() for line in lines[-LOG_CONTEXT_LINES:])

    unique_lines = list(dict.fromkeys(line for line in selected if line))
    return "\n".join(unique_lines[-LOG_CONTEXT_LINES:])


def read_recent_chat_log(chat_id: int, limit: int = LOG_CONTEXT_LINES) -> str:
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
            lines = f.readlines()[-LOG_SEARCH_LIMIT:]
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


def is_participants_question(text: str) -> bool:
    lowered = text.lower()
    return any(word in lowered for word in ("участник", "участники", "люди", "кто в группе", "кто тут", "кто здесь"))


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
    match = re.search(rf"^(?:@\w+\s+)?(?:бот\s+)?(?P<trigger>{trigger_pattern})\s+(?P<target>@?\w+)", cleaned, flags=re.IGNORECASE)
    if not match:
        return None

    target = match.group("target").strip(" :,-")
    if not target:
        return "Кого прожарить? Напиши, например: `прожарь @username`"

    template = random.choice(ROAST_TEMPLATES)
    return template.format(target=target)


def parse_reputation_command(update: Update, text: str) -> tuple[str, str, int] | None:
    match = re.search(
        r"^(?:@\w+\s+)?(?:бот\s+)?(?P<sign>[+-])\s*(?:репутац\w*|реп\w*)?(?:\s+(?P<target>@?\w+))?$",
        text.strip(),
        flags=re.IGNORECASE,
    )
    if not match:
        return None

    raw_target = (match.group("target") or "").strip()
    reply = update.message.reply_to_message if update.message else None
    if raw_target.lower() in ("этому", "этой", "ему", "ей", "this"):
        raw_target = ""

    if not raw_target and reply:
        label = get_message_author(reply)
        if reply.from_user:
            key = f"id:{reply.from_user.id}"
        else:
            key = f"name:{label.lower()}"
    elif raw_target:
        label = raw_target
        key = f"username:{raw_target.lower().lstrip('@')}" if raw_target.startswith("@") else f"name:{raw_target.lower()}"
    else:
        return None

    delta = 1 if match.group("sign") == "+" else -1
    return key, label, delta


def build_reputation_reply(update: Update, text: str, dry_run: bool = False) -> str | None:
    parsed = parse_reputation_command(update, text)
    if not parsed:
        return None

    key, label, delta = parsed
    if dry_run:
        return ""

    chat_id = update.effective_chat.id
    scores = chat_reputation.setdefault(chat_id, {})
    record = scores.setdefault(key, {"label": label, "score": 0})
    record["label"] = label
    record["score"] += delta

    sign_text = "плюс" if delta > 0 else "минус"
    return f"{label}: {sign_text} репутация. Сейчас: {record['score']}."


def build_chat_awareness_context(chat_id: int, text: str, is_group: bool) -> str:
    parts: list[str] = []

    if is_group:
        participants = get_seen_chat_participants(chat_id)
        if participants:
            parts.append(
                "[Участники, которых бот уже видел в сообщениях этого чата; это не полный список Telegram, а список из логов]\n"
                + "\n".join(f"- {name}" for name in participants[-40:])
            )

    if is_group or should_use_chat_log_context(text):
        recent_log = read_recent_chat_log(chat_id)
        if recent_log:
            parts.append(
                "[Последние сообщения из лога этого чата. Используй их как текущий контекст разговора и различай авторов]\n"
                + recent_log
            )

    if should_use_chat_log_context(text):
        relevant_log = read_relevant_chat_log(chat_id, text)
        if relevant_log:
            parts.append(
                "[Релевантные старые сообщения из лога этого чата]\n"
                + relevant_log
            )

    return "\n\n".join(dict.fromkeys(part for part in parts if part))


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


def get_message_author(msg: Message) -> str:
    user = msg.from_user
    if not user:
        return "неизвестный пользователь"

    name = user.first_name or "Без имени"
    if user.last_name:
        name += f" {user.last_name}"
    username = f"@{user.username}" if user.username else "без юзернейма"
    return f"{name} ({username})"


def is_poll_request(text: str) -> bool:
    lowered = text.lower()
    return (
        ("опрос" in lowered or "опросник" in lowered)
        and any(word in lowered for word in ("создай", "сделай", "запусти", "открой", "придумай"))
    ) or "🏀" in text


def is_generated_poll_request(text: str) -> bool:
    lowered = text.lower()
    return (
        ("опрос" in lowered or "опросник" in lowered or "тест" in lowered)
        and any(word in lowered for word in ("придумай", "сгенерируй", "составь"))
    )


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
            question = re.sub(r"(?i).*(?:создай|сделай|запусти|открой|придумай)\s+опрос(?:ник)?\s*:?", "", parts[0]).strip()
            return question[:300] or parts[0][:300], [option[:100] for option in parts[1:11]], is_anonymous, allows_multiple_answers, "regular", None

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


async def generate_quiz_poll(text: str) -> tuple[str, list[str], int] | None:
    prompt = (
        "Создай один Telegram quiz-опрос по просьбе пользователя. "
        "Не задавай уточняющих вопросов. Верни только JSON без Markdown. "
        "Формат: {\"question\":\"...\",\"options\":[\"...\",\"...\",\"...\",\"...\"],\"correct_option_id\":0}. "
        "Вопрос до 300 символов, варианты до 100 символов. "
        "correct_option_id - индекс правильного ответа с нуля.\n\n"
        f"Просьба пользователя: {text}"
    )
    payload = {
        "model": LM_MODEL,
        "messages": [
            {"role": "system", "content": "Ты составляешь короткие тестовые опросы для Telegram и отвечаешь только валидным JSON."},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.8,
        "max_tokens": 700,
        "stream": False,
    }

    try:
        async with httpx.AsyncClient(timeout=60.0) as client:
            resp = await client.post(LM_STUDIO_URL, json=payload)
            resp.raise_for_status()
            data = resp.json()
            content = data["choices"][0]["message"]["content"]
            return parse_poll_json(content)
    except Exception as e:
        logger.error(f"Ошибка генерации quiz-опроса: {e}")
        return None


async def send_poll_from_request(update: Update, context: ContextTypes.DEFAULT_TYPE, text: str) -> bool:
    if is_generated_poll_request(text):
        await context.bot.send_chat_action(chat_id=update.effective_chat.id, action=ChatAction.TYPING)
        generated_poll = await generate_quiz_poll(text)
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
        await update.message.reply_text("Не смог придумать тест-опрос: LM Studio не вернул понятный JSON. Попробуй ещё раз.")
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


def get_plus_voters_from_log(chat_id: int) -> list[str]:
    filename = get_chat_log_path(chat_id)
    if not os.path.exists(filename):
        return []

    try:
        with open(filename, "r", encoding="utf-8") as f:
            lines = f.readlines()[-LOG_SEARCH_LIMIT:]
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


def is_plus_voters_question(text: str) -> bool:
    lowered = text.lower()
    return "+" in lowered and any(word in lowered for word in ("кто", "сколько", "назови", "поставил", "проголосовал"))


def strip_html(raw_html: str) -> str:
    text = re.sub(r"(?is)<(script|style).*?>.*?</\1>", " ", raw_html)
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def normalize_duckduckgo_url(url: str) -> str:
    url = html.unescape(url)
    if url.startswith("//"):
        url = "https:" + url
    if url.startswith("/"):
        url = "https://duckduckgo.com" + url

    parsed = urlparse(url)
    params = parse_qs(parsed.query)
    if "uddg" in params and params["uddg"]:
        return unquote(params["uddg"][0])
    return url


def extract_urls(text: str) -> list[str]:
    return re.findall(r"https?://[^\s<>)\"']+", text)


def should_use_web(text: str) -> bool:
    lowered = text.lower()
    triggers = (
        "в интернете", "интернет", "погугли", "загугли", "гугл", "google",
        "найди в сети", "посмотри в сети", "посмотри в интернете", "найди онлайн",
        "поищи", "поиск", "найди инфу", "найди информацию", "актуально", "свежие данные",
        "новости", "курс", "цена", "сайт", "ссылка",
        "расписание на завтра", "какое расписание", "что завтра по расписанию",
    )
    action_words = ("найди", "поищи", "посмотри", "проверь", "узнай", "загугли", "погугли")
    web_words = ("интернет", "гугл", "google", "сеть", "онлайн", "сайт", "ссылка")
    return any(trigger in lowered for trigger in triggers) or (
        any(action in lowered for action in action_words)
        and any(web_word in lowered for web_word in web_words)
    )


def is_schedule_question(text: str) -> bool:
    lowered = text.lower()
    return "распис" in lowered and any(word in lowered for word in ("завтра", "сегодня", "пар", "занят", "урок"))


def is_currency_question(text: str) -> bool:
    lowered = text.lower()
    return "курс" in lowered and any(word in lowered for word in ("доллар", "доллара", "usd", "евро", "eur", "рубл", "рубль"))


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


async def get_cbr_currency_rates() -> str:
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.get("https://www.cbr.ru/scripts/XML_daily.asp")
            resp.raise_for_status()
            root = ET.fromstring(resp.content)
    except Exception as e:
        logger.error(f"Ошибка получения курса ЦБ РФ: {e}")
        return ""

    date = root.attrib.get("Date", "")
    wanted = {"USD": "доллар США", "EUR": "евро"}
    lines = [f"Курсы ЦБ РФ на {date}:"]
    for valute in root.findall("Valute"):
        char_code = valute.findtext("CharCode")
        if char_code in wanted:
            nominal = valute.findtext("Nominal", "1")
            value = valute.findtext("Value", "")
            lines.append(f"{nominal} {char_code} ({wanted[char_code]}) = {value} RUB")
    lines.append("Источник: https://www.cbr.ru/scripts/XML_daily.asp")
    return "\n".join(lines)


async def search_web(query: str, limit: int = WEB_SEARCH_RESULTS) -> list[dict[str, str]]:
    url = f"https://duckduckgo.com/html/?q={quote_plus(query)}"
    headers = {"User-Agent": "Mozilla/5.0"}
    results: list[dict[str, str]] = []

    try:
        async with httpx.AsyncClient(timeout=20.0, follow_redirects=True, headers=headers) as client:
            resp = await client.get(url)
            resp.raise_for_status()
    except Exception as e:
        logger.error(f"Ошибка веб-поиска: {e}")
        return results

    pattern = re.compile(
        r'<a[^>]+class="result__a"[^>]+href="([^"]+)"[^>]*>(.*?)</a>.*?'
        r'<a[^>]+class="result__snippet"[^>]*>(.*?)</a>',
        flags=re.DOTALL,
    )
    for href, title, snippet in pattern.findall(resp.text):
        normalized_url = normalize_duckduckgo_url(href)
        results.append({
            "title": strip_html(title),
            "url": normalized_url,
            "snippet": strip_html(snippet),
        })
        if len(results) >= limit:
            break

    if not results:
        simple_pattern = re.compile(r'<a[^>]+class="result__a"[^>]+href="([^"]+)"[^>]*>(.*?)</a>', flags=re.DOTALL)
        for href, title in simple_pattern.findall(resp.text):
            results.append({
                "title": strip_html(title),
                "url": normalize_duckduckgo_url(href),
                "snippet": "",
            })
            if len(results) >= limit:
                break

    return results


async def fetch_page_text(url: str) -> str:
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        return ""

    headers = {"User-Agent": "Mozilla/5.0"}
    try:
        async with httpx.AsyncClient(timeout=25.0, follow_redirects=True, headers=headers) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            return strip_html(resp.text)[:WEB_PAGE_CHARS]
    except Exception as e:
        logger.error(f"Ошибка чтения страницы {url}: {e}")
        return ""


async def build_web_context(query: str) -> str:
    direct_urls = extract_urls(query)
    if direct_urls:
        chunks = []
        for index, url in enumerate(direct_urls[:WEB_SEARCH_RESULTS], 1):
            page_text = await fetch_page_text(url)
            chunks.append(f"[{index}] Прямая ссылка\nURL: {url}\nТекст страницы: {page_text}")
        return "\n\n".join(chunks)

    results = await search_web(query)
    if not results:
        return ""

    chunks = []
    for index, result in enumerate(results, 1):
        page_text = await fetch_page_text(result["url"]) if index <= 2 else ""
        chunks.append(
            f"[{index}] {result['title']}\n"
            f"URL: {result['url']}\n"
            f"Кратко: {result['snippet']}\n"
            f"Текст страницы: {page_text[:1200]}"
        )
    return "\n\n".join(chunks)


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
    for url in SCHEDULE_URLS:
        page_text = await fetch_page_text(url)
        if page_text:
            found_schedule_source = True
            day_schedule = extract_schedule_day(page_text, target_date)
            if day_schedule:
                parts.append(f"Расписание на нужный день из источника {url}:\n{day_schedule}")
            else:
                parts.append(f"Источник расписания: {url}\n{page_text}")

    if SCHEDULE_URLS and not found_schedule_source:
        parts.append(
            "Ссылки на расписание настроены, но страницы не удалось прочитать. "
            "Скажи пользователю, что источник может быть динамическим/закрытым, и нужна прямая HTML/PDF/таблица-ссылка."
        )
    elif not SCHEDULE_URLS:
        parts.append(
            "Источник расписания не настроен в SCHEDULE_URLS. "
            "Скажи пользователю добавить ссылку на расписание в bot.py."
        )

    homework_context = read_relevant_chat_log(chat_id, f"{query} дз домашка задание")
    if homework_context:
        parts.append(f"Упоминания ДЗ/заданий из логов чата:\n{homework_context}")

    return "\n\n".join(parts)


def split_long(text: str, limit: int = TG_LIMIT) -> list[str]:
    """Режем один длинный текст на части, не ломая блоки кода."""
    if len(text) <= limit:
        return [text]

    parts, current, in_code = [], "", False
    for line in text.splitlines(keepends=True):
        if line.startswith("```"):
            in_code = not in_code
        if len(current) + len(line) <= limit:
            current += line
        else:
            if in_code and current:
                current += "```"
                parts.append(current.strip())
                current = "```\n" + line
            else:
                if current:
                    parts.append(current.strip())
                current = line
    if current.strip():
        parts.append(current.strip())
    return parts


def parse_response(text: str) -> list[str]:
    """
    Разбиваем ответ модели по [SPLIT], затем каждую часть
    дополнительно режем если она превышает TG_LIMIT.
    """
    raw_parts = [p.strip() for p in re.split(r"\[SPLIT\]", text) if p.strip()]
    result = []
    for part in raw_parts:
        result.extend(split_long(part))
    return result if result else [text]


# ─────────────────────────────────────────────────────────────
#  �️  Загрузка и обработка изображений
# ─────────────────────────────────────────────────────────────
async def get_image_base64(update: Update, context: ContextTypes.DEFAULT_TYPE) -> str | None:
    """Загружаем фото с Telegram и преобразуем в base64."""
    try:
        file = await context.bot.get_file(update.message.photo[-1].file_id)
        image_bytes = await file.download_as_bytearray()
        image_base64 = base64.b64encode(image_bytes).decode('utf-8')
        return image_base64
    except Exception as e:
        logger.error(f"Ошибка загрузки фото: {e}")
        return None


# ─────────────────────────────────────────────────────────────
#  🔌 Запрос к LM Studio
# ─────────────────────────────────────────────────────────────
async def ask_lm(role: str, history: list[dict], is_short: bool = False, image_base64: str | None = None) -> str:
    system = build_system_prompt(role, is_short)
    messages = [{"role": "system", "content": system}]
    
    # Добавляем историю
    messages.extend(history)
    
    # Если есть фото, добавляем его в последнее сообщение пользователя
    if image_base64 and messages:
        last_user_msg_idx = None
        for i in range(len(messages) - 1, -1, -1):
            if messages[i].get("role") == "user":
                last_user_msg_idx = i
                break
        
        if last_user_msg_idx is not None:
            content = messages[last_user_msg_idx].get("content", "")
            if isinstance(content, str):
                # Преобразуем строку в список с текстом и изображением
                messages[last_user_msg_idx]["content"] = [
                    {"type": "text", "text": content if content else "Что на этой картинке?"},
                    {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{image_base64}"}}
                ]

    payload = {
        "model": LM_MODEL,
        "messages": messages,
        "temperature": TEMPERATURE,
        "max_tokens": MAX_TOKENS,
        "stream": False,
    }

    try:
        async with httpx.AsyncClient(timeout=120.0) as client:
            resp = await client.post(LM_STUDIO_URL, json=payload)
            resp.raise_for_status()
            data   = resp.json()
            choice = data["choices"][0]
            text   = choice["message"]["content"].strip()

            if choice.get("finish_reason") == "length":
                text += "\n\n⚠️ _Ответ обрезан — достигнут лимит токенов. Уточни вопрос или попроси продолжить._"

            return text

    except httpx.ConnectError:
        return (
            "⚠️ *Нет связи с LM Studio*\n\n"
            "• LM Studio запущен?\n"
            "• Local Server на порту `1234`?\n"
            "• Модель загружена?"
        )
    except httpx.TimeoutException:
        return "⏱ Модель думает слишком долго. Попробуй ещё раз."
    except Exception as e:
        logger.error(f"LM Studio error: {e}")
        return f"❌ Ошибка: `{e}`"


# ─────────────────────────────────────────────────────────────
#  📤 Умная отправка: несколько сообщений + Markdown fallback
# ─────────────────────────────────────────────────────────────
async def send_reply(update: Update, text: str, quote: bool = True):
    """
    Отправляем ответ. Если в тексте есть [SPLIT] — шлём несколько
    сообщений с паузой. Первое всегда цитирует исходное сообщение.
    """
    parts = parse_response(text)
    reply_to_id = update.message.message_id if quote else None

    for i, part in enumerate(parts):
        # Первое сообщение — с реплаем (цитата), остальные — просто в чат
        current_reply_id = reply_to_id if i == 0 else None

        try:
            await update.message.chat.send_message(
                text=markdown_to_telegram_html(part),
                parse_mode=ParseMode.HTML,
                reply_to_message_id=current_reply_id,
                disable_web_page_preview=True,
            )
        except Exception:
            try:
                await update.message.chat.send_message(
                    text=part,
                    reply_to_message_id=current_reply_id,
                )
            except Exception as e:
                logger.error(f"Ошибка отправки части {i}: {e}")

        # Пауза между сообщениями — выглядит как живой набор
        if i < len(parts) - 1:
            await asyncio.sleep(MSG_DELAY)


# ─────────────────────────────────────────────────────────────
#  🔍 Проверка: нужно ли боту отвечать в группе
# ─────────────────────────────────────────────────────────────
def should_respond_in_group(update: Update, bot_username: str) -> bool:
    msg = update.message
    if not msg:
        return False

    # Кто-то ответил на сообщение бота
    if (msg.reply_to_message and
            msg.reply_to_message.from_user and
            msg.reply_to_message.from_user.username == bot_username):
        return True

    # Упомянули бота @username
    if msg.entities:
        for entity in msg.entities:
            if entity.type == "mention":
                mention = msg.text[entity.offset: entity.offset + entity.length]
                if mention.lstrip("@").lower() == bot_username.lower():
                    return True

    return False


def clean_mention(text: str, bot_username: str) -> str:
    """Убираем @упоминание бота из текста перед отправкой в модель."""
    return re.sub(rf"@{re.escape(bot_username)}", "", text, flags=re.IGNORECASE).strip()


# ─────────────────────────────────────────────────────────────
#  📌 Команды
# ─────────────────────────────────────────────────────────────
async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    name = update.effective_user.first_name or "друг"
    text = (
        f"🤖 *Привет, {escape_md(name)}\\!*\n\n"
        "Я — локальный ИИ\\-ассистент через *LM Studio*\\.\n"
        "Работаю с текстом и фото в личке и в группах \\(отвечаю на реплай или @упоминание\\)\\.\n\n"
        "━━━━━━━━━━━━━━━\n"
        "📌 *Команды:*\n"
        "┣ `/role [текст]` — задать роль\n"
        "┣ `/myrole` — текущая роль\n"
        "┣ `/reset` — очистить историю\n"
        "┣ `/status` — статус бота\n"
        "┣ `/poll Вопрос | Да | Нет` — создать опрос\n"
        "┣ `/chess` — начать шахматную партию\n"
        "┗ `/help` — справка\n\n"
        "🖼️ *Фото:* Отправь изображение с текстом — проанализирую\\.\n\n"
        "Напиши что\\-нибудь — начнём 🚀"
    )
    await update.message.reply_text(text, parse_mode=ParseMode.MARKDOWN_V2)


async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = (
        "🆘 *Справка*\n\n"
        "`/role [текст]` — задать роль\\. История сбросится автоматически\\.\n"
        "`/myrole` — текущая роль\n"
        "`/reset` — очистить историю \\(роль остаётся\\)\n"
        "`/status` — модель, память, параметры\n\n"
        "`/poll Вопрос? | Вариант 1 | Вариант 2` — создать опрос\n"
        "`/web запрос` — поискать в интернете\n"
        "`/chess` — начать шахматную партию, `/move e4` — сделать ход, `/board` — доска\n"
        "`/poll Вопрос? | А | Б --anon --multi` — анонимный опрос с несколькими ответами\n\n"
        "━━━━━━━━━━━━━━━\n"
        "*Текст и фото:*\n"
        "Ответь на моё сообщение или напиши `@имя_бота`\\.\n"
        "Отправь фото с текстом \\(подпись\\) — проанализирую картинку\\.\n\n"
        "💡 *Примеры ролей:*\n"
        "`/role Ты саркастичный друг, отвечаешь с юмором`\n"
        "`/role You are a strict English teacher`\n"
        "`/role Ты опытный Python-разработчик`"
    )
    await update.message.reply_text(text, parse_mode=ParseMode.MARKDOWN_V2)


async def cmd_role(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user    = get_user(get_memory_key(update))

    if not context.args:
        await update.message.reply_text(
            "🎭 *Текущая роль:*\n\n"
            f"_{escape_md(user['role'])}_\n\n"
            "Чтобы изменить: `/role Новая роль`",
            parse_mode=ParseMode.MARKDOWN_V2,
        )
        return

    new_role = " ".join(context.args)
    user["role"]    = new_role
    user["history"] = []

    preview = escape_md(new_role[:120] + ("…" if len(new_role) > 120 else ""))
    await update.message.reply_text(
        f"✅ *Роль задана\\!*\n\n_{preview}_\n\n📭 История сброшена\\.",
        parse_mode=ParseMode.MARKDOWN_V2,
    )


async def cmd_myrole(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = get_user(get_memory_key(update))
    await update.message.reply_text(
        f"🎭 *Текущая роль:*\n\n_{escape_md(user['role'])}_",
        parse_mode=ParseMode.MARKDOWN_V2,
    )


async def cmd_reset(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user  = get_user(get_memory_key(update))
    count = len(user["history"])
    user["history"] = []
    await update.message.reply_text(
        f"🔄 *История очищена*\n\nУдалено: `{count}` сообщений\\. Роль сохранена\\.",
        parse_mode=ParseMode.MARKDOWN_V2,
    )


async def cmd_status(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = get_user(get_memory_key(update))
    hist = len(user["history"])
    role_preview = escape_md(user["role"][:60] + ("…" if len(user["role"]) > 60 else ""))
    await update.message.reply_text(
        "📊 *Статус бота*\n\n"
        f"🤖 Модель: `{escape_md(LM_MODEL)}`\n"
        f"💬 Сообщений в памяти: `{hist}` / `{MAX_HISTORY}`\n"
        f"🎭 Роль: _{role_preview}_\n"
        f"🌡 Temperature: `{TEMPERATURE}`\n"
        f"📝 Max tokens: `{MAX_TOKENS}`",
        parse_mode=ParseMode.MARKDOWN_V2,
    )


async def cmd_poll(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Создаёт обычный опрос.
    Формат: /poll Вопрос? | Вариант 1 | Вариант 2 | Вариант 3
    Для анонимного опроса добавь --anon, для множественного выбора --multi.
    """
    raw = " ".join(context.args).strip()
    if not raw:
        await update.message.reply_text(
            "Формат: `/poll Вопрос? | Вариант 1 | Вариант 2`\n"
            "Дополнительно: `--anon` для анонимного, `--multi` для нескольких ответов.",
            parse_mode=ParseMode.MARKDOWN,
        )
        return

    poll = build_poll_from_text(raw)
    if not poll:
        await update.message.reply_text("Нужно указать вопрос и минимум 2 варианта через `|`.")
        return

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
    except Exception as e:
        logger.error(f"Ошибка создания опроса: {e}")
        await update.message.reply_text(f"❌ Не получилось создать опрос: {e}")


async def cmd_web(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = " ".join(context.args).strip()
    if not query:
        await update.message.reply_text("Напиши так: `/web что найти в интернете`", parse_mode=ParseMode.MARKDOWN)
        return

    await context.bot.send_chat_action(chat_id=update.effective_chat.id, action=ChatAction.TYPING)
    if is_currency_question(query):
        rates = await get_cbr_currency_rates()
        if rates:
            await send_reply(update, rates, quote=True)
        else:
            await update.message.reply_text("Не смог получить курс с сайта ЦБ РФ.")
        return

    web_context = await build_schedule_context(update.effective_chat.id, query) if is_schedule_question(query) else await build_web_context(query)
    if not web_context:
        await update.message.reply_text("Не получилось найти информацию в интернете.")
        return

    user = get_user(get_memory_key(update))
    prompt = (
        "[Данные из интернета]\n"
        f"{web_context}\n\n"
        f"[Вопрос]\n{query}\n\n"
        "Ответь кратко и обязательно укажи ссылки на источники, если они есть в данных."
    )
    reply = await ask_lm(user["role"], [{"role": "user", "content": prompt}], is_short=False)
    await send_reply(update, reply, quote=True)


async def cmd_chess(update: Update, context: ContextTypes.DEFAULT_TYPE):
    bot_starts = context.args and context.args[0].lower() in ("black", "черные", "чёрные", "чёрный", "черный")
    await start_chess_game(update, bot_starts=bot_starts)


async def cmd_move(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = " ".join(context.args).strip()
    if not text:
        await update.message.reply_text("Напиши ход: `/move e4` или `/move Nf3`", parse_mode=ParseMode.MARKDOWN)
        return
    handled = await handle_chess_move(update, text)
    if not handled:
        await update.message.reply_text("Не понял ход или он нелегален. Пример: `e4`, `Nf3`, `e2e4`.", parse_mode=ParseMode.MARKDOWN)


async def cmd_board(update: Update, context: ContextTypes.DEFAULT_TYPE):
    game = get_chess_game(update.effective_chat.id)
    if not game:
        await update.message.reply_text("Сейчас нет шахматной партии. Начать: `/chess`", parse_mode=ParseMode.MARKDOWN)
        return
    await send_chess_board(update, game["board"], "Текущая позиция:")


async def cmd_resign(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if chess_games.pop(update.effective_chat.id, None):
        await update.message.reply_text("Партия завершена.")
    else:
        await update.message.reply_text("Активной шахматной партии нет.")


# ─────────────────────────────────────────────────────────────
#  💬 Обработка сообщений
# ─────────────────────────────────────────────────────────────
async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg      = update.message
    if not msg:
        return

    chat     = update.effective_chat
    is_group = chat.type in ("group", "supergroup")

    # Сразу определяем исходный текст или подпись под фото
    raw_text = (msg.text or msg.caption or "").strip()
    has_photo = bool(msg.photo)
    
    # ШАГ 1: Логируем всё, что долетело до бота, в файл конкретного чата
    log_incoming_message(update, raw_text, has_photo)

    # Обработка фото
    image_base64 = None
    if has_photo:
        image_base64 = await get_image_base64(update, context)
        if not image_base64:
            await update.message.reply_text("❌ Не удалось загрузить фото. Попробуй ещё раз.")
            return

    # ШАГ 2: Фильтрация для групп (исправленная версия)
    text = raw_text
    if is_group:
        bot_username = context.bot.username
        if not should_respond_in_group(update, bot_username):
            # Теперь проверяем ключевые слова в РЕАЛЬНОМ тексте сообщения!
            keywords = ['ии', 'нейросеть', 'бот', 'nova', 'вопрос', 'эу', 'опрос', 'опросник', '🏀', 'расписание', 'интернет', 'погугли', 'загугли', 'шахмат']
            real_keywords = [
                'ии', 'нейросеть', 'бот', 'nova', 'вопрос', 'эу', 'опрос', 'опросник',
                'расписание', 'интернет', 'погугли', 'загугли', 'шахмат', 'участник',
                'участники', 'кто тут', 'кто здесь', 'кто в группе', 'лог', 'история',
            ]
            has_keyword = any(word in text.lower() for word in keywords + real_keywords + list(ROAST_TRIGGERS) + CUSTOM_COMMAND_TRIGGERS)
            has_keyword = has_keyword or build_reputation_reply(update, text, dry_run=True) is not None
            
            if not (has_keyword or random.random() < 0.1): 
                # Логируем в консоль, что сообщение пропустили, но в файле чата оно уже записано!
                logger.info(f"Сообщение в группе {chat.id} пропущено фильтром.")
                return
        
        # Если бот решил ответить, убираем его юзернейм из текста для ИИ
        text = clean_mention(text, bot_username)

    if not text and not image_base64:
        return

    if text and is_chess_start_request(text):
        bot_starts = any(word in text.lower() for word in ("бот нач", "ты нач", "играй бел", "ходи первым"))
        await start_chess_game(update, bot_starts=bot_starts)
        return

    if text and get_chess_game(chat.id):
        handled = await handle_chess_move(update, text)
        if handled:
            return

    if text and is_poll_request(text):
        created = await send_poll_from_request(update, context, text)
        if created:
            return

    author = get_message_author(msg)
    if text:
        custom_reply = build_custom_command_reply(text, author=author)
        if custom_reply:
            await send_reply(update, custom_reply, quote=True)
            return

        reputation_reply = build_reputation_reply(update, text)
        if reputation_reply:
            await send_reply(update, reputation_reply, quote=True)
            return

        roast_reply = build_roast_reply(text)
        if roast_reply:
            await send_reply(update, roast_reply, quote=True)
            return

    if text and should_use_web(text) and not is_schedule_question(text) and not is_currency_question(text):
        await context.bot.send_chat_action(chat_id=chat.id, action=ChatAction.TYPING)
        web_context = await build_web_context(text)
        if web_context:
            prompt = (
                "[Данные из интернета]\n"
                f"{web_context}\n\n"
                f"[Вопрос]\n{text}\n\n"
                "Ответь по найденным данным. Если есть ссылки, укажи источники."
            )
            user = get_user(get_memory_key(update))
            reply = await ask_lm(user["role"], [{"role": "user", "content": prompt}], is_short=False)
            await send_reply(update, reply, quote=True)
        else:
            await send_reply(update, "Не получилось найти информацию в интернете.", quote=True)
        return

    if text and is_plus_voters_question(text):
        voters = get_plus_voters_from_log(chat.id)
        if voters:
            names = "\n".join(f"• {name}" for name in voters)
            await send_reply(update, f"Плюс поставили {len(voters)} человек:\n{names}", quote=True)
        else:
            await send_reply(update, "Пока не вижу плюсов после последнего опроса в логах.", quote=True)
        return

    if text and is_group and is_participants_question(text):
        participants = get_seen_chat_participants(chat.id)
        if participants:
            names = "\n".join(f"- {name}" for name in participants)
            await send_reply(
                update,
                f"Я вижу по логам этих участников чата:\n{names}\n\nЭто не полный список Telegram, а те, кто уже писал сообщения, которые бот видел.",
                quote=True,
            )
        else:
            await send_reply(
                update,
                "Я пока не вижу участников в логах. Telegram не дает боту обычным способом полный список группы, поэтому я могу уверенно назвать только тех, кто уже писал в чате при мне.",
                quote=True,
            )
        return

    if text and is_currency_question(text):
        rates = await get_cbr_currency_rates()
        if rates:
            await send_reply(update, rates, quote=True)
        else:
            await send_reply(update, "Не смог получить курс с сайта ЦБ РФ. Попробуй ещё раз чуть позже.", quote=True)
        return

    # Контекст на уровне чата (в группе — общий для всех)
    user     = get_user(get_memory_key(update))
    is_short = len(text) <= SHORT_MSG_THRESHOLD if text else False

    # Если это реплай на чужое сообщение — добавляем контекст цитаты
    history_text = f"[Текущее сообщение от {author}]\n{text}"
    if msg.reply_to_message and msg.reply_to_message.text:
        quoted_author = msg.reply_to_message.from_user.first_name or "пользователь"
        quoted_text   = msg.reply_to_message.text[:300]
        history_text  = f'[Текущее сообщение от {author}. Отвечает на сообщение от {quoted_author}: "{quoted_text}"]\n{text}'

    log_context = build_chat_awareness_context(chat.id, text, is_group)
    if log_context:
        log_context = (
            "[Контекст из общего лога чата. Не смешивай разных людей: имя автора в каждой строке важно. "
            "Если вопрос про участников, называй только тех, кого видно в логах, и не утверждай, что это полный список Telegram.]\n"
            f"{log_context}"
        )
        history_text = (
            "[Релевантные старые сообщения из лога этого чата. "
            "Используй их только как контекст для ответа, не выдумывай факты вне них.]\n"
            f"{log_context}\n\n"
            f"[Текущий вопрос от {author}]\n{text}"
        )

    web_context = ""
    if text and is_schedule_question(text):
        web_context = await build_schedule_context(chat.id, text)
    elif text and should_use_web(text):
        web_context = await build_web_context(text)

    if web_context:
        history_text = (
            f"{history_text}\n\n"
            "[Актуальные данные из интернета/расписания. "
            "Отвечай только по этим данным. Если это расписание, считай, что речь про учебные пары. "
            "Если данных недостаточно или страницу не удалось прочитать, прямо скажи, что нужен рабочий источник расписания. "
            "Если есть URL, укажи источник.]\n"
            f"{web_context}"
        )

    user["history"].append({"role": "user", "content": history_text})

    await context.bot.send_chat_action(chat_id=chat.id, action=ChatAction.TYPING)

    reply = await ask_lm(user["role"], user["history"], is_short=is_short, image_base64=image_base64)
    user["history"].append({"role": "assistant", "content": reply})

    if len(user["history"]) > MAX_HISTORY:
        user["history"] = user["history"][-MAX_HISTORY:]

    await send_reply(update, reply, quote=True)

# ─────────────────────────────────────────────────────────────
#  🚀 Запуск
# ─────────────────────────────────────────────────────────────
async def post_init(app):
    await app.bot.set_my_commands([
        BotCommand("start",   "🚀 Начать работу"),
        BotCommand("role",    "🎭 Задать роль боту"),
        BotCommand("myrole",  "👁 Текущая роль"),
        BotCommand("reset",   "🔄 Сбросить историю"),
        BotCommand("status",  "📊 Статус бота"),
        BotCommand("poll",    "📊 Создать опрос"),
        BotCommand("web",     "🌐 Поиск в интернете"),
        BotCommand("chess",   "♟ Начать шахматы"),
        BotCommand("move",    "♟ Сделать ход"),
        BotCommand("board",   "♟ Показать доску"),
        BotCommand("resign",  "♟ Сдаться"),
        BotCommand("help",    "🆘 Справка"),
    ])
    logger.info("Меню команд установлено.")


def main():
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)

    app = (
        ApplicationBuilder()
        .token(TELEGRAM_TOKEN)
        .post_init(post_init)
        .build()
    )

    app.add_handler(CommandHandler("start",   cmd_start))
    app.add_handler(CommandHandler("help",    cmd_help))
    app.add_handler(CommandHandler("role",    cmd_role))
    app.add_handler(CommandHandler("myrole",  cmd_myrole))
    app.add_handler(CommandHandler("reset",   cmd_reset))
    app.add_handler(CommandHandler("status",  cmd_status))
    app.add_handler(CommandHandler("poll",    cmd_poll))
    app.add_handler(CommandHandler("web",     cmd_web))
    app.add_handler(CommandHandler("chess",   cmd_chess))
    app.add_handler(CommandHandler("move",    cmd_move))
    app.add_handler(CommandHandler("board",   cmd_board))
    app.add_handler(CommandHandler("resign",  cmd_resign))
    app.add_handler(MessageHandler((filters.TEXT | filters.PHOTO) & ~filters.COMMAND, handle_message))

    logger.info("✅ Бот запущен. Ожидаю сообщений...")
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
