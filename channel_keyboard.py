from .admin_keyboard import HOME, kb


def channels_menu_kb():
    return kb(
        [("📋 Show All Channels", "c:list"), ("➕ Add Channel", "c:add")],
        [("🗑 Remove Channel", "c:pick:rm"), ("✏️ Edit Channel Name", "c:pick:ren")],
        [("🔐 Check Admin Permissions", "c:pick:chk")],
        [("ℹ️ Channel Details", "c:pick:det"), ("⭐ Set Default Channel", "c:pick:def")],
        [HOME],
    )


def channel_pick_kb(action: str, channels: list, back: str = "m:channels"):
    rows = [[(f"{'⭐ ' if c['is_default'] else ''}{c['name']}", f"c:{action}:{c['id']}")] for c in channels]
    rows.append([("⬅️ Back", back), HOME])
    return kb(*rows)


def channel_detail_kb(cid: int):
    return kb(
        [("🔐 Check Permissions", f"c:chk:{cid}"), ("✏️ Rename", f"c:ren:{cid}")],
        [("⭐ Set Default", f"c:def:{cid}"), ("🗑 Remove", f"c:rm:{cid}")],
        [("⬅️ Channels", "m:channels"), HOME],
    )
