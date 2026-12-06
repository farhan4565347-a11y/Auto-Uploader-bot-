"""Main menu, cancel, activity logs and admin management."""

from aiogram import F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from database import Database
from keyboards.admin_keyboard import CANCEL, HOME, confirm_kb, kb, main_menu_kb
from utils.helpers import esc, fmt_dt, iarg, sarg, show

router = Router()
MENU_TEXT = "🤖 <b>Video Manager — Admin Panel</b>\n\nChoose an option below:"
ROLE_ICON = {"owner": "👑", "admin": "🛡", "editor": "✍️"}
ROLE_INFO = ("<b>Roles</b>\n👑 owner — everything\n🛡 admin — channels, publishing, captions, logs\n"
             "✍️ editor — receive videos, captions, publish")


class AddAdmin(StatesGroup):
    user_id = State()


@router.message(CommandStart())
@router.message(Command("menu"))
async def cmd_start(message: Message, state: FSMContext):
    await state.clear()
    await message.answer(MENU_TEXT, reply_markup=main_menu_kb())


@router.message(Command("cancel"))
async def cmd_cancel(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("✅ Operation cancelled.\n\n" + MENU_TEXT, reply_markup=main_menu_kb())


@router.callback_query(F.data == "m:home")
async def cb_home(cb: CallbackQuery, state: FSMContext):
    await cb.answer()
    await state.clear()
    await show(cb, MENU_TEXT, main_menu_kb())


@router.callback_query(F.data == "m:cancel")
async def cb_cancel(cb: CallbackQuery, state: FSMContext):
    await cb.answer("Cancelled")
    await state.clear()
    await show(cb, "✅ Current operation cancelled.\n\n" + MENU_TEXT, main_menu_kb())


# ---------------- Activity logs ----------------
@router.callback_query(F.data == "m:logs")
async def cb_logs(cb: CallbackQuery, db: Database):
    await cb.answer()
    tz = await db.get_setting("timezone", "UTC")
    logs = await db.recent_logs(20)
    lines = [f"<code>{fmt_dt(l['created_at'], tz)}</code> · <code>{l['user_id']}</code> · "
             f"<b>{esc(l['action'])}</b> {esc((l['details'] or '')[:70])}" for l in logs]
    text = "📋 <b>Activity Logs</b> (latest 20)\n\n" + ("\n".join(lines) if lines else "No activity yet.")
    await show(cb, text, kb([("🔄 Refresh", "m:logs")], [HOME]))


# ---------------- Admin management (owner only) ----------------
def _admin_menu():
    return kb([("➕ Add Admin", "a:add"), ("📋 List Admins", "a:list")],
              [("✏️ Change Role", "a:pick:chg"), ("🗑 Remove Admin", "a:pick:rm")], [HOME])


@router.callback_query(F.data == "m:admins")
async def cb_admins(cb: CallbackQuery):
    await cb.answer()
    await show(cb, "👤 <b>Admin Management</b>\n\n" + ROLE_INFO, _admin_menu())


@router.callback_query(F.data == "a:list")
async def cb_alist(cb: CallbackQuery, db: Database):
    await cb.answer()
    rows = await db.list_admins()
    lines = [f"{ROLE_ICON[a['role']]} <code>{a['user_id']}</code> — {a['role']}" for a in rows]
    await show(cb, "📋 <b>Authorized users</b>\n\n" + "\n".join(lines), kb([("⬅️ Back", "m:admins"), HOME]))


@router.callback_query(F.data == "a:add")
async def cb_aadd(cb: CallbackQuery, state: FSMContext):
    await cb.answer()
    await state.set_state(AddAdmin.user_id)
    await show(cb, "➕ <b>Add Admin</b>\n\nSend the numeric Telegram user ID of the person "
                   "(they can get it from @userinfobot).", kb([CANCEL]))


@router.message(AddAdmin.user_id)
async def msg_aadd(message: Message, state: FSMContext, db: Database):
    txt = (message.text or "").strip()
    if not txt.isdigit() or int(txt) <= 0:
        await message.answer("❌ Send a valid numeric user ID.", reply_markup=kb([CANCEL]))
        return
    uid = int(txt)
    if await db.get_role(uid):
        await message.answer("⚠️ This user is already authorized.", reply_markup=kb([("⬅️ Back", "m:admins"), HOME]))
        await state.clear()
        return
    await state.clear()
    await message.answer(f"Choose a role for <code>{uid}</code>:\n\n{ROLE_INFO}",
                         reply_markup=kb([("🛡 Admin", f"a:addr:{uid}:admin"), ("✍️ Editor", f"a:addr:{uid}:editor")],
                                         [CANCEL]))


@router.callback_query(F.data.startswith("a:addr:"))
async def cb_aaddr(cb: CallbackQuery, db: Database):
    uid, role = iarg(cb.data, 2), sarg(cb.data, 3)
    if uid is None or role not in ("admin", "editor"):
        await cb.answer("Invalid request", show_alert=True)
        return
    if await db.get_role(uid):
        await cb.answer("Already authorized", show_alert=True)
        return
    await cb.answer()
    await db.add_admin(uid, role, cb.from_user.id)
    await db.log(cb.from_user.id, "admin_add", f"{uid} as {role}")
    await show(cb, f"✅ User <code>{uid}</code> added as <b>{role}</b>.", _admin_menu())


async def _pick(cb, db, action_prefix, title):
    admins = [a for a in await db.list_admins() if a["role"] != "owner"]
    if not admins:
        await show(cb, "No other admins exist.", kb([("⬅️ Back", "m:admins"), HOME]))
        return
    rows = [[(f"{ROLE_ICON[a['role']]} {a['user_id']} ({a['role']})", f"{action_prefix}:{a['user_id']}")]
            for a in admins]
    rows.append([("⬅️ Back", "m:admins")])
    await show(cb, title, kb(*rows))


@router.callback_query(F.data == "a:pick:rm")
async def cb_apick_rm(cb: CallbackQuery, db: Database):
    await cb.answer()
    await _pick(cb, db, "a:rm", "🗑 <b>Select an admin to remove</b>")


@router.callback_query(F.data == "a:pick:chg")
async def cb_apick_chg(cb: CallbackQuery, db: Database):
    await cb.answer()
    await _pick(cb, db, "a:chg", "✏️ <b>Select an admin to change role</b>")


@router.callback_query(F.data.startswith("a:rm:"))
async def cb_arm(cb: CallbackQuery, db: Database):
    uid = iarg(cb.data, 2)
    if uid is None or await db.get_role(uid) in (None, "owner"):
        await cb.answer("Cannot remove this user", show_alert=True)
        return
    await cb.answer()
    await show(cb, f"Remove user <code>{uid}</code>?", confirm_kb(f"a:rmy:{uid}", "m:admins"))


@router.callback_query(F.data.startswith("a:rmy:"))
async def cb_army(cb: CallbackQuery, db: Database):
    uid = iarg(cb.data, 2)
    if uid is None or await db.get_role(uid) in (None, "owner"):
        await cb.answer("Cannot remove this user", show_alert=True)
        return
    await cb.answer("Removed")
    await db.remove_admin(uid)
    await db.log(cb.from_user.id, "admin_remove", str(uid))
    await show(cb, f"✅ User <code>{uid}</code> removed.", _admin_menu())


@router.callback_query(F.data.startswith("a:chg:"))
async def cb_achg(cb: CallbackQuery, db: Database):
    uid = iarg(cb.data, 2)
    if uid is None or await db.get_role(uid) in (None, "owner"):
        await cb.answer("Cannot change this user", show_alert=True)
        return
    await cb.answer()
    await show(cb, f"Choose the new role for <code>{uid}</code>:",
               kb([("🛡 Admin", f"a:set:{uid}:admin"), ("✍️ Editor", f"a:set:{uid}:editor")], [("⬅️ Back", "m:admins")]))


@router.callback_query(F.data.startswith("a:set:"))
async def cb_aset(cb: CallbackQuery, db: Database):
    uid, role = iarg(cb.data, 2), sarg(cb.data, 3)
    if uid is None or role not in ("admin", "editor") or await db.get_role(uid) in (None, "owner"):
        await cb.answer("Invalid request", show_alert=True)
        return
    await cb.answer("Updated")
    await db.set_admin_role(uid, role)
    await db.log(cb.from_user.id, "admin_role", f"{uid} -> {role}")
    await show(cb, f"✅ User <code>{uid}</code> is now <b>{role}</b>.", _admin_menu())
