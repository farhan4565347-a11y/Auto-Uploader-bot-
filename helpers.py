"""Formatting + UI helpers shared by handlers."""
import html
import re
from datetime import datetime, timezone
from typing import Optional
from zoneinfo import ZoneInfo

from aiogram.exceptions import TelegramBadRequest
from aiogram.types import CallbackQuery, Message


def esc(v) -> str:
    return html.escape("" if v is None else str(v), quote=False)


def fmt_size(n) -> str:
    if not n:
        return "Unknown"
    n = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{int(n)} B" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return "Unknown"


def fmt_duration(s) -> str:
    if not s:
        return "Unknown"
    h, r = divmod(int(s), 3600)
    m, sec = divmod(r, 60)
    return f"{h:02d}:{m:02d}:{sec:02d}" if h else f"{m:02d}:{sec:02d}"


def fmt_dt(ts: Optional[str], tz: str = "UTC") -> str:
    if not ts:
        return "—"
    try:
        dt = datetime.strptime(ts, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
        return dt.astimezone(ZoneInfo(tz)).strftime("%d %b %Y, %H:%M")
    except Exception:
        return str(ts)


def plain(text: Optional[str]) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", text or ""))


def episode_title(v: dict) -> str:
    lines = plain(v.get("caption")).strip().splitlines()
    if lines and lines[0].strip():
        t = lines[0].strip()
    elif v.get("file_name"):
        t = re.sub(r"\.[A-Za-z0-9]{2,4}$", "", v["file_name"])
    else:
        t = f"Video #{v['id']}"
    return t[:60]


def caption_display(v: dict) -> str:
    c = v.get("caption")
    if c is None:
        return "<i>No caption</i>"
    if c == "":
        return "<i>Caption removed (video will be published without caption)</i>"
    return c


def video_card(v: dict, title: str = "✅ <b>Video Received Successfully!</b>") -> str:
    kind = "🎞 Video" if v["kind"] == "video" else "📁 Document (video)"
    fid = v["file_id"]
    return (
        f"{title}\n\n"
        f"🆔 <b>ID:</b> #{v['id']}\n"
        f"📌 <b>Type:</b> {kind}\n"
        f"📄 <b>File:</b> {esc(v.get('file_name') or 'Unknown')}\n"
        f"📦 <b>Size:</b> {fmt_size(v.get('file_size'))}\n"
        f"⏱ <b>Duration:</b> {fmt_duration(v.get('duration'))}\n"
        f"🔑 <b>file_id:</b> <code>{esc(fid[:24])}…</code>\n\n"
        f"📝 <b>Caption:</b>\n{caption_display(v)}"
    )


def iarg(data: str, i: int) -> Optional[int]:
    try:
        return int(data.split(":")[i])
    except (IndexError, ValueError):
        return None


def sarg(data: str, i: int) -> Optional[str]:
    try:
        return data.split(":")[i]
    except IndexError:
        return None


async def show(event, text: str, markup=None) -> None:
    """Edit the menu message for callbacks, or send a new message."""
    if isinstance(event, CallbackQuery):
        if not isinstance(event.message, Message):
            await event.bot.send_message(event.from_user.id, text, reply_markup=markup)
            return
        try:
            await event.message.edit_text(text, reply_markup=markup)
        except TelegramBadRequest as e:
            if "not modified" in str(e).lower():
                return
            await event.message.answer(text, reply_markup=markup)
    else:
        await event.answer(text, reply_markup=markup)


_FORMAT_ENTITIES = {"bold", "italic", "underline", "strikethrough", "spoiler", "code", "pre",
                    "text_link", "blockquote", "expandable_blockquote", "custom_emoji"}


def input_html(message: Message) -> str:
    """Typed HTML tags are used as-is; Telegram toolbar formatting is converted to HTML."""
    if any(e.type in _FORMAT_ENTITIES for e in (message.entities or [])):
        return message.html_text
    return message.text or ""
