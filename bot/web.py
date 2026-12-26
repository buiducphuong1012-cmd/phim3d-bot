"""Chạy bot bằng webhook (dùng trên Render):

    uvicorn bot.web:app --host 0.0.0.0 --port 10000
"""
import logging
import secrets
from contextlib import asynccontextmanager

from fastapi import Body, FastAPI, Header, HTTPException

from . import telegram as tg
from .config import settings
from .db import ensure_indexes
from .handlers import handle_update

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)  # httpx ghi cả địa chỉ có token vào log
log = logging.getLogger("bot.web")
PATH = "/telegram/webhook"
state = {"mongodb": False, "webhook": False}


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Lỗi ở đây không làm bot dừng hẳn: xem log hoặc mở /health để biết phần nào hỏng
    try:
        ensure_indexes()
        state["mongodb"] = True
    except Exception as e:
        log.error("Không kết nối được MongoDB: %s", str(e)[:300])
    if settings.base_url:
        try:
            tg.set_webhook(settings.base_url + PATH)
            state["webhook"] = True
            log.info("Đã đăng ký webhook")
        except tg.TelegramError as e:
            log.error("Không đăng ký được webhook: %s", e)
    else:
        log.warning("Chưa có địa chỉ công khai nên không đăng ký webhook. Chạy trên máy thì dùng: python -m bot.poll")
    if not settings.allowed_ids:
        log.warning("Chưa đặt ALLOWED_USER_IDS: bot chỉ trả lời ID của người nhắn")
    yield


app = FastAPI(title="Phim3D Bot", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


@app.api_route("/health", methods=["GET", "HEAD"])
def health():
    """`mongodb`, `webhook`: kết quả lúc khởi động."""
    return {"ok": True, **state}


@app.post(PATH)
def webhook(update: dict = Body(), x_telegram_bot_api_secret_token: str = Header("")):
    if not secrets.compare_digest(x_telegram_bot_api_secret_token.encode(), settings.webhook_secret.encode()):
        raise HTTPException(403)
    handle_update(update)
    return {"ok": True}
