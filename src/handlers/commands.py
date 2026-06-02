import logging
from telegram import Update
from telegram.ext import ContextTypes
from telegram.constants import ParseMode, ChatAction
from src import config
from src.database import get_user, get_memory_key
from src.utils.text import escape_md, send_reply
from src.features.polls import build_poll_from_text
from src.services.currency import is_currency_question, get_cbr_currency_rates
from src.services.schedule import is_schedule_question, build_schedule_context
from src.services.web_search import build_web_context
from src.services.ai.factory import get_ai_provider

logger = logging.getLogger(__name__)


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    name = update.effective_user.first_name or "друг"
    text = (
        f"🤖 *Привет, {escape_md(name)}\\!*\n\n"
        "Я — локальный ИИ\\-ассистент через *LM Studio* или другие API\\.\n"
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
    user = get_user(get_memory_key(update))

    if not context.args:
        await update.message.reply_text(
            "🎭 *Текущая роль:*\n\n"
            f"_{escape_md(user['role'])}_\n\n"
            "Чтобы изменить: `/role Новая роль`",
            parse_mode=ParseMode.MARKDOWN_V2,
        )
        return

    new_role = " ".join(context.args)
    user["role"] = new_role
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
    user = get_user(get_memory_key(update))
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

    # Show active provider name in status
    model_name = config.LM_MODEL
    if config.AI_PROVIDER == "openai":
        model_name = config.OPENAI_MODEL
    elif config.AI_PROVIDER == "gemini":
        model_name = config.GEMINI_MODEL

    await update.message.reply_text(
        "📊 *Статус бота*\n\n"
        f"🤖 Провайдер: `{escape_md(config.AI_PROVIDER.upper())}`\n"
        f"🤖 Модель: `{escape_md(model_name)}`\n"
        f"💬 Сообщений в памяти: `{hist}` / `{config.MAX_HISTORY}`\n"
        f"🎭 Роль: _{role_preview}_\n"
        f"🌡 Temperature: `{config.TEMPERATURE}`\n"
        f"📝 Max tokens: `{config.MAX_TOKENS}`",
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
        await update.message.reply_text(
            "Напиши так: `/web что найти в интернете`", parse_mode=ParseMode.MARKDOWN
        )
        return

    await context.bot.send_chat_action(chat_id=update.effective_chat.id, action=ChatAction.TYPING)
    if is_currency_question(query):
        rates = await get_cbr_currency_rates()
        if rates:
            await send_reply(update, rates, quote=True)
        else:
            await update.message.reply_text("Не смог получить курс с сайта ЦБ РФ.")
        return

    web_context = (
        await build_schedule_context(update.effective_chat.id, query)
        if is_schedule_question(query)
        else await build_web_context(query)
    )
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
    ai_provider = get_ai_provider()
    reply = await ai_provider.ask_lm(
        user["role"], [{"role": "user", "content": prompt}], is_short=False
    )
    await send_reply(update, reply, quote=True)
