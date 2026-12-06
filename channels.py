"""Multi-channel management."""
from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from database import Database
from keyboards.admin_keyboard import CANCEL, HOME, confirm_kb, kb
from keyboards.channel_keyboard import channel_detail_kb, channel_pick_kb, channels_menu_kb
from services.telegram_service import check_permissions, inspect_channel
from utils.helpers import esc, fmt_dt, iarg, show
from utils.validators import parse_channel_ref

router = Router()


class AddChannel(StatesGroup):
    chat = State()
    name = State()


class RenameChannel(StatesGroup):
    name = State()


@router.callback_query(F.data == "m:channels")
async def cb_menu(cb: CallbackQuery, db: Database):
    await cb.answer()
    n = len(await db.list_channels())
    await show(cb, f"📺 <b>Manage Channels</b>\n\nRegistered channels: <b>{n}</b>", channels_menu_kb())


@router.callback_query(F.data == "c:list")
async def cb_list(cb: CallbackQuery, db: Database):
    await cb.answer()
    chans = await db.list_channels()
    if not chans:
        await show(cb, "📭 No channels registered yet.", kb([("➕ Add Channel", "c:add")], [("⬅️ Back", "m:channels"), HOME]))
        return
    lines = [f"{i}. {'⭐ ' if c['is_default'] else ''}<b>{esc(c['name'])}</b>\n    <code>{c['chat_id']}</code>"
             + (f" · @{esc(c['username'])}" if c["username"] else "") for i, c in enumerate(chans, 1)]
    await show(cb, "📺 <b>Registered Channels</b>\n\n" + "\n".join(lines), channel_pick_kb("det", chans))


# ---------- add ----------
@router.callback_query(F.data.in_({"m:addch", "c:add"}))
async def cb_add(cb: CallbackQuery, state: FSMContext):
    await cb.answer()
    await state.clear()
    await state.set_state(AddChannel.chat)
    await show(cb,
               "➕ <b>Add New Channel</b> — Step 1/2\n\n"
               "First add this bot to your channel as <b>Administrator</b> with <b>Post Messages</b> permission.\n\n"
               "Then send the <b>Channel ID</b> (e.g. <code>-1001234567890</code>) or the channel @username.",
               kb([CANCEL]))


@router.message(AddChannel.chat)
async def msg_chat(message: Message, state: FSMContext, bot: Bot, db: Database):
    ref = parse_channel_ref(message.text or "")
    if ref is None:
        await message.answer("❌ Invalid format. Send an ID like <code>-1001234567890</code> or @username.",
                             reply_markup=kb([CANCEL]))
        return
    ok, err, info = await inspect_channel(bot, ref)
    if not ok:
        await message.answer(f"❌ {esc(err)}\n\nFix the problem and send the ID again.", reply_markup=kb([CANCEL]))
        return
    existing = await db.get_channel_by_chat(info["chat_id"])
    if existing:
        await state.clear()
        await message.answer(f"⚠️ This channel is already registered as <b>{esc(existing['name'])}</b>.",
                             reply_markup=kb([("⬅️ Channels", "m:channels"), HOME]))
        return
    await state.update_data(**info)
    await state.set_state(AddChannel.name)
    await message.answer(
        f"✅ Channel verified: <b>{esc(info['title'])}</b>\nBot is admin and can post.\n\n"
        f"Step 2/2 — Send a <b>display name</b> for this channel (or send <code>-</code> to use the channel title).",
        reply_markup=kb([CANCEL]))


@router.message(AddChannel.name)
async def msg_name(message: Message, state: FSMContext, db: Database):
    data = await state.get_data()
    name = (message.text or "").strip()
    if name == "-":
        name = data["title"]
    if not 1 <= len(name) <= 64:
        await message.answer("❌ Name must be 1–64 characters. Try again.", reply_markup=kb([CANCEL]))
        return
    if await db.get_channel_by_chat(data["chat_id"]):
        await state.clear()
        await message.answer("⚠️ Channel already registered.", reply_markup=kb([HOME]))
        return
    first = not await db.list_channels()
    cid = await db.add_channel(data["chat_id"], name, data.get("username"), message.from_user.id)
    if first:
        await db.set_default_channel(cid)
    await db.log(message.from_user.id, "channel_add", f"{name} ({data['chat_id']})")
    await state.clear()
    await message.answer(
        f"🎉 <b>Channel registered successfully!</b>\n\n📺 {esc(name)}\n🆔 <code>{data['chat_id']}</code>"
        + ("\n⭐ Set as default channel (first channel)." if first else ""),
        reply_markup=kb([("📺 Manage Channels", "m:channels"), HOME]))


# ---------- pick lists ----------
_PICK_TITLES = {"rm": "🗑 <b>Select a channel to remove</b>", "ren": "✏️ <b>Select a channel to rename</b>",
                "chk": "🔐 <b>Select a channel to check</b>", "det": "ℹ️ <b>Select a channel</b>",
                "def": "⭐ <b>Select the default channel</b>"}


@router.callback_query(F.data.startswith("c:pick:"))
async def cb_pick(cb: CallbackQuery, db: Database):
    action = cb.data.split(":")[2]
    if action not in _PICK_TITLES:
        await cb.answer("Invalid request", show_alert=True)
        return
    chans = await db.list_channels()
    if not chans:
        await cb.answer("No channels registered yet.", show_alert=True)
        return
    await cb.answer()
    await show(cb, _PICK_TITLES[action], channel_pick_kb(action, chans))


async def _get(cb, db, cid):
    ch = await db.get_channel(cid) if cid is not None else None
    if not ch:
        await cb.answer("Channel not found.", show_alert=True)
    return ch


# ---------- details ----------
@router.callback_query(F.data.startswith("c:det:"))
async def cb_detail(cb: CallbackQuery, db: Database):
    ch = await _get(cb, db, iarg(cb.data, 2))
    if not ch:
        return
    await cb.answer()
    tz = await db.get_setting("timezone", "UTC")
    pubs = await db.channel_pub_count(ch["id"])
    text = (f"ℹ️ <b>Channel Details</b>\n\n📺 <b>Name:</b> {esc(ch['name'])}\n🆔 <b>ID:</b> <code>{ch['chat_id']}</code>\n"
            f"🔗 <b>Username:</b> {('@' + esc(ch['username'])) if ch['username'] else '—'}\n"
            f"⭐ <b>Default:</b> {'Yes' if ch['is_default'] else 'No'}\n"
            f"📤 <b>Publications:</b> {pubs}\n📅 <b>Added:</b> {fmt_dt(ch['added_at'], tz)}")
    await show(cb, text, channel_detail_kb(ch["id"]))


# ---------- check permissions ----------
@router.callback_query(F.data.startswith("c:chk:"))
async def cb_check(cb: CallbackQuery, db: Database, bot: Bot):
    ch = await _get(cb, db, iarg(cb.data, 2))
    if not ch:
        return
    await cb.answer("Checking…")
    ok, text, flags = await check_permissions(bot, ch["chat_id"])
    yn = lambda k: "✅" if flags.get(k) else "❌"
    detail = f"\n\n{yn('post')} Post messages\n{yn('edit')} Edit messages\n{yn('delete')} Delete messages" if flags else ""
    await show(cb, f"🔐 <b>Permission check — {esc(ch['name'])}</b>\n\n{'✅' if ok else '❌'} {esc(text)}{detail}",
               kb([("🔄 Re-check", f"c:chk:{ch['id']}")], [("ℹ️ Details", f"c:det:{ch['id']}"), HOME]))


# ---------- default ----------
@router.callback_query(F.data.startswith("c:def:"))
async def cb_default(cb: CallbackQuery, db: Database):
    ch = await _get(cb, db, iarg(cb.data, 2))
    if not ch:
        return
    await cb.answer("Default set ⭐")
    await db.set_default_channel(ch["id"])
    await db.log(cb.from_user.id, "channel_default", ch["name"])
    await show(cb, f"⭐ <b>{esc(ch['name'])}</b> is now the default channel.",
               kb([("📋 Channels", "c:list"), HOME]))


# ---------- rename ----------
@router.callback_query(F.data.startswith("c:ren:"))
async def cb_rename(cb: CallbackQuery, db: Database, state: FSMContext):
    ch = await _get(cb, db, iarg(cb.data, 2))
    if not ch:
        return
    await cb.answer()
    await state.clear()
    await state.set_state(RenameChannel.name)
    await state.update_data(cid=ch["id"])
    await show(cb, f"✏️ Current name: <b>{esc(ch['name'])}</b>\n\nSend the new display name:", kb([CANCEL]))


@router.message(RenameChannel.name)
async def msg_rename(message: Message, state: FSMContext, db: Database):
    name = (message.text or "").strip()
    if not 1 <= len(name) <= 64:
        await message.answer("❌ Name must be 1–64 characters.", reply_markup=kb([CANCEL]))
        return
    cid = (await state.get_data()).get("cid")
    ch = await db.get_channel(cid)
    await state.clear()
    if not ch:
        await message.answer("❌ Channel no longer exists.", reply_markup=kb([HOME]))
        return
    await db.rename_channel(cid, name)
    await db.log(message.from_user.id, "channel_rename", f"{ch['name']} -> {name}")
    await message.answer(f"✅ Renamed to <b>{esc(name)}</b>.", reply_markup=kb([("📋 Channels", "c:list"), HOME]))


# ---------- remove ----------
@router.callback_query(F.data.startswith("c:rm:"))
async def cb_remove(cb: CallbackQuery, db: Database):
    ch = await _get(cb, db, iarg(cb.data, 2))
    if not ch:
        return
    await cb.answer()
    n = await db.channel_pub_count(ch["id"])
    await show(cb, f"🗑 Remove <b>{esc(ch['name'])}</b>?\n\n⚠️ Its {n} publication record(s) and scheduled posts "
                   f"will be deleted from the bot database. Messages already in the channel stay untouched.",
               confirm_kb(f"c:rmy:{ch['id']}", f"c:det:{ch['id']}"))


@router.callback_query(F.data.startswith("c:rmy:"))
async def cb_remove_yes(cb: CallbackQuery, db: Database):
    ch = await _get(cb, db, iarg(cb.data, 2))
    if not ch:
        return
    await cb.answer("Removed")
    await db.delete_channel(ch["id"])
    await db.log(cb.from_user.id, "channel_remove", f"{ch['name']} ({ch['chat_id']})")
    await show(cb, f"✅ <b>{esc(ch['name'])}</b> removed.", kb([("📺 Manage Channels", "m:channels"), HOME]))
