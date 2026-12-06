from .admin_keyboard import HOME, kb
from utils.helpers import episode_title


def video_card_kb(vid: int):
    return kb(
        [("📤 Publish Video", f"p:pub:{vid}"), ("📝 Edit Caption", f"cp:edit:{vid}")],
        [("📺 Select Channel", f"p:sel:{vid}:0"), ("👁 Preview Video", f"v:prev:{vid}")],
        [("🛠 Caption Tools", f"cp:menu:{vid}")],
        [("❌ Cancel", f"v:cancel:{vid}")],
    )


def video_list_kb(videos: list, action: str, extra_rows=None):
    rows = [[(f"#{v['id']} · {episode_title(v)[:38]}", f"{action}:{v['id']}")] for v in videos]
    rows += extra_rows or []
    rows.append([HOME])
    return kb(*rows)


def caption_menu_kb(vid: int):
    return kb(
        [("✏️ Edit Caption", f"cp:edit:{vid}"), ("➕ Add Caption", f"cp:add:{vid}")],
        [("🧹 Remove Caption", f"cp:rm:{vid}"), ("⭐ Apply Default", f"cp:def:{vid}")],
        [("👁 Preview Final Caption", f"cp:prev:{vid}"), ("↩️ Restore Original", f"cp:orig:{vid}")],
        [("💾 Save as Template", f"cp:tpl:{vid}")],
        [("⬅️ Back to Video", f"v:open:{vid}")],
    )


def select_kb(vid: int, channels: list, selected: set, force: int):
    rows = []
    for c in channels:
        mark = "✅" if c["id"] in selected else "⬜"
        star = " ⭐" if c["is_default"] else ""
        rows.append([(f"{mark} {c['name']}{star}", f"p:t:{vid}:{c['id']}:{force}")])
    rows.append([("☑️ Select All", f"p:all:{vid}:{force}"), ("🧹 Clear", f"p:clr:{vid}:{force}")])
    rows.append([("➡️ Continue", f"p:go:{vid}:{force}")])
    rows.append([("⬅️ Back", f"v:open:{vid}"), HOME])
    return kb(*rows)


def confirm_publish_kb(vid: int, force: int, scheds: list):
    rows = [
        [("🚀 Publish Now", f"p:now:{vid}:{force}"), ("🕒 Schedule", f"p:sch:{vid}:{force}")],
        [("📺 Change Channels", f"p:sel:{vid}:{force}"), ("📝 Caption", f"cp:menu:{vid}")],
    ]
    for s in scheds:
        rows.append([(f"🚫 Cancel schedule · {s['channel_name'][:20]}", f"p:schc:{s['id']}")])
    rows.append([("❌ Cancel", f"v:open:{vid}"), HOME])
    return kb(*rows)
