"""Đọc/ghi `movies` và `jobs` theo đúng cấu trúc mà crawler và web phim đang dùng (xem docs/MONGODB.md ở repo crawler)."""
import re
import threading
from datetime import datetime, timezone

from bson import ObjectId
from pymongo.errors import DuplicateKeyError

from .config import settings
from .db import db, next_id, sync_counter
from .text import no_accent, search_text, slugify

MAX_TITLE = 200  # giới hạn của trang crawler
_job_lock = threading.Lock()  # tính số tập và thêm job phải liền nhau, để 2 link không nhận cùng số tập


def now():
    return datetime.now(timezone.utc)


# --- Phim ---

def list_movies(q: str = "", page: int = 0, size: int = 8) -> tuple[list[dict], int]:
    """Trả về (phim của trang, tổng số phim), phim mới cập nhật đứng trước."""
    match = {"search_text": {"$regex": re.escape(no_accent(q))}} if q.strip() else {}
    total = db().movies.count_documents(match)
    cur = (db().movies.find(match, {"_id": 0, "id": 1, "title": 1, "seasons.number": 1, "seasons.episodes.number": 1})
           .sort([("updated_at", -1), ("id", -1)]).skip(page * size).limit(size))
    return list(cur), total


def get_movie(movie_id: int) -> dict | None:
    return db().movies.find_one({"id": movie_id}, {"_id": 0})


def find_same_title(title: str) -> dict | None:
    slug = slugify(title)
    return db().movies.find_one({"slug": slug}, {"_id": 0, "id": 1, "title": 1}) if slug else None


def _insert_movie(title: str) -> dict:
    t, mid = now(), next_id()
    slug = slugify(title) or f"phim-{mid}"
    if db().movies.find_one({"slug": slug}):
        slug = f"{slug}-{mid}"
    doc = {"title": title, "origin_title": "", "type": settings.default_movie_type, "year": t.year, "genres": [],
           "quality": "HD", "description": "", "poster_url": "", "banner_url": "", "status": "ongoing",
           "schedule_days": [], "views": 0, "likes": 0, "rating": 0, "seasons": [], "next_season": None,
           "id": mid, "slug": slug, "created_at": t, "updated_at": t}
    doc["search_text"] = search_text(doc)
    db().movies.insert_one(doc)
    doc.pop("_id", None)
    return doc


def create_movie(title: str) -> dict:
    """Thêm phim mới. Nếu id hoặc slug vừa bị trùng thì lấy số khác và thử lại (giống crawler)."""
    for attempt in range(5):
        try:
            return _insert_movie(title)
        except DuplicateKeyError as e:
            key = (e.details or {}).get("keyPattern", {})
            if attempt == 4 or not ({"id", "slug"} & set(key)):
                raise
            if "id" in key:
                sync_counter()


def delete_empty_movie(movie_id: int) -> bool:
    """Xoá phim vừa tạo nhầm: chỉ khi chưa có phần/tập nào và không còn job nào khác."""
    if db().jobs.find_one({"movie_id": movie_id, "status": {"$ne": "cancelled"}}):
        return False
    return bool(db().movies.delete_one({"id": movie_id, "seasons": []}).deleted_count)


# --- Job ---

class EpisodeTaken(RuntimeError):
    """Số tập vừa xác nhận đã bị link khác lấy mất."""


def next_choices(movie: dict) -> list[tuple[int, int]]:
    """Các (phần, tập) có thể thêm: tập tiếp theo của phần mới nhất, rồi tập 1 của phần kế tiếp.
    Tính cả tập đã có lẫn job (đang chờ, đang tải, lỗi...), chỉ bỏ qua job đã huỷ.
    Phần mới nhất chưa có tập nào thì chỉ có 1 lựa chọn."""
    used = {s["number"]: max([e["number"] for e in s.get("episodes", [])], default=0) for s in movie.get("seasons", [])}
    for j in db().jobs.find({"movie_id": movie["id"], "status": {"$ne": "cancelled"}}, {"season": 1, "episode": 1}):
        used[j["season"]] = max(used.get(j["season"], 0), j["episode"])
    season = max(used, default=1)
    last = used.get(season, 0)
    return [(season, last + 1)] + ([(season + 1, 1)] if last else [])


def add_job(job_id: ObjectId, movie: dict, season: int, episode: int, url: str, source_key: str = "") -> dict:
    """Thêm job vào hàng chờ. Dùng `job_id` cho trước nên gọi lại nhiều lần vẫn chỉ có 1 job.
    Báo EpisodeTaken nếu (phần, tập) không còn là lựa chọn hợp lệ."""
    with _job_lock:
        old = db().jobs.find_one({"_id": job_id})
        if old:
            return old
        if (season, episode) not in next_choices(movie):
            raise EpisodeTaken()
        t = now()
        doc = {"_id": job_id, "url": url, "movie_id": movie["id"], "movie_title": movie["title"], "season": season,
               "episode": episode, "sub": settings.default_sub, "status": "queued", "progress": 0, "phase": "Đang chờ",
               "attempts": 0, "error": "", "created_at": t, "updated_at": t, "source_key": source_key}
        db().jobs.insert_one(doc)
        return doc


def cancel_job(job_id: ObjectId) -> bool:
    """Chỉ huỷ được job crawler chưa tải (giống nút Huỷ ở trang crawler)."""
    return bool(db().jobs.update_one({"_id": job_id, "status": {"$in": ["queued", "paused"]}},
                                     {"$set": {"status": "cancelled", "phase": "Đã huỷ", "updated_at": now()}}
                                     ).modified_count)


def find_duplicate(url: str, source_key: str = "") -> str:
    """Mô tả nơi link này đã được thêm, hoặc chuỗi rỗng."""
    same = [{"url": url}] + ([{"source_key": source_key}] if source_key else [])
    j = db().jobs.find_one({"$or": same, "status": {"$ne": "cancelled"}}, sort=[("created_at", -1)])
    if j:
        return f"{j.get('movie_title', '')}, phần {j['season']} tập {j['episode']}"
    m = db().movies.find_one({"seasons.episodes.origin_url": url}, {"title": 1, "seasons": 1})
    if m:
        for s in m["seasons"]:
            for e in s.get("episodes", []):
                if e.get("origin_url") == url:
                    return f"{m['title']}, phần {s['number']} tập {e['number']}"
    return ""
