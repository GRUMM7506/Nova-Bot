import asyncio
import logging
import dotenv
from telegram import BotCommand
from telegram.ext import (
    ApplicationBuilder,
    CommandHandler,
    MessageHandler,
    filters,
)

# Load environment variables from .env file before importing config
dotenv.load_dotenv()

from src import config
from src.handlers.commands import (
    cmd_start,
    cmd_help,
    cmd_role,
    cmd_myrole,
    cmd_reset,
    cmd_status,
    cmd_poll,
    cmd_web,
)
from src.handlers.messages import handle_message
from src.games.chess_game import cmd_chess, cmd_move, cmd_board, cmd_resign

logging.basicConfig(
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)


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
        .token(config.TELEGRAM_TOKEN)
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
    app.add_handler(
        MessageHandler((filters.TEXT | filters.PHOTO) & ~filters.COMMAND, handle_message)
    )

    logger.info("✅ Бот запущен. Ожидаю сообщений...")
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
