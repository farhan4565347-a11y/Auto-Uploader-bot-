"""Async SQLite access layer."""
import logging
import os
import shutil
from typing import Any, Optional

import aiosqlite

from .models import DEFAULT_SETTINGS, SCHEMA

log = logging.getLogger(__name__)


class Database:
    def __init__(self, path: str):
        self.path = path
        self.conn: Optional[aiosqlite.Connection] = None

    # ---------- core ----------
    async def connect(self) -> None:
        self.conn = await aiosqlite.connect(self.path)
        self.conn.row_factory = aiosqlite.Row
        await self.conn.execute("PRAGMA foreign_keys = ON")
        await self.conn.executescript(SCHEMA)
        await self.conn.commit()
        for k, v in DEFAULT_SETTINGS.items():
            await self.conn.execute("INSERT OR IGNORE INTO bot_settings(key, value) VALUES (?, ?)", (k, v))
        await self.conn.commit()

    async def close(self) -> None:
        if self.conn:
            await self.conn.close()
            self.conn = None

    async def _exec(self, sql: str, params: tuple = ()) -> int:
        cur = await self.conn.execute(sql, params)
        await self.conn.commit()
        last = cur.lastrowid
        await cur.close()
        return last

    async def _one(self, sql: str, params: tuple = ()) -> Optional[dict]:
        async with self.conn.execute(sql, params) as cur:
            row = await cur.fetchone()
        return dict(row) if row else None

    async def _all(self, sql: str, params: tuple = ()) -> list[dict]:
        async with self.conn.execute(sql, params) as cur:
            rows = await cur.fetchall()
        return [dict(r) for r in rows]

    async def _scalar(self, sql: str, params: tuple = ()) -> Any:
        row = await self._one(sql, params)
        return list(row.values())[0] if row else 0

    # ---------- backup / restore ----------
    async def backup_to(self, path: str) -> None:
        if os.path.exists(path):
            os.remove(path)
        await self.conn.execute(f"VACUUM INTO '{path}'")

    async def replace_with(self, src_path: str) -> None:
        await self.close()
        shutil.copyfile(src_path, self.path)
        await self.connect()

    # ---------- settings ----------
    async def get_setting(self, key: str, default: str = "") -> str:
        row = await self._one("SELECT value FROM bot_settings WHERE key=?", (key,))
        return row["value"] if row else DEFAULT_SETTINGS.get(key, default)

    async def set_setting(self, key: str, value: str) -> None:
        await self._exec(
            "INSERT INTO bot_settings(key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))

    async def bump_received(self) -> None:
        n = int(await self.get_setting("received_total", "0") or 0)
        await self.set_setting("received_total", str(n + 1))

    # ---------- admins ----------
    async def ensure_owner(self, owner_id: int) -> None:
        await self.conn.execute("UPDATE admins SET role='admin' WHERE role='owner' AND user_id<>?", (owner_id,))
        await self.conn.execute(
            "INSERT INTO admins(user_id, role) VALUES (?, 'owner') "
            "ON CONFLICT(user_id) DO UPDATE SET role='owner'", (owner_id,))
        await self.conn.commit()

    async def get_role(self, user_id: int) -> Optional[str]:
        row = await self._one("SELECT role FROM admins WHERE user_id=?", (user_id,))
        return row["role"] if row else None

    async def list_admins(self) -> list[dict]:
        return await self._all(
            "SELECT * FROM admins ORDER BY CASE role WHEN 'owner' THEN 0 WHEN 'admin' THEN 1 ELSE 2 END, user_id")

    async def add_admin(self, user_id: int, role: str, by: int) -> None:
        await self._exec("INSERT INTO admins(user_id, role, added_by) VALUES (?, ?, ?)", (user_id, role, by))

    async def set_admin_role(self, user_id: int, role: str) -> None:
        await self._exec("UPDATE admins SET role=? WHERE user_id=? AND role<>'owner'", (role, user_id))

    async def remove_admin(self, user_id: int) -> None:
        await self._exec("DELETE FROM admins WHERE user_id=? AND role<>'owner'", (user_id,))

    # ---------- channels ----------
    async def add_channel(self, chat_id: int, name: str, username: Optional[str], by: int) -> int:
        return await self._exec(
            "INSERT INTO channels(chat_id, name, username, added_by) VALUES (?, ?, ?, ?)",
            (chat_id, name, username, by))

    async def list_channels(self) -> list[dict]:
        return await self._all("SELECT * FROM channels ORDER BY is_default DESC, id")

    async def get_channel(self, cid: int) -> Optional[dict]:
        return await self._one("SELECT * FROM channels WHERE id=?", (cid,))

    async def get_channel_by_chat(self, chat_id: int) -> Optional[dict]:
        return await self._one("SELECT * FROM channels WHERE chat_id=?", (chat_id,))

    async def get_default_channel(self) -> Optional[dict]:
        return await self._one("SELECT * FROM channels WHERE is_default=1 LIMIT 1")

    async def rename_channel(self, cid: int, name: str) -> None:
        await self._exec("UPDATE channels SET name=? WHERE id=?", (name, cid))

    async def delete_channel(self, cid: int) -> None:
        await self._exec("DELETE FROM channels WHERE id=?", (cid,))

    async def set_default_channel(self, cid: int) -> None:
        await self.conn.execute("UPDATE channels SET is_default=0")
        await self.conn.execute("UPDATE channels SET is_default=1 WHERE id=?", (cid,))
        await self.conn.commit()

    async def channel_pub_count(self, cid: int) -> int:
        return await self._scalar("SELECT COUNT(*) FROM publications WHERE channel_id=?", (cid,))

    # ---------- videos ----------
    async def add_video(self, **f) -> int:
        cols = ("uploader_id", "src_chat_id", "src_message_id", "kind", "file_id", "file_unique_id",
                "file_name", "file_size", "duration", "caption", "original_caption")
        return await self._exec(
            f"INSERT INTO videos({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
            tuple(f.get(c) for c in cols))

    async def get_video(self, vid: int) -> Optional[dict]:
        return await self._one("SELECT * FROM videos WHERE id=?", (vid,))

    async def list_pending(self, limit: int = 10) -> list[dict]:
        return await self._all("SELECT * FROM videos WHERE status='pending' ORDER BY id DESC LIMIT ?", (limit,))

    async def list_managed(self, offset: int, limit: int) -> list[dict]:
        return await self._all(
            "SELECT * FROM videos WHERE status='managed' ORDER BY id DESC LIMIT ? OFFSET ?", (limit, offset))

    async def count_managed(self) -> int:
        return await self._scalar("SELECT COUNT(*) FROM videos WHERE status='managed'")

    async def search_managed(self, q: str) -> list[dict]:
        like = f"%{q}%"
        return await self._all(
            "SELECT * FROM videos WHERE status='managed' AND (file_name LIKE ? OR caption LIKE ?) "
            "ORDER BY id DESC LIMIT 20", (like, like))

    async def set_caption(self, vid: int, caption: Optional[str]) -> None:
        await self._exec("UPDATE videos SET caption=? WHERE id=?", (caption, vid))

    async def set_targets(self, vid: int, ids: list[int]) -> None:
        await self._exec("UPDATE videos SET targets=? WHERE id=?", (",".join(str(i) for i in ids), vid))

    async def set_video_status(self, vid: int, status: str) -> None:
        await self._exec("UPDATE videos SET status=? WHERE id=?", (status, vid))

    async def delete_video(self, vid: int) -> None:
        await self._exec("DELETE FROM videos WHERE id=?", (vid,))

    # ---------- publications ----------
    async def add_pub(self, video_id: int, channel_id: int, msg_id: Optional[int],
                      status: str, error: Optional[str], by: int) -> int:
        return await self._exec(
            "INSERT INTO publications(video_id, channel_id, dest_message_id, status, error, published_by) "
            "VALUES (?, ?, ?, ?, ?, ?)", (video_id, channel_id, msg_id, status, error, by))

    async def update_pub(self, pid: int, status: str, msg_id: Optional[int], error: Optional[str], by: int) -> None:
        await self._exec(
            "UPDATE publications SET status=?, dest_message_id=?, error=?, published_by=?, "
            "created_at=CURRENT_TIMESTAMP WHERE id=?", (status, msg_id, error, by, pid))

    _PUB_SQL = ("SELECT p.*, c.name AS channel_name, c.chat_id AS channel_chat_id "
                "FROM publications p JOIN channels c ON c.id = p.channel_id ")

    async def get_pub(self, pid: int) -> Optional[dict]:
        return await self._one(self._PUB_SQL + "WHERE p.id=?", (pid,))

    async def list_pubs(self, vid: int) -> list[dict]:
        return await self._all(self._PUB_SQL + "WHERE p.video_id=? ORDER BY p.id DESC", (vid,))

    async def has_success(self, vid: int, cid: int) -> bool:
        return bool(await self._scalar(
            "SELECT COUNT(*) FROM publications WHERE video_id=? AND channel_id=? AND status='success'", (vid, cid)))

    async def mark_pub_deleted(self, pid: int) -> None:
        await self._exec("UPDATE publications SET status='deleted' WHERE id=?", (pid,))

    # ---------- caption templates ----------
    async def add_template(self, name: str, text: str, by: int) -> int:
        return await self._exec("INSERT INTO caption_templates(name, text, created_by) VALUES (?, ?, ?)",
                                (name, text, by))

    async def list_templates(self) -> list[dict]:
        return await self._all("SELECT * FROM caption_templates ORDER BY is_default DESC, id")

    async def get_template(self, tid: int) -> Optional[dict]:
        return await self._one("SELECT * FROM caption_templates WHERE id=?", (tid,))

    async def get_default_template(self) -> Optional[dict]:
        return await self._one("SELECT * FROM caption_templates WHERE is_default=1 LIMIT 1")

    async def delete_template(self, tid: int) -> None:
        await self._exec("DELETE FROM caption_templates WHERE id=?", (tid,))

    async def set_default_template(self, tid: int) -> None:
        await self.conn.execute("UPDATE caption_templates SET is_default=0")
        await self.conn.execute("UPDATE caption_templates SET is_default=1 WHERE id=?", (tid,))
        await self.conn.commit()

    # ---------- scheduled posts ----------
    async def add_scheduled(self, vid: int, cid: int, run_at: str, by: int, force: bool) -> int:
        return await self._exec(
            "INSERT INTO scheduled_posts(video_id, channel_id, run_at, force, created_by) VALUES (?, ?, ?, ?, ?)",
            (vid, cid, run_at, int(force), by))

    async def has_pending_sched(self, vid: int, cid: int) -> bool:
        return bool(await self._scalar(
            "SELECT COUNT(*) FROM scheduled_posts WHERE video_id=? AND channel_id=? AND status='pending'",
            (vid, cid)))

    _SCHED_SQL = ("SELECT s.*, c.name AS channel_name, v.file_name, v.caption "
                  "FROM scheduled_posts s JOIN channels c ON c.id=s.channel_id "
                  "JOIN videos v ON v.id=s.video_id ")

    async def get_sched(self, sid: int) -> Optional[dict]:
        return await self._one(self._SCHED_SQL + "WHERE s.id=?", (sid,))

    async def list_sched(self, vid: Optional[int] = None) -> list[dict]:
        if vid is None:
            return await self._all(self._SCHED_SQL + "WHERE s.status='pending' ORDER BY s.run_at LIMIT 30")
        return await self._all(
            self._SCHED_SQL + "WHERE s.status='pending' AND s.video_id=? ORDER BY s.run_at", (vid,))

    async def due_sched(self, now_utc: str) -> list[dict]:
        return await self._all(
            "SELECT * FROM scheduled_posts WHERE status='pending' AND run_at<=? ORDER BY run_at", (now_utc,))

    async def set_sched_status(self, sid: int, status: str, error: Optional[str] = None) -> None:
        await self._exec("UPDATE scheduled_posts SET status=?, error=? WHERE id=?", (status, error, sid))

    async def cancel_sched(self, sid: int) -> bool:
        s = await self._one("SELECT status FROM scheduled_posts WHERE id=?", (sid,))
        if not s or s["status"] != "pending":
            return False
        await self.set_sched_status(sid, "cancelled")
        return True

    # ---------- logs & stats ----------
    async def log(self, user_id: Optional[int], action: str, details: str = "") -> None:
        try:
            await self._exec("INSERT INTO activity_logs(user_id, action, details) VALUES (?, ?, ?)",
                             (user_id, action, details[:300]))
        except Exception:  # logging must never break a feature
            log.exception("activity log failed")

    async def recent_logs(self, n: int = 20) -> list[dict]:
        return await self._all("SELECT * FROM activity_logs ORDER BY id DESC LIMIT ?", (n,))

    async def stats(self) -> dict:
        return {
            "channels": await self._scalar("SELECT COUNT(*) FROM channels"),
            "received": int(await self.get_setting("received_total", "0") or 0),
            "ok": await self._scalar("SELECT COUNT(*) FROM publications WHERE status IN ('success','deleted')"),
            "failed": await self._scalar("SELECT COUNT(*) FROM publications WHERE status='failed'"),
            "managed": await self.count_managed(),
            "pending": await self._scalar("SELECT COUNT(*) FROM videos WHERE status='pending'"),
            "scheduled": await self._scalar("SELECT COUNT(*) FROM scheduled_posts WHERE status='pending'"),
        }
