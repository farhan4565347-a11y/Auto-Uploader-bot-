"""Bot settings, manual backup and database restore (owner only)."""
import logging
import os
import sqlite3
import tempfile
from datetime import datetime, timezone

from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, FSInputFile, Message

from config import Config
from database import Database
from keyboards.admin_keyboard import CANCEL, HOME, kb
from utils.helpers import esc, show
from utils.validators import valid_timezone

log = logging.getLogger(__name__)
router = Router()
TOGGLES = {
    "auto_default_caption": "📝 Auto-apply default caption",
    "protect_content": "🔒 Protect content (no forwarding/saving)",
    "disable_notification": "🔕 Silent publish (no notification)",
}
SPEED_ORDER = ["fast", "normal", "slow"]


class SetTimezone(StatesGroup):
    name = State()


async def _render(db: Database, cfg: Config):
    tz = await db.get_setting("timezone", cfg.default_tz)
    speed = await db.get_setting("progress_speed", "normal")
    rows = [[(f"🌍 Timezone: {tz}", "s:tz")], [(f"⚡ Progress speed: {speed}", "s:speed")]]
    lines = [f"🌍 Timezone: <b>{esc(tz)}</b>", f"⚡ Progress speed: <b>{speed}</b>"]
    for key, label in TOGGLES.items():
        on = await db.get_setting(key) == "1"
        rows.append([(f"{'✅' if on else '⬜'} {label}", f"s:tog:{key}")])
        lines.append(f"{label}: <b>{'ON' if on else 'OFF'}</b>")
    rows.append([("💾 Backup Database Now", "s:backup")])
    rows.append([HOME])
    lines.append(f"💾 Auto backup: <b>{'every ' + str(cfg.backup_hours) + 'h' if cfg.backup_hours else 'OFF'}</b>")
    return "⚙️ <b>Bot Settings</b>\n\n" + "\n".join(lines), kb(*rows)


@router.callback_query(F.data == "m:settings")
async def cb_settings(cb: CallbackQuery, db: Database, cfg: Config):
    await cb.answer()
    text, markup = await _render(db, cfg)
    await show(cb, text, markup)


@router.callback_query(F.data.startswith("s:tog:"))
async def cb_toggle(cb: CallbackQuery, db: Database, cfg: Config):
    key = cb.data.split(":")[2]
    if key not in TOGGLES:
        await cb.answer("Invalid setting", show_alert=True)
        return
    await cb.answer()
    await db.set_setting(key, "0" if await db.get_setting(key) == "1" else "1")
    await db.log(cb.from_user.id, "setting_toggle", key)
    text, markup = await _render(db, cfg)
    await show(cb, text, markup)


@router.callback_query(F.data == "s:speed")
async def cb_speed(cb: CallbackQuery, db: Database, cfg: Config):
    await cb.answer()
    cur = await db.get_setting("progress_speed", "normal")
    nxt = SPEED_ORDER[(SPEED_ORDER.index(cur) + 1) % 3] if cur in SPEED_ORDER else "normal"
    await db.set_setting("progress_speed", nxt)
    text, markup = await _render(db, cfg)
    await show(cb, text, markup)


@router.callback_query(F.data == "s:tz")
async def cb_tz(cb: CallbackQuery, state: FSMContext):
    await cb.answer()
    await state.set_state(SetTimezone.name)
    await show(cb, "🌍 Send an IANA timezone name, e.g. <code>Asia/Kolkata</code>, <code>UTC</code>, "
                   "<code>America/New_York</code>:", kb([CANCEL]))


@router.message(SetTimezone.name)
async def msg_tz(message: Message, state: FSMContext, db: Database, cfg: Config):
    name = (message.text or "").strip()
    if not valid_timezone(name):
        await message.answer("❌ Unknown timezone. Example: <code>Asia/Kolkata</code>", reply_markup=kb([CANCEL]))
        return
    await db.set_setting("timezone", name)
    await db.log(message.from_user.id, "setting_timezone", name)
    await state.clear()
    text, markup = await _render(db, cfg)
    await message.answer("✅ Timezone updated.\n\n" + text, reply_markup=markup)


# ---------- backup / restore ----------
async def send_backup(bot: Bot, db: Database, chat_id: int, note: str = "") -> None:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M")
    path = os.path.join(tempfile.gettempdir(), f"bot_backup_{stamp}.db")
    try:
        await db.backup_to(path)
        await bot.send_document(chat_id, FSInputFile(path, filename=f"bot_backup_{stamp}.db"),
                                caption=f"💾 Database backup {note}\nTo restore: send this file back to the bot with the caption /restore")
    finally:
        if os.path.exists(path):
            os.remove(path)


@router.callback_query(F.data == "s:backup")
async def cb_backup(cb: CallbackQuery, db: Database, bot: Bot):
    await cb.answer("Creating backup…")
    try:
        await send_backup(bot, db, cb.from_user.id)
    except Exception as e:
        log.exception("Backup failed")
        await bot.send_message(cb.from_user.id, f"❌ Backup failed: {esc(e)}")


@router.message(F.chat.type == "private", F.document.file_name.endswith(".db"), F.caption == "/restore")
async def msg_restore(message: Message, bot: Bot, db: Database, cfg: Config, role: str):
    if role != "owner":
        await message.answer("⛔ Only the owner can restore the database.")
        return
    tmp = os.path.join(tempfile.gettempdir(), "restore_upload.db")
    try:
        await bot.download(message.document, destination=tmp)
        con = sqlite3.connect(tmp)
        tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        con.close()
        if not {"admins", "channels", "videos", "publications"} <= tables:
            await message.answer("❌ This file is not a valid backup of this bot.")
            return
        await db.replace_with(tmp)
        await db.ensure_owner(cfg.owner_id)
        await db.log(message.from_user.id, "db_restore", message.document.file_name)
        await message.answer("✅ <b>Database restored.</b> Channels, videos and settings are back.",
                             reply_markup=kb([HOME]))
    except Exception as e:
        log.exception("Restore failed")
        await message.answer(f"❌ Restore failed: {esc(e)}")
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
