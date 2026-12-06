from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

HOME = ("🏠 Main Menu", "m:home")
CANCEL = ("❌ Cancel Operation", "m:cancel")


def kb(*rows) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=t, callback_data=d) for t, d in row] for row in rows if row])


def confirm_kb(yes: str, no: str) -> InlineKeyboardMarkup:
    return kb([("✅ Yes, confirm", yes), ("↩️ No, go back", no)])


def main_menu_kb() -> InlineKeyboardMarkup:
    return kb(
        [("📺 Manage Channels", "m:channels"), ("➕ Add New Channel", "m:addch")],
        [("🎬 Video Manager", "m:videos"), ("📤 Publish Video", "m:publish")],
        [("📂 Channel Library", "m:library"), ("📝 Caption Manager", "m:captions")],
        [("📊 Statistics", "m:stats"), ("⚙️ Bot Settings", "m:settings")],
        [("👤 Admin Management", "m:admins"), ("📋 Activity Logs", "m:logs")],
        [("❌ Cancel Operation", "m:cancel")],
    )
