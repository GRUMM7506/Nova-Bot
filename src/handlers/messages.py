import re
import random
import logging
from telegram import Update
from telegram.ext import ContextTypes
from telegram.constants import ChatAction
from src import config
from src.database import get_user, get_memory_key
from src.utils.text import get_message_author, send_reply
from src.utils.image import get_image_base64
from src.services.chat_logger import (
    log_incoming_message,
    is_plus_voters_question,
    get_plus_voters_from_log,
    is_participants_question,
    get_seen_chat_participants,
    should_use_chat_log_context,
)
from src.services.currency import is_currency_question, get_cbr_currency_rates
from src.services.schedule import is_schedule_question, build_schedule_context
from src.services.web_search import should_use_web, build_web_context
from src.services.ai.factory import get_ai_provider
from src.games.chess_game import (
    is_chess_start_request,
    start_chess_game,
    handle_chess_move,
    get_chess_game,
)
from src.features.polls import is_poll_request, send_poll_from_request
from src.features.custom_commands import build_custom_command_reply, CUSTOM_COMMAND_TRIGGERS
from src.features.reputation import build_reputation_reply
from src.features.roast import build_roast_reply, ROAST_TRIGGERS

logger = logging.getLogger(__name__)


def should_respond_in_group(update: Update, bot_username: str) -> bool:
    msg = update.message
    if not msg:
        return False

    # Кто-то ответил на сообщение бота
    if (
        msg.reply_to_message
        and msg.reply_to_message.from_user
        and msg.reply_to_message.from_user.username == bot_username
    ):
        return True

    # Упомянули бота @username
    if msg.entities:
        for entity in msg.entities:
            if entity.type == "mention":
                mention = msg.text[entity.offset : entity.offset + entity.length]
                if mention.lstrip("@").lower() == bot_username.lower():
                    return True

    return False


def clean_mention(text: str, bot_username: str) -> str:
    """Убираем @упоминание бота из текста перед отправкой в модель."""
    return re.sub(rf"@{re.escape(bot_username)}", "", text, flags=re.IGNORECASE).strip()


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
        from src.services.chat_logger import read_recent_chat_log

        recent_log = read_recent_chat_log(chat_id)
        if recent_log:
            parts.append(
                "[Последние сообщения из лога этого чата. Используй их как текущий контекст разговора и различай авторов]\n"
                + recent_log
            )

    if should_use_chat_log_context(text):
        from src.services.chat_logger import read_relevant_chat_log

        relevant_log = read_relevant_chat_log(chat_id, text)
        if relevant_log:
            parts.append("[Релевантные старые сообщения из лога этого чата]\n" + relevant_log)

    return "\n\n".join(dict.fromkeys(part for part in parts if part))


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.message
    if not msg:
        return

    chat = update.effective_chat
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
    ai_provider = get_ai_provider()

    if is_group:
        bot_username = context.bot.username
        if not should_respond_in_group(update, bot_username):
            # Теперь проверяем ключевые слова в РЕАЛЬНОМ тексте сообщения!
            keywords = [
                "ии", "нейросеть", "бот", "nova", "вопрос", "эу", "опрос", "опросник", "🏀",
                "расписание", "интернет", "погугли", "загугли", "шахмат"
            ]
            real_keywords = [
                "ии", "нейросеть", "бот", "nova", "вопрос", "эу", "опрос", "опросник",
                "расписание", "интернет", "погугли", "загугли", "шахмат", "участник",
                "участники", "кто тут", "кто здесь", "кто в группе", "лог", "история",
            ]
            has_keyword = any(
                word in text.lower()
                for word in keywords
                + real_keywords
                + list(ROAST_TRIGGERS)
                + CUSTOM_COMMAND_TRIGGERS
            )
            has_keyword = (
                has_keyword or build_reputation_reply(update, text, dry_run=True) is not None
            )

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
        created = await send_poll_from_request(update, context, text, ai_provider)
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

    if (
        text
        and should_use_web(text)
        and not is_schedule_question(text)
        and not is_currency_question(text)
    ):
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
            reply = await ai_provider.ask_lm(
                user["role"], [{"role": "user", "content": prompt}], is_short=False
            )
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
            await send_reply(
                update, "Не смог получить курс с сайта ЦБ РФ. Попробуй ещё раз чуть позже.", quote=True
            )
        return

    # Контекст на уровне чата (в группе — общий для всех)
    user = get_user(get_memory_key(update))
    is_short = len(text) <= config.SHORT_MSG_THRESHOLD if text else False

    # Если это реплай на чужое сообщение — добавляем контекст цитаты
    history_text = f"[Текущее сообщение от {author}]\n{text}"
    if msg.reply_to_message and msg.reply_to_message.text:
        quoted_author = msg.reply_to_message.from_user.first_name or "пользователь"
        quoted_text = msg.reply_to_message.text[:300]
        history_text = f'[Текущее сообщение от {author}. Отвечает на сообщение от {quoted_author}: "{quoted_text}"]\n{text}'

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

    reply = await ai_provider.ask_lm(
        user["role"], user["history"], is_short=is_short, image_base64=image_base64
    )
    user["history"].append({"role": "assistant", "content": reply})

    if len(user["history"]) > config.MAX_HISTORY:
        user["history"] = user["history"][-config.MAX_HISTORY:]

    await send_reply(update, reply, quote=True)
