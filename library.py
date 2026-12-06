"""Channel Library: bot-managed video records (not Telegram's channel history)."""
from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from database import Database
from keyboards.admin_keyboard import CANCEL, HOME, confirm_kb, kb
from keyboards.video_keyboard import video_list_kb
from services.telegram_service import delete_channel_message
from utils.helpers import caption_display, esc, episode_title, fmt_dt, fmt_duration, fmt_size, iarg, show

router = Router()
PAGE = 8


class Search(StatesGroup):
    query = State()


@router.callback_query(F.data == "m:library")
async def cb_menu(cb: CallbackQuery, db: Database):
    await cb.answer()
    n = await db.count_managed()
    await show(cb, "📂 <b>Channel Library</b>\n\n"
                   f"Managed videos: <b>{n}</b>\n\n"
                   "ℹ️ <i>Telegram's Bot API cannot list a channel's old messages, so this library shows only "
                   "videos received and published by this bot.</i>",
               kb([("📺 Registered Channels", "c:list"), ("🎬 Published Videos", "l:vids:0")],
                  [("🔎 Search Videos", "l:search"), ("🗓 Scheduled Posts", "l:sched")], [HOME]))


@router.callback_query(F.data.startswith("l:vids:"))
async def cb_list(cb: CallbackQuery, db: Database):
    page = max(iarg(cb.data, 2) or 0, 0)
    total = await db.count_managed()
    if total == 0:
        await cb.answer()
        await show(cb, "📭 No managed videos yet. Publish a video first.", kb([("⬅️ Back", "m:library"), HOME]))
        return
    last = (total - 1) // PAGE
    page = min(page, last)
    await cb.answer()
    videos = await db.list_managed(page * PAGE, PAGE)
    nav = []
    if page > 0:
        nav.append(("◀️ Prev", f"l:vids:{page - 1}"))
    if page < last:
        nav.append(("Next ▶️", f"l:vids:{page + 1}"))
    await show(cb, f"🎬 <b>Published Videos</b> — page {page + 1}/{last + 1}",
               video_list_kb(videos, "l:v", [nav, [("⬅️ Back", "m:library")]]))


@router.callback_query(F.data.startswith("l:v:"))
async def cb_detail(cb: CallbackQuery, db: Database):
    v = await db.get_video(iarg(cb.data, 2) or 0)
    if not v:
        await cb.answer("Video record not found.", show_alert=True)
        return
    await cb.answer()
    tz = await db.get_setting("timezone", "UTC")
    pubs = await db.list_pubs(v["id"])
    icon = {"success": "✅", "failed": "❌", "deleted": "🗑"}
    lines = [f"{icon[p['status']]} <b>{esc(p['channel_name'])}</b> — {fmt_dt(p['created_at'], tz)}"
             + (f" · msg #{p['dest_message_id']}" if p["dest_message_id"] else "")
             + (f"\n    <i>{esc(p['error'])}</i>" if p["status"] == "failed" and p["error"] else "")
             for p in pubs]
    text = (f"🎬 <b>Video #{v['id']}</b>\n\n📄 {esc(v['file_name'])}\n📦 {fmt_size(v['file_size'])} · ⏱ {fmt_duration(v['duration'])}\n"
            f"📅 Received: {fmt_dt(v['created_at'], tz)}\n\n📝 <b>Caption:</b>\n{caption_display(v)}\n\n"
            f"📺 <b>Publications:</b>\n" + ("\n".join(lines) if lines else "None"))
    rows = [[("🔁 Republish", f"l:rep:{v['id']}"), ("🗑 Remove Channel Post", f"l:rmp:{v['id']}")]]
    for p in pubs:
        if p["status"] == "failed":
            rows.append([(f"🔁 Retry · {p['channel_name'][:22]}", f"p:retry:{p['id']}")])
    rows.append([("❌ Delete Record", f"l:del:{v['id']}")])
    rows.append([("⬅️ Back", "l:vids:0"), HOME])
    await show(cb, text, kb(*rows))


@router.callback_query(F.data.startswith("l:rep:"))
async def cb_republish(cb: CallbackQuery, db: Database):
    v = await db.get_video(iarg(cb.data, 2) or 0)
    if not v:
        await cb.answer("Video record not found.", show_alert=True)
        return
    await cb.answer()
    await db.set_targets(v["id"], [])
    v["targets"] = ""
    from handlers.publishing import _selection  # local import avoids circular dependency
    await _selection(cb, db, v, 1)


# ---------- remove published message ----------
@router.callback_query(F.data.startswith("l:rmp:"))
async def cb_rmp(cb: CallbackQuery, db: Database):
    vid = iarg(cb.data, 2)
    pubs = [p for p in await db.list_pubs(vid or 0) if p["status"] == "success" and p["dest_message_id"]]
    if not pubs:
        await cb.answer("No live published messages for this video.", show_alert=True)
        return
    await cb.answer()
    rows = [[(f"🗑 {p['channel_name'][:24]} · #{p['dest_message_id']}", f"l:rmpd:{p['id']}")] for p in pubs]
    rows.append([("⬅️ Back", f"l:v:{vid}")])
    await show(cb, "🗑 <b>Remove a published message</b>\n\nChoose which channel post to delete:", kb(*rows))


@router.callback_query(F.data.startswith("l:rmpd:"))
async def cb_rmpd(cb: CallbackQuery, db: Database):
    p = await db.get_pub(iarg(cb.data, 2) or 0)
    if not p or p["status"] != "success":
        await cb.answer("Publication not found.", show_alert=True)
        return
    await cb.answer()
    await show(cb, f"Delete message #{p['dest_message_id']} from <b>{esc(p['channel_name'])}</b>?\n\n"
                   f"This removes the post from the channel.", confirm_kb(f"l:rmpy:{p['id']}", f"l:v:{p['video_id']}"))


@router.callback_query(F.data.startswith("l:rmpy:"))
async def cb_rmpy(cb: CallbackQuery, db: Database, bot: Bot):
    p = await db.get_pub(iarg(cb.data, 2) or 0)
    if not p or p["status"] != "success":
        await cb.answer("Publication not found.", show_alert=True)
        return
    await cb.answer("Deleting…")
    ok, err = await delete_channel_message(bot, p["channel_chat_id"], p["dest_message_id"])
    if ok:
        await db.mark_pub_deleted(p["id"])
        await db.log(cb.from_user.id, "post_delete", f"video #{p['video_id']} from {p['channel_name']}")
        text = f"✅ Post removed from <b>{esc(p['channel_name'])}</b>."
    else:
        text = f"❌ Could not delete the post: {esc(err)}\n\nThe bot needs the 'Delete messages' admin right."
    await show(cb, text, kb([("⬅️ Back to video", f"l:v:{p['video_id']}"), HOME]))


# ---------- delete record ----------
@router.callback_query(F.data.startswith("l:del:"))
async def cb_del(cb: CallbackQuery, db: Database):
    v = await db.get_video(iarg(cb.data, 2) or 0)
    if not v:
        await cb.answer("Video record not found.", show_alert=True)
        return
    await cb.answer()
    await show(cb, f"❌ Delete record of <b>{esc(episode_title(v))}</b>?\n\nOnly the bot's database record, its publication "
                   f"history and scheduled posts are deleted. Posts already in channels stay.",
               confirm_kb(f"l:dely:{v['id']}", f"l:v:{v['id']}"))


@router.callback_query(F.data.startswith("l:dely:"))
async def cb_dely(cb: CallbackQuery, db: Database):
    v = await db.get_video(iarg(cb.data, 2) or 0)
    if not v:
        await cb.answer("Video record not found.", show_alert=True)
        return
    await cb.answer("Deleted")
    await db.delete_video(v["id"])
    await db.log(cb.from_user.id, "video_record_delete", f"#{v['id']}")
    await show(cb, "✅ Record deleted.", kb([("🎬 Published Videos", "l:vids:0"), HOME]))


# ---------- search ----------
@router.callback_query(F.data == "l:search")
async def cb_search(cb: CallbackQuery, state: FSMContext):
    await cb.answer()
    await state.set_state(Search.query)
    await show(cb, "🔎 Send a word from the file name or caption:", kb([CANCEL]))


@router.message(Search.query)
async def msg_search(message: Message, state: FSMContext, db: Database):
    q = (message.text or "").strip()
    if not 1 <= len(q) <= 60:
        await message.answer("❌ Send 1–60 characters.", reply_markup=kb([CANCEL]))
        return
    await state.clear()
    res = await db.search_managed(q)
    if not res:
        await message.answer(f"📭 No managed videos match “{esc(q)}”.", reply_markup=kb([("🔎 Search again", "l:search"), HOME]))
        return
    await message.answer(f"🔎 <b>{len(res)}</b> result(s) for “{esc(q)}”:", reply_markup=video_list_kb(res, "l:v"))


# ---------- scheduled list ----------
@router.callback_query(F.data == "l:sched")
async def cb_sched(cb: CallbackQuery, db: Database):
    await cb.answer()
    tz = await db.get_setting("timezone", "UTC")
    items = await db.list_sched()
    if not items:
        await show(cb, "🗓 No scheduled posts.", kb([("⬅️ Back", "m:library"), HOME]))
        return
    rows = [[(f"🚫 #{s['video_id']} → {s['channel_name'][:16]} · {fmt_dt(s['run_at'], tz)}", f"p:schc:{s['id']}")] for s in items]
    rows.append([("⬅️ Back", "m:library"), HOME])
    await show(cb, f"🗓 <b>Scheduled Posts</b> ({esc(tz)})\n\nTap one to cancel it:", kb(*rows))
