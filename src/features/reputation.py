import re
from telegram import Update
from src.database import chat_reputation
from src.utils.text import get_message_author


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
