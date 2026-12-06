"""Input validation helpers."""
import re
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from typing import Optional, Union
from zoneinfo import ZoneInfo

CAPTION_LIMIT = 1024
_ALLOWED_TAGS = {"b", "strong", "i", "em", "u", "ins", "s", "strike", "del", "a", "code", "pre",
                 "tg-spoiler", "span", "blockquote", "tg-emoji"}


def parse_channel_ref(text: str) -> Optional[Union[int, str]]:
    """Accepts -100123..., 123... (auto-prefixed with -100), @username or t.me/username."""
    t = (text or "").strip()
    if re.fullmatch(r"-\d{5,}", t):
        return int(t)
    if re.fullmatch(r"\d{8,}", t):
        return int("-100" + t)
    m = re.fullmatch(r"(?:https?://)?t\.me/([A-Za-z][A-Za-z0-9_]{3,})", t)
    if m:
        return "@" + m.group(1)
    if re.fullmatch(r"@[A-Za-z][A-Za-z0-9_]{3,}", t):
        return t
    return None


class _Checker(HTMLParser):
    def __init__(self):
        super().__init__()
        self.stack: list[str] = []
        self.error: Optional[str] = None
        self.length = 0

    def handle_starttag(self, tag, attrs):
        if tag not in _ALLOWED_TAGS:
            self.error = self.error or f"Unsupported HTML tag <{tag}>"
        self.stack.append(tag)

    def handle_endtag(self, tag):
        if not self.stack or self.stack[-1] != tag:
            self.error = self.error or f"Unbalanced closing tag </{tag}>"
        else:
            self.stack.pop()

    def handle_data(self, data):
        self.length += len(data)


def validate_caption(text: str) -> tuple[bool, str]:
    """Checks Telegram-HTML validity and the 1024 visible-character limit."""
    p = _Checker()
    try:
        p.feed(text)
        p.close()
    except Exception:
        return False, "Invalid HTML formatting."
    if p.error:
        return False, p.error
    if p.stack:
        return False, f"Tag <{p.stack[-1]}> is not closed."
    if p.length > CAPTION_LIMIT:
        return False, f"Caption is too long ({p.length}/{CAPTION_LIMIT} characters)."
    return True, ""


def apply_template(tpl: str, caption: Optional[str], file_name: Optional[str]) -> str:
    """{caption} and {filename} placeholders; without {caption} the template replaces the caption."""
    return tpl.replace("{caption}", caption or "").replace("{filename}", file_name or "").strip()


def valid_timezone(name: str) -> bool:
    try:
        ZoneInfo(name)
        return True
    except Exception:
        return False


def parse_schedule(text: str, tz_name: str) -> tuple[Optional[str], str]:
    """Returns (utc 'YYYY-MM-DD HH:MM:SS', error)."""
    raw = (text or "").strip()
    dt = None
    for fmt in ("%Y-%m-%d %H:%M", "%d-%m-%Y %H:%M"):
        try:
            dt = datetime.strptime(raw, fmt)
            break
        except ValueError:
            continue
    if dt is None:
        return None, "Invalid format. Use <code>YYYY-MM-DD HH:MM</code> (24-hour)."
    utc = dt.replace(tzinfo=ZoneInfo(tz_name)).astimezone(timezone.utc)
    if utc <= datetime.now(timezone.utc) + timedelta(seconds=30):
        return None, "That time is in the past. Choose a future time."
    return utc.strftime("%Y-%m-%d %H:%M:%S"), ""
