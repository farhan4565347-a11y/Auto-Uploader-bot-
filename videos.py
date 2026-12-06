"""Receiving videos and the Video Manager."""
import asyncio
import time

from aiogram import Bot, F, Router
from aiogram.types import CallbackQuery, Message

from database import Database
from handlers.batch import new_batch, render as render_batch
from keyboards.admin_keyboard import HOME, kb
from keyboards.video_keyboard import video_card_kb, video_list_kb
from services.telegram_service import PublishError, copy_video
from utils.helpers import esc, iarg, show, video_card
from utils.validators import apply_template, validate_caption

router = Router()

BATCH_WAIT = 2.0                       # seconds of silence after the last video = one batch
_buf: dict[int, list[int]] = {}        # user_id -> video ids received in the current burst
_last: dict[int, float] = {}
_waiting: set[int] = set()


async def _flush(message: Message, uid: int, db: Database) -> None:
    try:
        while time.monotonic() - _last[uid] < BATCH_WAIT:
            await asyncio.sleep(0.5)
        ids = _buf.pop(uid, [])
        _waiting.discard(uid)
        if not ids:
            return
        if len(ids) == 1:
            video = await db.get_video(ids[0])
            if video:
                await message.answer(video_card(video), reply_markup=video_card_kb(ids[0]))
            return
        default = await db.get_default_channel()
        bid = new_batch(ids, uid, default["id"] if default else None)
        out = await render_batch(db, bid)
        if out:
            await message.answer(out[0], reply_markup=out[1])
    except Exception:
        _waiting.discard(uid)
        raise


@router.message(F.chat.type == "private", F.video | (F.document & F.document.mime_type.startswith("video/")))
async def receive_video(message: Message, db: Database):
    if message.video:
        v, kind = message.video, "video"
        name = v.file_name or f"video_{v.file_unique_id}.mp4"
        duration = v.duration
    else:
        v, kind = message.document, "document"
        name = v.file_name or f"document_{v.file_unique_id}"
        duration = None
    caption = message.html_text if message.caption else None
    if await db.get_setting("auto_default_caption") == "1":
        tpl = await db.get_default_template()
        if tpl:
            new = apply_template(tpl["text"], caption, name)
            if validate_caption(new)[0]:
                caption = new
    vid = await db.add_video(
        uploader_id=message.from_user.id, src_chat_id=message.chat.id, src_message_id=message.message_id,
        kind=kind, file_id=v.file_id, file_unique_id=v.file_unique_id, file_name=name,
        file_size=v.file_size, duration=duration, caption=caption, original_caption=message.html_text if message.caption else None)
    await db.bump_received()
    await db.log(message.from_user.id, "video_received", f"#{vid} {name}")
    uid = message.from_user.id
    _buf.setdefault(uid, []).append(vid)
    _last[uid] = time.monotonic()
    if uid not in _waiting:
        _waiting.add(uid)
        asyncio.create_task(_flush(message, uid, db))


@router.callback_query(F.data.startswith("v:open:"))
async def cb_open(cb: CallbackQuery, db: Database):
    video = await db.get_video(iarg(cb.data, 2) or 0)
    if not video:
        await cb.answer("Video record not found.", show_alert=True)
        return
    await cb.answer()
    await show(cb, video_card(video, "🎬 <b>Video</b>"), video_card_kb(video["id"]))


@router.callback_query(F.data == "m:videos")
async def cb_manager(cb: CallbackQuery, db: Database):
    await cb.answer()
    pending = await db.list_pending(10)
    managed = await db.count_managed()
    text = (f"🎬 <b>Video Manager</b>\n\n⏳ Pending videos: <b>{len(pending)}</b>\n📂 Managed (published) videos: <b>{managed}</b>\n\n"
            + ("Tap a pending video to manage it:" if pending else "Send or forward a video to this chat to start."))
    await show(cb, text, video_list_kb(pending, "v:open", [[("📂 Managed Videos", "l:vids:0")]]))


@router.callback_query(F.data == "m:publish")
async def cb_publish_list(cb: CallbackQuery, db: Database):
    await cb.answer()
    pending = await db.list_pending(10)
    if not pending:
        await show(cb, "📭 No pending videos.\n\nSend or forward a video here first — or republish one from the Library.",
                   kb([("📂 Library", "m:library"), HOME]))
        return
    await show(cb, "📤 <b>Publish Video</b>\n\nSelect a video:", video_list_kb(pending, "p:pub"))


@router.callback_query(F.data.startswith("v:prev:"))
async def cb_preview(cb: CallbackQuery, db: Database, bot: Bot):
    video = await db.get_video(iarg(cb.data, 2) or 0)
    if not video:
        await cb.answer("Video record not found.", show_alert=True)
        return
    await cb.answer("Preparing preview…")
    try:
        await copy_video(bot, cb.from_user.id, video, video.get("caption"),
                         reply_markup=kb([("⬅️ Back to Video", f"v:open:{video['id']}")]))
    except PublishError as e:
        await bot.send_message(cb.from_user.id, f"❌ Preview failed: {esc(e)}")


@router.callback_query(F.data.startswith("v:cancel:"))
async def cb_cancel_video(cb: CallbackQuery, db: Database):
    video = await db.get_video(iarg(cb.data, 2) or 0)
    if not video or video["status"] != "pending":
        await cb.answer("Only pending videos can be cancelled.", show_alert=True)
        return
    await cb.answer("Cancelled")
    await db.delete_video(video["id"])
    await db.log(cb.from_user.id, "video_cancel", f"#{video['id']}")
    await show(cb, f"❌ Pending video #{video['id']} discarded.", kb([("🎬 Video Manager", "m:videos"), HOME]))
