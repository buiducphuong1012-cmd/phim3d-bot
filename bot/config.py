"""Cấu hình bot. Đọc file .env ở thư mục gốc (biến môi trường của hệ thống, ví dụ trên Render, được ưu tiên hơn)."""
import hashlib
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", env_file_encoding="utf-8", extra="ignore")

    telegram_bot_token: str
    # ID Telegram được dùng bot, cách nhau bằng dấu phẩy. Để trống hoặc 0: bot chỉ trả lời ID của người nhắn, không làm gì khác.
    allowed_user_ids: str = ""

    mongodb_uri: str
    mongodb_db: str = "film3d"

    # Giá trị mặc định của phim mới và job mới (giống mặc định của trang crawler)
    default_movie_type: Literal["bo", "le", "3d", "hh"] = "bo"
    default_sub: Literal["vietsub", "thuyetminh"] = "vietsub"

    # Địa chỉ công khai của bot. Trên Render để trống: Render tự đặt RENDER_EXTERNAL_URL.
    webhook_base_url: str = ""
    render_external_url: str = ""

    title_timeout: int = 30  # đọc tiêu đề quá số giây này thì hỏi người dùng gõ tên

    @property
    def allowed_ids(self) -> set[int]:
        return {int(x) for x in self.allowed_user_ids.replace(";", ",").split(",") if x.strip()} - {0}

    @property
    def base_url(self) -> str:
        return (self.webhook_base_url or self.render_external_url).rstrip("/")

    @property
    def webhook_secret(self) -> str:
        """Mã Telegram gửi kèm mỗi request để bot biết request đúng là của Telegram. Suy ra từ token nên không cần thêm biến."""
        return hashlib.sha256(f"phim3d-bot:{self.telegram_bot_token}".encode()).hexdigest()


settings = Settings()
