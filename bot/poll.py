"""Chạy bot ngay trên máy, không cần địa chỉ công khai:

    python -m bot.poll

Telegram không cho vừa webhook vừa polling, nên lúc chạy thì gỡ webhook của bản trên Render, tắt bằng Ctrl+C thì đặt lại.
"""
import logging
import time

from . import telegram as tg
from .db import ensure_indexes
from .handlers import handle_update

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("bot.poll")


def main():
    ensure_indexes()
    old_url = tg.call("getWebhookInfo").get("url")
    tg.call("deleteWebhook")
    log.info("Bot @%s đang chạy. Bấm Ctrl+C để tắt.", tg.call("getMe").get("username"))
    offset = 0
    try:
        while True:
            try:
                updates = tg.call("getUpdates", offset=offset, timeout=50, allowed_updates=["message", "callback_query"])
            except tg.TelegramError as e:
                log.error("%s. Thử lại sau 5 giây", e)
                time.sleep(5)
                continue
            for u in updates:
                offset = u["update_id"] + 1
                try:
                    handle_update(u)
                except Exception:
                    log.exception("Xử lý update lỗi")
    except KeyboardInterrupt:
        pass
    finally:
        if old_url:
            tg.set_webhook(old_url)
            log.info("Đã đặt lại webhook cho bản trên Render")


if __name__ == "__main__":
    main()
