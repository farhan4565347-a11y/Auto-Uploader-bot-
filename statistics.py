from aiogram import F, Router
from aiogram.types import CallbackQuery

from database import Database
from keyboards.admin_keyboard import HOME, kb
from utils.helpers import esc, fmt_dt, show

router = Router()


@router.callback_query(F.data == "m:stats")
async def cb_stats(cb: CallbackQuery, db: Database):
    await cb.answer()
    s = await db.stats()
    tz = await db.get_setting("timezone", "UTC")
    recent = [f"• <code>{fmt_dt(l['created_at'], tz)}</code> {esc(l['action'])}" for l in await db.recent_logs(5)]
    text = ("📊 <b>Statistics</b>\n\n"
            f"📺 Registered channels: <b>{s['channels']}</b>\n"
            f"📥 Videos received: <b>{s['received']}</b>\n"
            f"🎬 Managed videos: <b>{s['managed']}</b>\n"
            f"⏳ Pending videos: <b>{s['pending']}</b>\n"
            f"✅ Successful publications: <b>{s['ok']}</b>\n"
            f"❌ Failed publications: <b>{s['failed']}</b>\n"
            f"🕒 Scheduled posts: <b>{s['scheduled']}</b>\n\n"
            "🧾 <b>Recent activity</b>\n" + ("\n".join(recent) or "—"))
    await show(cb, text, kb([("🔄 Refresh", "m:stats")], [HOME]))
