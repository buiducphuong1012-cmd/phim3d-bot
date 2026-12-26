"""Đọc tiêu đề video từ link (không tải video, không phân tích tiêu đề)."""
import logging
import re
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout

import yt_dlp

from .config import settings

log = logging.getLogger("bot.title")
_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="title")

# Tiêu đề chung chung khi Facebook không cho xem video (trang đăng nhập, trang lỗi) hoặc video không có tiêu đề
_USELESS = re.compile(r"^(facebook|log ?in(to)?\b.*|đăng nhập\b.*|error|video|watch|reels?|facebook video #\d+|"
                      r"this content isn't available.*|content not found|discover popular videos.*)$", re.I)


def clean(title: str | None) -> str:
    """Gộp khoảng trắng và bỏ tiêu đề vô nghĩa. Nội dung tiêu đề giữ nguyên."""
    t = re.sub(r"\s+", " ", title or "").strip()
    return "" if _USELESS.match(t) else t


def _extract(url: str) -> dict:
    opts = {"quiet": True, "no_warnings": True, "skip_download": True, "noplaylist": True, "playlist_items": "1",
            "ignore_no_formats_error": True, "socket_timeout": 10, "retries": 1, "extractor_retries": 1,
            "cachedir": False}
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=False) or {}
    first = next((e for e in info.get("entries") or [] if e), None)
    title = clean(info.get("title")) or clean((first or {}).get("title"))
    v = first or info
    key = f"{v['extractor_key'].lower()}:{v['id']}" if v.get("id") and v.get("extractor_key") else ""
    # Trình đọc trang web chung (Generic) không có id thật của video nên không dùng để so trùng
    return {"title": title, "source_key": "" if key.startswith("generic:") else key}


def fetch(url: str) -> dict:
    """{title, source_key}. Không đọc được thì trả về chuỗi rỗng, không báo lỗi."""
    try:
        return _pool.submit(_extract, url).result(timeout=settings.title_timeout)
    except FutureTimeout:
        log.warning("Đọc tiêu đề quá %ss", settings.title_timeout)
    except Exception as e:
        log.warning("Không đọc được tiêu đề: %s", str(e)[:300])
    return {"title": "", "source_key": ""}
