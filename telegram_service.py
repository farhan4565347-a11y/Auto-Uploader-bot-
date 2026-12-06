"""Thin, error-safe wrappers around Telegram Bot API calls."""
import asyncio
import logging
from typing import Optional

from aiogram import Bot
from aiogram.enums import ParseMode
from aiogram.exceptions import (TelegramBadRequest, TelegramForbidden, TelegramNetworkError,
                                TelegramRetryAfter, TelegramServerError)

log = logging.getLogger(__name__)


class PublishError(Exception):
    """Human-readable publishing failure."""


def _clean(e: Exception) -> str:
    return str(e).replace("Telegram server says - ", "").strip()[:250]


async def check_permissions(bot: Bot, chat_id: int) -> tuple[bool, str, dict]:
    """Returns (can_post, human text, flags)."""
    try:
        me = await bot.me()
        m = await bot.get_chat_member(chat_id, me.id)
    except TelegramForbidden:
        return False, "Bot is not a member of this channel (or was removed).", {}
    except TelegramBadRequest as e:
        return False, f"Cannot read bot status: {_clean(e)}", {}
    except TelegramNetworkError:
        return False, "Network error while contacting Telegram. Try again.", {}
    if m.status == "creator":
        return True, "Bot is the channel owner.", {"post": True, "edit": True, "delete": True}
    if m.status != "administrator":
        return False, f"Bot is not an administrator (status: {m.status}).", {}
    flags = {
        "post": bool(getattr(m, "can_post_messages", False)),
        "edit": bool(getattr(m, "can_edit_messages", False)),
        "delete": bool(getattr(m, "can_delete_messages", False)),
    }
    if not flags["post"]:
        return False, "Bot is admin but lacks the 'Post Messages' permission.", flags
    return True, "Bot is administrator with 'Post Messages' permission.", flags


async def inspect_channel(bot: Bot, ref) -> tuple[bool, str, Optional[dict]]:
    """Verify a channel ref, bot admin status and posting permission."""
    try:
        chat = await bot.get_chat(ref)
    except TelegramForbidden:
        return False, "Bot cannot access this chat. Add the bot as admin first.", None
    except TelegramBadRequest:
        return False, "Channel not found. Check the ID/username and add the bot as admin first.", None
    except TelegramNetworkError:
        return False, "Network error while contacting Telegram. Try again.", None
    if chat.type != "channel":
        return False, f"This is a '{chat.type}', not a channel.", None
    ok, text, _ = await check_permissions(bot, chat.id)
    if not ok:
        return False, text, None
    return True, "", {"chat_id": chat.id, "title": chat.title or "Channel", "username": chat.username}


async def copy_video(bot: Bot, to_chat: int, video: dict, caption: Optional[str],
                     protect: bool = False, silent: bool = False, reply_markup=None) -> tuple[int, str]:
    """copyMessage (no forward attribution) with retries. Returns (message_id, method)."""
    last: Optional[Exception] = None
    for attempt in range(1, 4):
        try:
            res = await bot.copy_message(
                chat_id=to_chat, from_chat_id=video["src_chat_id"], message_id=video["src_message_id"],
                caption=caption, parse_mode=ParseMode.HTML, protect_content=protect,
                disable_notification=silent, reply_markup=reply_markup)
            if not res or not getattr(res, "message_id", None):
                raise PublishError("Telegram returned an empty result.")
            return res.message_id, "copyMessage"
        except TelegramRetryAfter as e:
            last = e
            await asyncio.sleep(e.retry_after + 1)
        except (TelegramNetworkError, TelegramServerError) as e:
            last = e
            await asyncio.sleep(2 * attempt)
        except TelegramBadRequest as e:
            msg = str(e).lower()
            if "message to copy not found" in msg or "can't be copied" in msg:
                return await _fallback_send(bot, to_chat, video, caption, protect, silent, reply_markup)
            raise PublishError(_clean(e))
        except TelegramForbidden as e:
            raise PublishError(f"No permission to post: {_clean(e)}")
    raise PublishError(f"Failed after 3 attempts: {_clean(last) if last else 'unknown error'}")


async def _fallback_send(bot, to_chat, video, caption, protect, silent, reply_markup) -> tuple[int, str]:
    """Used only if the source message was deleted: re-sends by file_id (no re-upload)."""
    try:
        send = bot.send_video if video["kind"] == "video" else bot.send_document
        res = await send(to_chat, video["file_id"], caption=caption, parse_mode=ParseMode.HTML,
                         protect_content=protect, disable_notification=silent, reply_markup=reply_markup)
        return res.message_id, "file_id fallback"
    except (TelegramBadRequest, TelegramForbidden, TelegramNetworkError) as e:
        raise PublishError(f"Source message missing and fallback failed: {_clean(e)}")


async def delete_channel_message(bot: Bot, chat_id: int, message_id: int) -> tuple[bool, str]:
    try:
        await bot.delete_message(chat_id, message_id)
        return True, ""
    except TelegramBadRequest as e:
        return False, _clean(e)
    except TelegramForbidden as e:
        return False, _clean(e)
    except TelegramNetworkError:
        return False, "Network error. Try again."
