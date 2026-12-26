from pymongo import ASCENDING, DESCENDING, MongoClient, ReturnDocument

from .config import settings

_db = None


def db():
    global _db
    if _db is None:
        _db = MongoClient(settings.mongodb_uri, serverSelectionTimeoutMS=8000, tz_aware=True)[settings.mongodb_db]
    return _db


def ensure_indexes():
    """Chỉ tạo index cho 2 collection riêng của bot. Index của `movies`, `jobs` do crawler tạo."""
    d = db()
    d.bot_sessions.create_index("created_at", expireAfterSeconds=7 * 86400)
    d.bot_sessions.create_index([("chat_id", ASCENDING), ("awaiting", ASCENDING)])
    d.bot_updates.create_index("created_at", expireAfterSeconds=2 * 86400)


# --- Cấp id phim: giống hệt crawler/db.py ---

def sync_counter(name: str = "movies") -> None:
    """Đưa bộ đếm lên ít nhất bằng id lớn nhất đang có trong bảng (không bao giờ hạ xuống)."""
    top = db()[name].find_one({"id": {"$type": "number"}}, {"id": 1}, sort=[("id", DESCENDING)])
    if top:
        db().counters.update_one({"_id": name}, {"$max": {"seq": int(top["id"])}}, upsert=True)


def next_id(name: str = "movies") -> int:
    c = db().counters.find_one_and_update({"_id": name}, {"$inc": {"seq": 1}}, upsert=True,
                                          return_document=ReturnDocument.AFTER)
    return c["seq"]
