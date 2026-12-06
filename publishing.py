"""Channel selection, confirmation, publish now, schedule, cancel, retry."""
from datetime import datetime
from zoneinfo import ZoneInfo

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from database import Database
from keyboards.admin_keyboard import CANCEL, HOME, kb
from keyboards.video_keyboard import confirm_publish_kb, select_kb
from services.publishing_service import PublishingService
from utils.helpers import caption_display, episode_title, esc, fmt_dt, iarg, show
from utils.validators import parse_schedule

router = Router()


class Schedule(StatesGroup):
    when = State()


def _targets(video: dict) -> list[int]:
    return [int(x) for x in (video.get("targets") or "").split(",") if x.strip().isdigit()]


async def _valid_selected(db: Database, video: dict) -> list[dict]:
    """Selected channels that still exist (cleans stale IDs)."""
    chans = {c["id"]: c for c in await db.list_channels()}
    ids = [i for i in _targets(video) if i in chans]
    if ids != _targets(video):
        await db.set_targets(video["id"], ids)
    return [chans[i] for i in ids]


async def _load(cb: CallbackQuery, db: Database, vid):
    v = await db.get_video(vid) if vid else None
    if not v:
        await cb.answer("Video record not found.", show_alert=True)
    return v


async def _selection(event, db: Database, video: dict, force: int):
    chans = await db.list_channels()
    if not chans:
        await show(event, "📭 No channels registered. Add a channel first.",
                   kb([("➕ Add New Channel", "m:addch")], [HOME]))
        return
    sel = set(_targets(video))
    text = (f"📺 <b>SELECT TARGET CHANNEL</b>\n\n🎬 {esc(episode_title(video))}\n\n"
            f"Tap channels to toggle — select <b>one or many</b> (publish to multiple channels).\n"
            f"Selected: <b>{len(sel & {c['id'] for c in chans})}</b>"
            + ("\n\n🔁 <b>Republish mode:</b> duplicate protection is bypassed." if force else ""))
    await show(event, text, select_kb(video["id"], chans, sel, force))


async def _confirm(event, db: Database, video: dict, force: int):
    chans = await _valid_selected(db, video)
    if not chans:
        await _selection(event, db, video, force)
        return
    tz = await db.get_setting("timezone", "UTC")
    lines = []
    for c in chans:
        dup = "" if force or not await db.has_success(video["id"], c["id"]) else "  ⚠️ <i>already published — will be skipped</i>"
        uname = f" · @{esc(c['username'])}" if c["username"] else ""
        lines.append(f"• <b>{esc(c['name'])}</b> (<code>{c['chat_id']}</code>{uname}){dup}")
    scheds = await db.list_sched(video["id"])
    sched_txt = ""
    if scheds:
        sched_txt = "\n\n🕒 <b>Scheduled:</b>\n" + "\n".join(
            f"• {esc(s['channel_name'])} — {fmt_dt(s['run_at'], tz)}" for s in scheds)
    text = (f"✅ <b>CONFIRM PUBLICATION</b>\n\n🎬 {esc(episode_title(video))}\n\n"
            f"📺 <b>Target channel(s):</b>\n" + "\n".join(lines) +
            f"\n\n📝 <b>Final caption:</b>\n{caption_display(video)}{sched_txt}")
    await show(event, text, confirm_publish_kb(video["id"], force, scheds))


# ---------- entry points ----------
@router.callback_query(F.data.startswith("p:pub:"))
async def cb_publish(cb: CallbackQuery, db: Database):
    v = await _load(cb, db, iarg(cb.data, 2))
    if not v:
        return
    await cb.answer()
    if not await _valid_selected(db, v):
        default = await db.get_default_channel()
        if default:
            await db.set_targets(v["id"], [default["id"]])
            v["targets"] = str(default["id"])
    await _confirm(cb, db, v, 0)


@router.callback_query(F.data.startswith("p:sel:"))
async def cb_select(cb: CallbackQuery, db: Database):
    v = await _load(cb, db, iarg(cb.data, 2))
    if not v:
        return
    await cb.answer()
    await _selection(cb, db, v, 1 if iarg(cb.data, 3) == 1 else 0)


@router.callback_query(F.data.startswith("p:t:"))
async def cb_toggle(cb: CallbackQuery, db: Database):
    v = await _load(cb, db, iarg(cb.data, 2))
    cid = iarg(cb.data, 3)
    if not v:
        return
    if cid is None or not await db.get_channel(cid):
        await cb.answer("Channel not found.", show_alert=True)
        return
    await cb.answer()
    ids = _targets(v)
    ids = [i for i in ids if i != cid] if cid in ids else ids + [cid]
    await db.set_targets(v["id"], ids)
    v["targets"] = ",".join(map(str, ids))
    await _selection(cb, db, v, 1 if iarg(cb.data, 4) == 1 else 0)


@router.callback_query(F.data.startswith("p:all:") | F.data.startswith("p:clr:"))
async def cb_all_clear(cb: CallbackQuery, db: Database):
    v = await _load(cb, db, iarg(cb.data, 2))
    if not v:
        return
    await cb.answer()
    ids = [c["id"] for c in await db.list_channels()] if cb.data.startswith("p:all:") else []
    await db.set_targets(v["id"], ids)
    v["targets"] = ",".join(map(str, ids))
    await _selection(cb, db, v, 1 if iarg(cb.data, 3) == 1 else 0)


@router.callback_query(F.data.startswith("p:go:"))
async def cb_go(cb: CallbackQuery, db: Database):
    v = await _load(cb, db, iarg(cb.data, 2))
    if not v:
        return
    if not await _valid_selected(db, v):
        await cb.answer("Select at least one channel first.", show_alert=True)
        return
    await cb.answer()
    await _confirm(cb, db, v, 1 if iarg(cb.data, 3) == 1 else 0)


# ---------- publish now ----------
@router.callback_query(F.data.startswith("p:now:"))
async def cb_now(cb: CallbackQuery, db: Database, publisher: PublishingService):
    v = await _load(cb, db, iarg(cb.data, 2))
    if not v:
        return
    force = iarg(cb.data, 3) == 1
    chans = await _valid_selected(db, v)
    if not chans:
        await cb.answer("Select at least one channel first.", show_alert=True)
        return
    if publisher.is_busy(v["id"]):
        await cb.answer("A publication for this video is already running.", show_alert=True)
        return
    await cb.answer("Starting…")
    publisher.spawn(publisher.run_interactive(cb.message, v, chans, cb.from_user.id, force))


@router.callback_query(F.data.startswith("p:abort:"))
async def cb_abort(cb: CallbackQuery, publisher: PublishingService):
    ok = publisher.abort(cb.data.split(":")[2] if cb.data.count(":") >= 2 else None)
    await cb.answer("Cancelling…" if ok else "Nothing to cancel (already finished).", show_alert=not ok)


# ---------- retry failed ----------
@router.callback_query(F.data.startswith("p:retry:"))
async def cb_retry(cb: CallbackQuery, db: Database, publisher: PublishingService):
    pub = await db.get_pub(iarg(cb.data, 2) or 0)
    if not pub or pub["status"] != "failed":
        await cb.answer("This publication is not in a failed state.", show_alert=True)
        return
    await cb.answer("Retrying…")
    await show(cb, f"🔁 <b>Retrying…</b>\n{esc(pub['channel_name'])}", None)
    video, res = await publisher.retry_pub(pub, cb.from_user.id)
    text, markup = publisher.build_report(video, [res])
    await show(cb, text, markup)


# ---------- schedule ----------
@router.callback_query(F.data.startswith("p:sch:"))
async def cb_schedule(cb: CallbackQuery, db: Database, state: FSMContext):
    v = await _load(cb, db, iarg(cb.data, 2))
    if not v:
        return
    if not await _valid_selected(db, v):
        await cb.answer("Select at least one channel first.", show_alert=True)
        return
    await cb.answer()
    tz = await db.get_setting("timezone", "UTC")
    now = datetime.now(ZoneInfo(tz)).strftime("%Y-%m-%d %H:%M")
    await state.set_state(Schedule.when)
    await state.update_data(vid=v["id"], force=1 if iarg(cb.data, 3) == 1 else 0)
    await show(cb, f"🕒 <b>Schedule Publication</b>\n\nSend date & time as <code>YYYY-MM-DD HH:MM</code> (24-hour).\n"
                   f"Timezone: <b>{esc(tz)}</b>\nCurrent time: <code>{now}</code>\n\n"
                   f"Example: <code>{now}</code>", kb([CANCEL]))


@router.message(Schedule.when)
async def msg_schedule(message: Message, state: FSMContext, db: Database):
    tz = await db.get_setting("timezone", "UTC")
    run_at, err = parse_schedule(message.text or "", tz)
    if err:
        await message.answer(f"❌ {err}", reply_markup=kb([CANCEL]))
        return
    data = await state.get_data()
    v = await db.get_video(data.get("vid", 0))
    await state.clear()
    if not v:
        await message.answer("❌ Video record not found.", reply_markup=kb([HOME]))
        return
    chans = await _valid_selected(db, v)
    added, skipped = [], []
    for c in chans:
        if await db.has_pending_sched(v["id"], c["id"]):
            skipped.append(c["name"])
        else:
            await db.add_scheduled(v["id"], c["id"], run_at, message.from_user.id, bool(data.get("force")))
            added.append(c["name"])
    await db.log(message.from_user.id, "schedule", f"#{v['id']} at {run_at} UTC -> {', '.join(added)}")
    text = f"🕒 <b>Scheduled</b> for <b>{fmt_dt(run_at, tz)}</b> ({esc(tz)})\n\n"
    text += "\n".join(f"✅ {esc(n)}" for n in added) or "Nothing new was scheduled."
    if skipped:
        text += "\n\n⏭ Already scheduled: " + ", ".join(esc(n) for n in skipped)
    await message.answer(text, reply_markup=kb([("🗓 View Scheduled", "l:sched"), HOME]))


@router.callback_query(F.data.startswith("p:schc:"))
async def cb_sched_cancel(cb: CallbackQuery, db: Database):
    ok = await db.cancel_sched(iarg(cb.data, 2) or 0)
    if not ok:
        await cb.answer("This schedule is no longer pending.", show_alert=True)
        return
    await cb.answer("Schedule cancelled")
    await db.log(cb.from_user.id, "schedule_cancel", cb.data.split(":")[2])
    await show(cb, "🚫 Scheduled publication cancelled.", kb([("🗓 Scheduled", "l:sched"), HOME]))
