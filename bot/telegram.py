"""Gọi Telegram Bot API."""
import logging

import httpx

from .config import settings

log = logging.getLogger("bot.telegram")
_client = httpx.Client(timeout=httpx.Timeout(20, read=65))


class TelegramError(RuntimeError):
    pass


def call(method: str, **params):
    try:
        r = _client.post(f"https://api.telegram.org/bot{settings.telegram_bot_token}/{method}", json=params)
        data = r.json()
    except (httpx.HTTPError, ValueError) as e:
        # Không đưa nguyên lỗi ra log: địa chỉ trong đó có token
        raise TelegramError(f"{method}: không gọi được Telegram ({type(e).__name__})") from None
    if not data.get("ok"):
        raise TelegramError(f"{method}: {data.get('description', r.status_code)}")
    return data["result"]


def keyboard(rows: list[list[tuple[str, str]]]) -> dict:
    return {"inline_keyboard": [[{"text": t, "callback_data": d} for t, d in row] for row in rows]}


def send(chat_id: int, text: str, rows=None) -> dict:
    return call("sendMessage", chat_id=chat_id, text=text[:4096], link_preview_options={"is_disabled": True},
                **({"reply_markup": keyboard(rows)} if rows else {}))


def edit(chat_id: int, message_id: int, text: str, rows=None) -> None:
    try:
        call("editMessageText", chat_id=chat_id, message_id=message_id, text=text[:4096],
             link_preview_options={"is_disabled": True}, reply_markup=keyboard(rows or []))
    except TelegramError as e:
        if "not modified" not in str(e):
            raise


def answer(callback_id: str, text: str = "") -> None:
    """Tắt biểu tượng chờ trên nút. Nút bấm lúc bot đang ngủ có thể đã quá hạn trả lời: bỏ qua lỗi."""
    try:
        call("answerCallbackQuery", callback_query_id=callback_id, text=text[:200])
    except TelegramError as e:
        log.info("%s", e)


def set_webhook(url: str) -> None:
    # max_connections=1: Telegram gửi từng tin một, xử lý đúng thứ tự
    call("setWebhook", url=url, secret_token=settings.webhook_secret, max_connections=1,
         allowed_updates=["message", "callback_query"])
