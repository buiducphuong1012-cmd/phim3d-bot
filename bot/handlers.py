"""Hội thoại của bot. Mỗi link là một phiên trong collection `bot_sessions`, nên bot ngủ hay khởi động lại vẫn làm tiếp được,
và gửi nhiều link cùng lúc không lẫn vào nhau.

Trạng thái phiên: open -> saving -> done -> undone, hoặc open -> closed (bỏ qua).
Dữ liệu trên nút: "<việc>:<id phiên>[:<tham số>]", tối đa 64 byte.
"""
import logging
import re

from bson import ObjectId
from bson.errors import InvalidId
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

from . import store, telegram as tg, title as titles
from .config import settings
from .db import db

log = logging.getLogger("bot")
PAGE = 8
MAX_LINKS = 10
URL_RE = re.compile(r"https?://[^\s<>\"']+", re.I)
HELP = ("Gửi hoặc share link video vào đây. Tôi đọc tiêu đề rồi hỏi bạn tạo phim mới hay cập nhật phim cũ, "
        "sau đó thêm job vào hàng chờ của crawler.")


def handle_update(update: dict) -> None:
    """Xử lý 1 update. Telegram có thể gửi lại cùng một update, mỗi update chỉ xử lý 1 lần."""
    msg, cb = update.get("message"), update.get("callback_query")
    src = msg or cb
    if not src or not src.get("from"):
        return
    user_id = src["from"]["id"]
    chat = (msg or cb.get("message") or {}).get("chat") or {}
    if chat.get("type") != "private":
        return
    if user_id not in settings.allowed_ids:
        # Chưa cấu hình ai được dùng: cho biết ID để điền. Đã cấu hình: im lặng với người lạ.
        if msg and not settings.allowed_ids:
            tg.send(chat["id"], f"ID Telegram của bạn là {user_id}. Điền số này vào ALLOWED_USER_IDS rồi khởi động lại bot.")
        return
    try:
        try:
            db().bot_updates.insert_one({"_id": update["update_id"], "created_at": store.now()})
        except DuplicateKeyError:
            return
        if cb:
            _on_button(cb, chat["id"])
        else:
            _on_message(msg, chat["id"])
    except Exception as e:
        log.exception("Xử lý update lỗi")
        try:
            tg.send(chat["id"], f"Có lỗi ({type(e).__name__}), chưa làm xong bước vừa rồi. Bạn thử lại giúp tôi.")
        except tg.TelegramError:
            log.error("Không báo được lỗi cho người dùng")


# --- Tin nhắn ---

def links_in(msg: dict) -> list[str]:
    text = msg.get("text") or msg.get("caption") or ""
    ents = msg.get("entities") or msg.get("caption_entities") or []
    found = URL_RE.findall(text) + [e["url"] for e in ents if e.get("type") == "text_link" and e.get("url")]
    return list(dict.fromkeys(u.rstrip(".,;!?)]}»”") for u in found))


def _on_message(msg: dict, chat_id: int) -> None:
    text = (msg.get("text") or "").strip()
    links = links_in(msg)
    if links:
        for url in links[:MAX_LINKS]:
            _new_link(chat_id, url)
        if len(links) > MAX_LINKS:
            tg.send(chat_id, f"Tôi chỉ nhận {MAX_LINKS} link mỗi tin. Bạn gửi lại {len(links) - MAX_LINKS} link còn lại nhé.")
        return
    if text and not text.startswith("/"):
        s = db().bot_sessions.find_one({"chat_id": chat_id, "state": "open", "awaiting": {"$in": ["title", "search"]}})
        if s:
            _set(s, awaiting="")
            if s["awaiting"] == "title":
                name = re.sub(r"\s+", " ", text)[:store.MAX_TITLE]
                s = _set(s, title=name)
                _ask_new(s, new_message=True)
            else:
                s = _set(s, query=text[:100])
                _show_movies(s, 0, new_message=True)
            return
    tg.send(chat_id, HELP)


def _new_link(chat_id: int, url: str) -> None:
    m = tg.send(chat_id, f"Đang đọc tiêu đề...\n{url}")
    info = titles.fetch(url)
    s = {"_id": ObjectId(), "chat_id": chat_id, "message_id": m["message_id"], "url": url, "title": info["title"],
         "source_key": info["source_key"], "duplicate": store.find_duplicate(url, info["source_key"]),
         "query": "", "awaiting": "", "state": "open", "movie_id": None, "created_movie": False, "created_at": store.now()}
    db().bot_sessions.insert_one(s)
    _show_start(s)


# --- Phiên ---

def _set(s: dict, **fields) -> dict:
    return db().bot_sessions.find_one_and_update({"_id": s["_id"]}, {"$set": fields}, return_document=ReturnDocument.AFTER)


def _await(s: dict, what: str) -> dict:
    """Tin nhắn chữ tiếp theo thuộc về phiên này (và chỉ phiên này)."""
    db().bot_sessions.update_many({"chat_id": s["chat_id"], "awaiting": {"$ne": ""}}, {"$set": {"awaiting": ""}})
    return _set(s, awaiting=what)


def _show(s: dict, text: str, rows=None, new_message: bool = False) -> None:
    """Sửa tin nhắn của phiên, hoặc gửi tin mới (khi người dùng vừa gõ chữ, tin cũ đã trôi lên trên) và gỡ nút ở tin cũ."""
    if not new_message:
        tg.edit(s["chat_id"], s["message_id"], text, rows)
        return
    m = tg.send(s["chat_id"], text, rows)
    _set(s, message_id=m["message_id"])
    try:
        tg.call("editMessageReplyMarkup", chat_id=s["chat_id"], message_id=s["message_id"], reply_markup=tg.keyboard([]))
    except tg.TelegramError as e:
        log.info("%s", e)


def _show_start(s: dict) -> None:
    head = s["title"][:1000] or "Không đọc được tiêu đề từ link này. Bạn vẫn thêm được, chỉ cần tự gõ tên nếu là phim mới."
    dup = f"\n\n⚠️ Link này đã được thêm trước đó: {s['duplicate']}." if s["duplicate"] else ""
    sid = s["_id"]
    _show(s, f"{head}\n{s['url']}{dup}\n\nĐây là phim mới hay phim đã có?",
          [[("🆕 Tạo phim mới", f"new:{sid}"), ("📂 Cập nhật phim cũ", f"list:{sid}:0")], [("Bỏ qua", f"skip:{sid}")]])


def _ask_title(s: dict) -> None:
    s = _await(s, "title")
    cur = f"Tên hiện tại (chạm giữ để chép):\n{s['title'][:1000]}\n\n" if s["title"] else ""
    _show(s, f"{cur}Bạn gõ tên phim rồi gửi cho tôi.", [[("⬅️ Quay lại", f"back:{s['_id']}")]])


def _ask_new(s: dict, new_message: bool = False) -> None:
    name = s["title"][:store.MAX_TITLE].strip()
    same = store.find_same_title(name)
    warn = f"\n\n⚠️ Đã có phim trùng tên: {same['title']}. Nếu là phim đó, hãy quay lại và chọn Cập nhật phim cũ." if same else ""
    cut = f"\n\n(Tiêu đề dài hơn {store.MAX_TITLE} ký tự nên đã bị cắt.)" if len(s["title"]) > store.MAX_TITLE else ""
    sid = s["_id"]
    _show(s, f"Tạo phim mới với tên này?\n\n{name}{cut}{warn}",
          [[("✅ Đúng, tạo phim", f"create:{sid}")], [("✏️ Sửa tên", f"name:{sid}"), ("⬅️ Quay lại", f"back:{sid}")]],
          new_message)


def _label(m: dict) -> str:
    """Tên phim kèm tập mới nhất đã lên web."""
    seasons = [s for s in m.get("seasons", []) if s.get("episodes")]
    if seasons:
        s = max(seasons, key=lambda x: x["number"])
        tail = f"P{s['number']} tập {max(e['number'] for e in s['episodes'])}"
    else:
        tail = "chưa có tập"
    t = m["title"]
    return f"{t if len(t) <= 40 else t[:39] + '…'} ({tail})"


def _show_movies(s: dict, page: int, new_message: bool = False) -> None:
    items, total = store.list_movies(s["query"], page, PAGE)
    sid, pages = s["_id"], max(1, -(-total // PAGE))
    rows = [[(_label(m), f"pick:{sid}:{m['id']}")] for m in items]
    nav = ([("◀️ Trước", f"list:{sid}:{page - 1}")] if page > 0 else []) + \
          ([("Sau ▶️", f"list:{sid}:{page + 1}")] if page + 1 < pages else [])
    if nav:
        rows.append(nav)
    rows.append([("🔍 Tìm tên", f"find:{sid}")] + ([("Xem tất cả", f"all:{sid}")] if s["query"] else [])
                + [("⬅️ Quay lại", f"back:{sid}")])
    if s["query"]:
        head = f"Tìm \"{s['query']}\": " + (f"{total} phim." if total else "không có phim nào.")
    else:
        head = "Chọn phim để thêm tập tiếp theo:" if total else "Chưa có phim nào trong database."
    _show(s, head + (f"\nTrang {page + 1}/{pages}" if pages > 1 else ""), rows, new_message)


def _ask_episode(s: dict, movie_id: int, note: str = "") -> None:
    """Hỏi link này là tập tiếp theo hay mở phần mới."""
    movie, sid = store.get_movie(movie_id), s["_id"]
    if not movie:
        _show(s, "Phim này không còn trong database.", [[("Xem danh sách phim", f"list:{sid}:0")]])
        return
    choices = store.next_choices(movie)
    rows = [[(("➕ " if i == 0 else "🆕 Phần mới: ") + f"Phần {p}, tập {t}", f"ep:{sid}:{movie_id}:{p}:{t}")]
            for i, (p, t) in enumerate(choices)]
    p, t = choices[0]
    last = f"Đang có đến phần {p} tập {t - 1} (tính cả job chưa tải xong)." if t > 1 else f"Phần {p} chưa có tập nào."
    _show(s, f"{note}{movie['title']}\n{last}\n{s['url']}\n\nLink này là tập nào?",
          rows + [[("⬅️ Chọn phim khác", f"list:{sid}:0")]])


# --- Nút bấm ---

def _on_button(cb: dict, chat_id: int) -> None:
    action, _, rest = (cb.get("data") or "").partition(":")
    sid, _, arg = rest.partition(":")
    try:
        s = db().bot_sessions.find_one({"_id": ObjectId(sid), "chat_id": chat_id})
    except InvalidId:
        s = None
    if not s:
        tg.answer(cb["id"], "Yêu cầu này đã quá 7 ngày. Bạn gửi lại link nhé.")
        return
    if action == "undo":
        tg.answer(cb["id"])
        _undo(s)
        return
    if s["state"] != "open":
        tg.answer(cb["id"], "Link này đã xử lý rồi.")
        return
    tg.answer(cb["id"])
    if action == "name" or (action == "new" and not s["title"]):
        _ask_title(s)
        return
    if action == "find":
        s = _await(s, "search")
        _show(s, "Bạn gõ tên phim cần tìm (không dấu cũng được) rồi gửi cho tôi.", [[("⬅️ Quay lại", f"list:{sid}:0")]])
        return
    if s["awaiting"]:  # bấm nút khác nghĩa là không gõ chữ nữa
        s = _set(s, awaiting="")
    if action == "back":
        _show_start(_set(s, query=""))
    elif action == "new":
        _ask_new(s)
    elif action == "list":
        _show_movies(s, max(0, int(arg or 0)))
    elif action == "all":
        _show_movies(_set(s, query=""), 0)
    elif action == "skip":
        s = _set(s, state="closed")
        _show(s, f"Đã bỏ qua.\n{s['url']}")
    elif action == "create":
        _save(s, None)
    elif action == "pick":
        _ask_episode(s, int(arg))
    elif action == "ep":
        _save(s, *map(int, arg.split(":")))


def _save(s: dict, movie_id: int | None, season: int = 1, episode: int = 1) -> None:
    """Tạo phim (nếu movie_id là None) và thêm job. Bấm nút 2 lần liên tiếp chỉ có tác dụng 1 lần."""
    if not db().bot_sessions.update_one({"_id": s["_id"], "state": "open"}, {"$set": {"state": "saving"}}).modified_count:
        return
    try:
        if movie_id is None:
            # Lần trước đã tạo phim nhưng lỗi khi thêm job: dùng lại phim đó
            movie = store.get_movie(s["movie_id"]) if s["created_movie"] else None
            if not movie:
                movie = store.create_movie(s["title"][:store.MAX_TITLE].strip())
                _set(s, movie_id=movie["id"], created_movie=True)
        else:
            movie = store.get_movie(movie_id)
            if not movie:
                _set(s, state="open")
                _show(s, "Phim này không còn trong database.", [[("Xem danh sách phim", f"list:{s['_id']}:0")]])
                return
            if s["created_movie"] and s["movie_id"] != movie_id:
                store.delete_empty_movie(s["movie_id"])  # phim tạo dở ở lần bấm lỗi trước, giờ không dùng nữa
            _set(s, movie_id=movie_id, created_movie=s["created_movie"] and s["movie_id"] == movie_id)
        job = store.add_job(s["_id"], movie, season, episode, s["url"], s["source_key"])
    except store.EpisodeTaken:
        s = _set(s, state="open")
        _ask_episode(s, movie["id"], "⚠️ Số tập vừa thay đổi vì có link khác được thêm. Bạn chọn lại nhé.\n\n")
        return
    except Exception:
        _set(s, state="open")  # cho bấm lại
        raise
    s = _set(s, state="done")
    what = "Đã tạo phim mới và thêm job" if s["created_movie"] else "Đã thêm job"
    _show(s, f"✅ {what}\n\n{movie['title']}\nPhần {job['season']}, tập {job['episode']}\n{s['url']}\n\n"
             "Crawler sẽ tự tải khi bạn bật.", [[("↩️ Huỷ job này", f"undo:{s['_id']}")]])


def _undo(s: dict) -> None:
    if s["state"] != "done":
        return
    job = db().jobs.find_one({"_id": s["_id"]})
    if not store.cancel_job(s["_id"]):
        status = (job or {}).get("status")
        why = {"done": "đã tải xong", "failed": "đã chạy và bị lỗi", "cancelled": "đã được huỷ từ trước"}.get(status, "đang tải")
        tg.send(s["chat_id"], f"Không huỷ được: job {why}. Bạn xem ở trang crawler nhé." if job else "Job này không còn nữa.")
        return
    gone = s["created_movie"] and store.delete_empty_movie(s["movie_id"])
    s = _set(s, state="undone")
    _show(s, f"Đã huỷ job {job['movie_title']}, phần {job['season']} tập {job['episode']}"
             + (" và xoá phim vừa tạo" if gone else "") + f".\n{s['url']}\n\nMuốn thêm lại thì gửi lại link.")
