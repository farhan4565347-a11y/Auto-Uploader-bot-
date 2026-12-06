"""Configuration loaded from environment variables (never hardcode secrets)."""
import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class Config:
    bot_token: str
    owner_id: int
    db_path: str
    port: int
    log_level: str
    default_tz: str
    backup_hours: int
    keepalive_url: str


def _int(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    return int(raw) if raw.lstrip("-").isdigit() else default


def load_config() -> Config:
    token = os.getenv("BOT_TOKEN", "").strip()
    if not token or ":" not in token:
        raise RuntimeError("BOT_TOKEN is missing or invalid. Set it in environment variables.")
    owner = os.getenv("OWNER_ID", "").strip()
    if not owner.isdigit():
        raise RuntimeError("OWNER_ID is missing or invalid. It must be your numeric Telegram user ID.")
    db_path = os.getenv("DB_PATH", "data/bot.db").strip() or "data/bot.db"
    folder = os.path.dirname(db_path)
    if folder:
        os.makedirs(folder, exist_ok=True)
    return Config(
        bot_token=token,
        owner_id=int(owner),
        db_path=db_path,
        port=_int("PORT", 10000),
        log_level=os.getenv("LOG_LEVEL", "INFO").upper(),
        default_tz=os.getenv("TIMEZONE", "Asia/Kolkata").strip() or "Asia/Kolkata",
        backup_hours=_int("BACKUP_HOURS", 6),
        keepalive_url=os.getenv("RENDER_EXTERNAL_URL", "").strip().rstrip("/"),
    )
