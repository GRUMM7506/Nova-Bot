import re
import html
import random
import logging
import chess
from telegram import Update
from telegram.ext import ContextTypes
from telegram.constants import ParseMode
from src.database import chess_games

logger = logging.getLogger(__name__)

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
    return "шахмат" in lowered and any(
        word in lowered for word in ("нач", "игра", "парти", "сыгра", "дос")
    )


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
    san_match = re.search(
        r"\b([KQRBN]?[a-h]?[1-8]?x?[a-h][1-8](?:=[QRBN])?[+#]?|O-O-O|O-O)\b", cleaned
    )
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
    chess_games[chat_id] = {
        "board": board,
        "human_color": chess.BLACK if bot_starts else chess.WHITE
    }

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


async def cmd_chess(update: Update, context: ContextTypes.DEFAULT_TYPE):
    bot_starts = (
        context.args
        and context.args[0].lower() in ("black", "черные", "чёрные", "чёрный", "черный")
    )
    await start_chess_game(update, bot_starts=bot_starts)


async def cmd_move(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = " ".join(context.args).strip()
    if not text:
        await update.message.reply_text(
            "Напиши ход: `/move e4` или `/move Nf3`", parse_mode=ParseMode.MARKDOWN
        )
        return
    handled = await handle_chess_move(update, text)
    if not handled:
        await update.message.reply_text(
            "Не понял ход или он нелегален. Пример: `e4`, `Nf3`, `e2e4`.",
            parse_mode=ParseMode.MARKDOWN,
        )


async def cmd_board(update: Update, context: ContextTypes.DEFAULT_TYPE):
    game = get_chess_game(update.effective_chat.id)
    if not game:
        await update.message.reply_text(
            "Сейчас нет шахматной партии. Начать: `/chess`", parse_mode=ParseMode.MARKDOWN
        )
        return
    await send_chess_board(update, game["board"], "Текущая позиция:")


async def cmd_resign(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if chess_games.pop(update.effective_chat.id, None):
        await update.message.reply_text("Партия завершена.")
    else:
        await update.message.reply_text("Активной шахматной партии нет.")
