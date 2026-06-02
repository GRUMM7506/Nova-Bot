import os

# --- Load Environment Variables ---
TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN", "token")
AI_PROVIDER = os.getenv("AI_PROVIDER", "lm_studio").lower()

# LM Studio Configuration
LM_STUDIO_URL = os.getenv("LM_STUDIO_URL", "http://localhost:1234/v1/chat/completions")
LM_MODEL = os.getenv("LM_MODEL", "google/gemma-4-e4b")

# OpenAI Configuration
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini")

# Gemini Configuration
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-1.5-flash")

# Bot Settings
TEMPERATURE = float(os.getenv("TEMPERATURE", "0.7"))
MAX_HISTORY = int(os.getenv("MAX_HISTORY", "20"))
MAX_TOKENS = int(os.getenv("MAX_TOKENS", "4096"))
TG_LIMIT = int(os.getenv("TG_LIMIT", "4000"))
MSG_DELAY = float(os.getenv("MSG_DELAY", "0.6"))

# Logging & Search
LOG_CONTEXT_LINES = int(os.getenv("LOG_CONTEXT_LINES", "14"))
LOG_SEARCH_LIMIT = int(os.getenv("LOG_SEARCH_LIMIT", "1200"))
WEB_SEARCH_RESULTS = int(os.getenv("WEB_SEARCH_RESULTS", "4"))
WEB_PAGE_CHARS = int(os.getenv("WEB_PAGE_CHARS", "12000"))
SHORT_MSG_THRESHOLD = int(os.getenv("SHORT_MSG_THRESHOLD", "60"))

# Schedule URLs (comma-separated list)
schedule_urls_raw = os.getenv(
    "SCHEDULE_URLS",
    "https://msu.tj/ru/timetable?faculty=1&direction=1&course=2&day=all"
)
SCHEDULE_URLS = [url.strip() for url in schedule_urls_raw.split(",") if url.strip()]

# --- Constants & Prompts ---
DEFAULT_ROLE = (
    "Ты умный и дружелюбный ИИ-ассистент. "
    "Отвечаешь чётко, по делу и с уважением к собеседнику. "
    "Если не знаешь ответа — честно говоришь об этом."
)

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
