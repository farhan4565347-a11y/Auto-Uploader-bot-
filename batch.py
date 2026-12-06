"""Batch publishing: several videos sent together -> one channel picker -> one-by-one upload."""
import secrets

from aiogram import F, Router
from aiogram.types import CallbackQuery

from database import Database
from keyboards.admin_keyboard import HOME, kb
from services.publishing_service import PublishingService
from utils.helpers import esc, fmt_size, show

router = Router()
BATCHES: dict[str, dict] = {}     # batch_id -> {"vids": [...], "sel": set(channel ids), "user": id}
MAX_KEEP = 50
SHOW_MAX = 15


def new_batch(vids: list[int], user_id: int, default_cid) -> str:
    if len(BATCHES) >= MAX_KEEP:
        BATCHES.pop(next(iter(BATCHES)))
    bid = secrets.token_hex(3)
    BATCHES[bid] = {"vids": list(vids), "sel": {default_cid} if default_cid else set(), "user": user_id}
    return bid


async def render(db: Database, bid: str):
    b = BATCHES.get(bid)
    if not b:
        return None
    videos = [v for v in [await db.get_video(i) for i in b["vids"]] if v]
    b["vids"] = [v["id"] for v in videos]
    chans = await db.list_channels()
    sel = b["sel"] & {c["id"] for c in chans}
    b["sel"] = sel
    lines = [f"{i}. {esc(PublishingService._display_name(v))} · {fmt_size(v.get('file_size'))}"
             for i, v in enumerate(videos[:SHOW_MAX], 1)]
    if len(videos) > SHOW_MAX:
        lines.append(f"… and {len(videos) - SHOW_MAX} more")
    text = (f"📦 <b>{len(videos)} VIDEOS RECEIVED</b>\n\n" + "\n".join(lines) +
            f"\n\n📺 Select target channel(s), then tap <b>Publish All</b>.\n"
            f"A live progress card runs in the channel and the files are uploaded "
            f"<b>one by one</b> (counter 0 / {len(videos)}).\nSelected: <b>{len(sel)}</b>")
    rows = [[(f"{'✅' if c['id'] in sel else '⬜'} {c['name']}{' ⭐' if c['is_default'] else ''}",
              f"b:t:{bid}:{c['id']}")] for c in chans]
    rows.append([("☑️ Select All", f"b:all:{bid}"), ("🧹 Clear", f"b:clr:{bid}")])
    rows.append([(f"🚀 Publish All ({len(videos)})", f"b:go:{bid}")])
    rows.append([("❌ Discard Batch", f"b:x:{bid}"), HOME])
    return text, kb(*rows)


async def _refresh(cb: CallbackQuery, db: Database, bid: str) -> None:
    out = await render(db, bid)
    if not out:
        await cb.answer("This batch expired. Please send the videos again.", show_alert=True)
        return
    await show(cb, *out)


@router.callback_query(F.data.startswith("b:t:"))
async def cb_toggle(cb: CallbackQuery, db: Database):
    _, _, bid, cid = cb.data.split(":")
    b = BATCHES.get(bid)
    if b and cid.isdigit():
        b["sel"] ^= {int(cid)}
    await cb.answer()
    await _refresh(cb, db, bid)


@router.callback_query(F.data.startswith("b:all:") | F.data.startswith("b:clr:"))
async def cb_all_clear(cb: CallbackQuery, db: Database):
    bid = cb.data.split(":")[2]
    b = BATCHES.get(bid)
    if b:
        b["sel"] = {c["id"] for c in await db.list_channels()} if cb.data.startswith("b:all:") else set()
    await cb.answer()
    await _refresh(cb, db, bid)


@router.callback_query(F.data.startswith("b:x:"))
async def cb_discard(cb: CallbackQuery):
    BATCHES.pop(cb.data.split(":")[2], None)
    await cb.answer("Batch discarded")
    await show(cb, "❌ Batch discarded.\nThe videos are still in your Video Manager (pending).",
               kb([("🎬 Video Manager", "m:videos"), HOME]))


@router.callback_query(F.data.startswith("b:go:"))
async def cb_go(cb: CallbackQuery, db: Database, publisher: PublishingService):
    bid = cb.data.split(":")[2]
    b = BATCHES.get(bid)
    if not b:
        await cb.answer("This batch expired. Please send the videos again.", show_alert=True)
        return
    chans = [c for c in await db.list_channels() if c["id"] in b["sel"]]
    if not chans:
        await cb.answer("Select at least one channel first.", show_alert=True)
        return
    videos = [v for v in [await db.get_video(i) for i in b["vids"]] if v]
    if not videos:
        await cb.answer("Videos no longer exist.", show_alert=True)
        return
    if any(publisher.is_busy(v["id"]) for v in videos):
        await cb.answer("A publication for these videos is already running.", show_alert=True)
        return
    BATCHES.pop(bid, None)
    await cb.answer("Starting…")
    publisher.spawn(publisher.run_batch(cb.message, videos, chans, cb.from_user.id))
