import re
import html
import asyncio
import logging
from telegram.constants import ParseMode
from src import config

logger = logging.getLogger(__name__)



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


def strip_html(raw_html: str) -> str:
    text = re.sub(r"(?is)<(script|style).*?>.*?</\1>", " ", raw_html)
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def split_long(text: str, limit: int = config.TG_LIMIT) -> list[str]:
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


def get_message_author(msg) -> str:
    user = msg.from_user
    if not user:
        return "неизвестный пользователь"

    name = user.first_name or "Без имени"
    if user.last_name:
        name += f" {user.last_name}"
    username = f"@{user.username}" if user.username else "без юзернейма"
    return f"{name} ({username})"


async def send_reply(update, text: str, quote: bool = True):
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
            await asyncio.sleep(config.MSG_DELAY)


