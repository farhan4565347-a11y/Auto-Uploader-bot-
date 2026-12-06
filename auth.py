"""Role-based access control (secure callback validation)."""
import logging
from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message, TelegramObject

log = logging.getLogger(__name__)

LEVEL = {"editor": 1, "admin": 2, "owner": 3}

# callback prefix -> minimum role level (default 1 = editor). Longest prefix wins.
RULES = {
    "m:addch": 2, "c:add": 2, "c:pick:rm": 2, "c:pick:ren": 2, "c:pick:def": 2,
    "c:rm": 2, "c:ren": 2, "c:def": 2,
    "t:new": 2, "t:pick": 2, "t:del": 2, "t:def": 2,
    "l:del": 2, "l:rmp": 2,
    "m:logs": 2,
    "m:settings": 3, "s:": 3, "m:admins": 3, "a:": 3,
}


def required_level(data: str) -> int:
    best_len, level = 0, 1
    for prefix, lvl in RULES.items():
        if data.startswith(prefix) and len(prefix) > best_len:
            best_len, level = len(prefix), lvl
    return level


class AuthMiddleware(BaseMiddleware):
    async def __call__(self, handler: Callable[[TelegramObject, dict], Awaitable[Any]],
                       event: TelegramObject, data: dict) -> Any:
        user = data.get("event_from_user")
        db = data["db"]
        if user is None:
            return None
        role = await db.get_role(user.id)
        if role is None:
            log.warning("Unauthorized access attempt by user %s", user.id)
            if isinstance(event, CallbackQuery):
                await event.answer("⛔ You are not authorized.", show_alert=True)
            elif isinstance(event, Message) and event.chat.type == "private":
                await event.answer("⛔ You are not authorized to use this bot.")
            return None
        if isinstance(event, CallbackQuery):
            if LEVEL[role] < required_level(event.data or ""):
                await event.answer("⛔ Your role does not allow this action.", show_alert=True)
                return None
        data["role"] = role
        return await handler(event, data)
