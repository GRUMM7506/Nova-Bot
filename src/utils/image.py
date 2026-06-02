import base64
import logging
from telegram import Update
from telegram.ext import ContextTypes

logger = logging.getLogger(__name__)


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
