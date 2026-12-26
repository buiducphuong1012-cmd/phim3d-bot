"""Chạy với MongoDB thật (TEST_MONGODB_URI), Telegram và việc đọc tiêu đề được giả lập."""
import os
import uuid

import pytest

URI = os.environ.get("TEST_MONGODB_URI")
if not URI:
    pytest.skip("Chưa đặt TEST_MONGODB_URI", allow_module_level=True)
os.environ.update(TELEGRAM_BOT_TOKEN="123:test", ALLOWED_USER_IDS="7", MONGODB_URI=URI,
                  MONGODB_DB=f"phim3d_bot_test_{uuid.uuid4().hex[:8]}", RENDER_EXTERNAL_URL="", WEBHOOK_BASE_URL="",
                  DEFAULT_MOVIE_TYPE="bo", DEFAULT_SUB="vietsub")

from fastapi.testclient import TestClient  # noqa: E402

from bot import handlers, store, telegram, title  # noqa: E402
from bot.config import settings  # noqa: E402
from bot.db import db, ensure_indexes  # noqa: E402
from bot.web import PATH, app  # noqa: E402

FB = "https://www.facebook.com/share/v/abc/"


class Chat:
    """Đóng vai người dùng Telegram."""

    def __init__(self):
        self.n, self.mid, self.msgs, self.calls = 0, 0, {}, []

    def api(self, method, **p):
        self.calls.append((method, p))
        if method == "sendMessage":
            self.mid += 1
            self.msgs[self.mid] = p
            return {"message_id": self.mid}
        if method.startswith("editMessage"):
            self.msgs[p["message_id"]] = {**self.msgs[p["message_id"]], **p}
        return True

    def update(self, user=7, chat_type="private", **kw):
        self.n += 1
        chat = {"id": user, "type": chat_type}
        for k, v in kw.items():
            v["from"] = {"id": user}
            (v if k == "message" else v["message"])["chat"] = chat
        return {"update_id": self.n, **kw}

    def say(self, text, **kw):
        u = self.update(message={"text": text}, **kw)
        handlers.handle_update(u)
        return u

    def buttons(self, mid=None):
        kb = self.msgs[mid or self.mid].get("reply_markup", {}).get("inline_keyboard", [])
        return {b["text"]: b["callback_data"] for row in kb for b in row}

    def text(self, mid=None):
        return self.msgs[mid or self.mid]["text"]

    def press(self, label, mid=None):
        data = next(d for t, d in self.buttons(mid).items() if label in t)
        assert len(data.encode()) <= 64
        self.press_data(data)
        return data

    def press_data(self, data):
        handlers.handle_update(self.update(callback_query={"id": "x", "data": data, "message": {}}))


@pytest.fixture
def chat(monkeypatch):
    for c in ("movies", "jobs", "counters", "bot_sessions", "bot_updates"):
        db()[c].delete_many({})
    ensure_indexes()
    db().movies.create_index("id", unique=True)
    db().movies.create_index("slug", unique=True)
    c = Chat()
    monkeypatch.setattr(telegram, "call", c.api)
    monkeypatch.setattr(title, "fetch", lambda url: {"title": "12K views | Tiên Nghịch Tập 1 #hh3d", "source_key": ""})
    return c


@pytest.fixture(scope="module", autouse=True)
def _drop():
    yield
    db().client.drop_database(settings.mongodb_db)


def movie(title_, eps=(), season=1):
    m = store.create_movie(title_)
    if eps:
        db().movies.update_one({"id": m["id"]}, {"$set": {"seasons": [
            {"number": season, "episodes": [{"number": e, "origin_url": f"https://fb/{e}"} for e in eps]}]}})
    return m["id"]


def test_new_movie(chat):
    chat.say(f"Xem nè {FB}")
    assert "12K views | Tiên Nghịch Tập 1 #hh3d" in chat.text()
    chat.press("Tạo phim mới")
    assert db().movies.count_documents({}) == 0  # chưa xác nhận thì chưa ghi gì
    chat.press("Đúng")
    m, j = db().movies.find_one(), db().jobs.find_one()
    assert m["title"] == "12K views | Tiên Nghịch Tập 1 #hh3d" and m["seasons"] == [] and m["id"] == 1
    assert (j["movie_id"], j["season"], j["episode"], j["status"], j["url"]) == (1, 1, 1, "queued", FB)


def test_edit_title(chat):
    chat.say(FB)
    chat.press("Tạo phim mới")
    chat.press("Sửa tên")
    chat.say("Tiên   Nghịch")
    assert "Tiên Nghịch" in chat.text()
    chat.press("Đúng")
    m = db().movies.find_one()
    assert (m["title"], m["slug"], m["search_text"]) == ("Tiên Nghịch", "tien-nghich", "tien nghich")
    assert db().jobs.find_one()["movie_title"] == "Tiên Nghịch"


def test_no_title_asks_for_name(chat, monkeypatch):
    monkeypatch.setattr(title, "fetch", lambda url: {"title": "", "source_key": ""})
    chat.say(FB)
    assert "Không đọc được tiêu đề" in chat.text()
    chat.press("Tạo phim mới")
    chat.say("Đấu Phá")
    chat.press("Đúng")
    assert db().movies.find_one()["slug"] == "dau-pha"


def test_old_movie_next_episode_counts_jobs(chat):
    mid = movie("Tiên Nghịch", eps=[1, 2, 5])
    for i in range(2):  # 2 link liên tiếp, crawler chưa chạy
        chat.say(f"https://www.facebook.com/reel/{i}")
        chat.press("Cập nhật phim cũ")
        chat.press("Tiên Nghịch (P1 tập 5)")
        assert db().jobs.count_documents({}) == i  # chưa xác nhận số tập thì chưa ghi gì
        chat.press("➕")
    db().jobs.update_one({"episode": 7}, {"$set": {"status": "failed"}})
    chat.say("https://www.facebook.com/reel/9")
    chat.press("Cập nhật phim cũ")
    chat.press("Tiên Nghịch")
    chat.press("Phần 1, tập 8")
    assert [j["episode"] for j in db().jobs.find({"movie_id": mid}).sort("_id")] == [6, 7, 8]


def test_latest_season(chat):
    mid = movie("A", eps=[1, 2], season=3)
    assert store.next_choices(store.get_movie(mid)) == [(3, 3), (4, 1)]


def test_next_season(chat):
    mid = movie("A", eps=[1, 2])

    def add(n, label):
        chat.say(f"https://www.facebook.com/reel/{n}")
        chat.press("Cập nhật phim cũ")
        chat.press("A (")
        chat.press(label)

    add(1, "Phần 2, tập 1")
    add(2, "Phần 2, tập 2")  # phần 2 mới chỉ là job đang chờ, link sau vẫn nối tiếp vào đó
    assert [(j["season"], j["episode"]) for j in db().jobs.find({"movie_id": mid}).sort("_id")] == [(2, 1), (2, 2)]
    chat.press("Huỷ")
    add(3, "Phần 2, tập 2")
    assert db().movies.find_one()["seasons"][-1]["number"] == 1


def test_episode_taken_by_other_link_asks_again(chat):
    movie("A", eps=[1])
    chat.say("https://fb.watch/1 https://fb.watch/2")
    first, second = chat.mid - 1, chat.mid
    for m in (first, second):
        chat.press("Cập nhật phim cũ", m)
        chat.press("A (", m)
    chat.press("➕", first)
    chat.press("➕", second)
    assert "chọn lại" in chat.text(second) and db().jobs.count_documents({}) == 1
    chat.press("➕", second)
    assert sorted(j["episode"] for j in db().jobs.find()) == [2, 3]


def test_two_open_links_do_not_mix(chat):
    movie("A", eps=[1])
    chat.say("https://fb.watch/1 https://fb.watch/2")
    first, second = chat.mid - 1, chat.mid
    chat.press("Tạo phim mới", first)
    chat.press("Sửa tên", first)
    chat.press("Cập nhật phim cũ", second)
    chat.press("A (", second)
    chat.press("➕", second)
    chat.say("Phim B")
    chat.press("Đúng")
    assert db().jobs.find_one({"url": "https://fb.watch/2"})["movie_title"] == "A"
    assert db().jobs.find_one({"url": "https://fb.watch/1"})["movie_title"] == "Phim B"


def test_paging_and_search(chat):
    for i in range(20):
        movie(f"Phim số {i}")
    movie("Đấu La Đại Lục")
    chat.say(FB)
    chat.press("Cập nhật phim cũ")
    seen = set(chat.buttons())
    chat.press("Sau")
    chat.press("Sau")
    assert "Sau ▶️" not in chat.buttons() and "Trang 3/3" in chat.text()
    assert any("Đấu La" in x for x in seen)
    chat.press("Tìm tên")
    chat.say("dau la")
    assert [x for x in chat.buttons() if "chưa có tập" in x] == ["Đấu La Đại Lục (chưa có tập)"]
    chat.press("Đấu La")
    assert "🆕 Phần mới: Phần 2, tập 1" not in chat.buttons()
    chat.press("Phần 1, tập 1")
    assert db().jobs.find_one()["movie_title"] == "Đấu La Đại Lục"


def test_repeated_update_and_double_press(chat):
    chat.say(FB)
    chat.press("Tạo phim mới")
    data = chat.press("Đúng")
    chat.press_data(data)
    assert (db().movies.count_documents({}), db().jobs.count_documents({})) == (1, 1)
    u = chat.say(FB)
    n = chat.mid
    handlers.handle_update(u)
    assert chat.mid == n


def test_undo_new_movie(chat):
    chat.say(FB)
    chat.press("Tạo phim mới")
    chat.press("Đúng")
    chat.press("Huỷ")
    assert db().movies.count_documents({}) == 0 and db().jobs.find_one()["status"] == "cancelled"


def test_undo_keeps_old_movie_and_running_job(chat):
    movie("A", eps=[1])
    chat.say(FB)
    chat.press("Cập nhật phim cũ")
    chat.press("A (")
    chat.press("➕")
    db().jobs.update_one({}, {"$set": {"status": "downloading"}})
    done = chat.mid
    chat.press("Huỷ")
    assert "Không huỷ được" in chat.text() and db().jobs.find_one()["status"] == "downloading"
    db().jobs.update_one({}, {"$set": {"status": "queued"}})
    chat.press("Huỷ", done)
    assert db().jobs.find_one()["status"] == "cancelled" and db().movies.count_documents({}) == 1


def test_warns_duplicates(chat):
    movie("A", eps=[1])
    chat.say("https://fb/1")
    assert "đã được thêm trước đó: A, phần 1 tập 1" in chat.text()
    movie("12K views Tiên Nghịch Tập 1 hh3d")
    chat.press("Tạo phim mới")
    assert "Đã có phim trùng tên" in chat.text()


def test_counter_behind(chat):
    movie("A")
    db().movies.update_one({}, {"$set": {"id": 2}})
    assert store.create_movie("B")["id"] == 3


def test_job_failure_does_not_duplicate_movie(chat, monkeypatch):
    chat.say(FB)
    chat.press("Tạo phim mới")
    mid, real = chat.mid, store.add_job
    monkeypatch.setattr(store, "add_job", lambda *a: 1 / 0)
    chat.press("Đúng", mid)
    assert "Có lỗi" in chat.text()
    monkeypatch.setattr(store, "add_job", real)
    chat.press("Đúng", mid)
    assert (db().movies.count_documents({}), db().jobs.count_documents({})) == (1, 1)


def test_strangers_ignored(chat, monkeypatch):
    chat.say(FB, user=8)
    chat.say(FB, chat_type="group")
    assert chat.calls == []
    monkeypatch.setattr(settings, "allowed_user_ids", "0")
    chat.say(FB, user=8)
    assert "8" in chat.text() and db().bot_sessions.count_documents({}) == 0


def test_webhook_needs_secret(chat):
    with TestClient(app) as c:
        assert c.get("/health").json()["mongodb"] is True
        u = chat.update(message={"text": FB})
        assert c.post(PATH, json=u).status_code == 403
        assert chat.mid == 0
        assert c.post(PATH, json=u, headers={"X-Telegram-Bot-Api-Secret-Token": settings.webhook_secret}).status_code == 200
        assert chat.mid == 1


@pytest.mark.parametrize("raw,want", [("Facebook", ""), ("Log into Facebook", ""), ("Facebook video #12", ""),
                                      ("  Tiên \n Nghịch ", "Tiên Nghịch"), ("Videos hay", "Videos hay"), ("Discover Popular Videos | Facebook", "")])
def test_clean_title(raw, want):
    assert title.clean(raw) == want
