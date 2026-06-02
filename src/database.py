from datetime import datetime
from telegram import Update
from src import config

# In-memory storage structures
users: dict[int | tuple[int, int], dict] = {}
chess_games: dict[int, dict] = {}
chat_reputation: dict[int, dict[str, dict]] = {}


def get_user(memory_key: int | tuple[int, int]) -> dict:
    if memory_key not in users:
        users[memory_key] = {
            "role": config.DEFAULT_ROLE,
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
