"""Publishing engine: copyMessage with duplicate protection, retries, reports and scheduling."""
import asyncio
import logging
import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

from aiogram import Bot

from database import Database
from keyboards.admin_keyboard import HOME, kb
from services.progress_service import SPEEDS, ProgressService
from services.telegram_service import PublishError, copy_video
from utils.helpers import episode_title, esc

log = logging.getLogger(__name__)


@dataclass
class Result:
    channel: dict
    ok: bool
    message_id: Optional[int] = None
    error: Optional[str] = None
    method: Optional[str] = None
    skipped: bool = False
    pub_id: Optional[int] = None
    video: Optional[dict] = None


class PublishingService:
    def __init__(self, bot: Bot, db: Database, progress: ProgressService):
        self.bot, self.db, self.progress = bot, db, progress
        self.jobs: dict[str, asyncio.Event] = {}
        self.inflight: set[tuple[int, int]] = set()
        self.busy: set[int] = set()
        self._tasks: set[asyncio.Task] = set()

    # ---------- helpers ----------
    def spawn(self, coro) -> None:
        task = asyncio.create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def is_busy(self, vid: int) -> bool:
        return vid in self.busy or any(k[0] == vid for k in self.inflight)

    def abort(self, job_id: Optional[str]) -> bool:
        ev = self.jobs.get(job_id or "")
        if ev and not ev.is_set():
            ev.set()
            return True
        return False

    async def _flags(self) -> tuple[bool, bool]:
        return (await self.db.get_setting("protect_content") == "1",
                await self.db.get_setting("disable_notification") == "1")

    # ---------- core ----------
    async def publish_core(self, video: dict, channels: list[dict], user_id: int, force: bool = False) -> list[Result]:
        protect, silent = await self._flags()
        results: list[Result] = []
        for ch in channels:
            key = (video["id"], ch["id"])
            if key in self.inflight:
                results.append(Result(ch, False, error="Publication already in progress", skipped=True))
                continue
            if not force and await self.db.has_success(video["id"], ch["id"]):
                results.append(Result(ch, False, error="Already published (duplicate prevented)", skipped=True))
                continue
            self.inflight.add(key)
            try:
                mid, method = await copy_video(self.bot, ch["chat_id"], video, video.get("caption"), protect, silent)
                pid = await self.db.add_pub(video["id"], ch["id"], mid, "success", None, user_id)
                results.append(Result(ch, True, mid, method=method, pub_id=pid))
                await self.db.log(user_id, "publish_ok", f"video #{video['id']} -> {ch['name']} ({method})")
            except PublishError as e:
                pid = await self.db.add_pub(video["id"], ch["id"], None, "failed", str(e), user_id)
                results.append(Result(ch, False, error=str(e), pub_id=pid))
                await self.db.log(user_id, "publish_fail", f"video #{video['id']} -> {ch['name']}: {e}")
            except Exception as e:  # never crash the job
                log.exception("Unexpected publish error")
                pid = await self.db.add_pub(video["id"], ch["id"], None, "failed", f"Unexpected error: {e}", user_id)
                results.append(Result(ch, False, error=f"Unexpected error: {e}", pub_id=pid))
            finally:
                self.inflight.discard(key)
        if any(r.ok for r in results):
            await self.db.set_video_status(video["id"], "managed")
        return results

    async def retry_pub(self, pub: dict, user_id: int) -> tuple[dict, Result]:
        video = await self.db.get_video(pub["video_id"])
        channel = await self.db.get_channel(pub["channel_id"])
        if not video or not channel:
            return video or {"id": pub["video_id"]}, Result(channel or {"name": "?"}, False, error="Video or channel no longer exists")
        key = (video["id"], channel["id"])
        if key in self.inflight:
            return video, Result(channel, False, error="Publication already in progress", skipped=True)
        protect, silent = await self._flags()
        self.inflight.add(key)
        try:
            mid, method = await copy_video(self.bot, channel["chat_id"], video, video.get("caption"), protect, silent)
            await self.db.update_pub(pub["id"], "success", mid, None, user_id)
            await self.db.set_video_status(video["id"], "managed")
            await self.db.log(user_id, "retry_ok", f"video #{video['id']} -> {channel['name']}")
            return video, Result(channel, True, mid, method=method, pub_id=pub["id"])
        except PublishError as e:
            await self.db.update_pub(pub["id"], "failed", None, str(e), user_id)
            return video, Result(channel, False, error=str(e), pub_id=pub["id"])
        finally:
            self.inflight.discard(key)

    # ---------- reporting ----------
    @staticmethod
    def build_report(video: dict, results: list[Result]):
        ok = [r for r in results if r.ok]
        failed = [r for r in results if not r.ok and not r.skipped]
        if ok and not failed:
            head = "🎉 <b>Published Successfully</b>"
        elif ok:
            head = "⚠️ <b>Published with some errors</b>"
        elif failed:
            head = "❌ <b>Publishing Failed</b>"
        else:
            head = "⏭ <b>Nothing published</b>"
        lines = [head, "", f"<b>Episode:</b> {esc(episode_title(video))}", ""]
        for r in results:
            name = esc(r.channel.get("name"))
            if r.ok:
                lines.append(f"✅ {name} — message #{r.message_id}")
            elif r.skipped:
                lines.append(f"⏭ {name} — {esc(r.error)}")
            else:
                lines.append(f"❌ {name} — {esc(r.error)}")
        rows = [[(f"🔁 Retry · {r.channel['name'][:22]}", f"p:retry:{r.pub_id}")] for r in failed if r.pub_id]
        if any(r.skipped for r in results):
            rows.append([("🔁 Republish anyway", f"p:sel:{video['id']}:1")])
        rows.append([("📂 View in Library", f"l:v:{video['id']}"), HOME])
        return "\n".join(lines), kb(*rows)

    # ---------- interactive job: progress card inside each target channel ----------
    async def _drop(self, chat_id: int, mid: Optional[int], fallback: str) -> bool:
        """Delete the progress message; if not allowed, edit it to a neutral text."""
        if mid is None:
            return True
        try:
            await self.bot.delete_message(chat_id, mid)
            return True
        except Exception:
            try:
                await self.bot.edit_message_text(fallback, chat_id=chat_id, message_id=mid)
            except Exception:
                pass
            return False

    @staticmethod
    def _display_name(video: dict) -> str:
        """Real file name of the forwarded video (auto-generated fallback names are replaced)."""
        fn = video.get("file_name") or ""
        if fn and not re.match(r"^(video|document)_", fn):
            return fn
        return episode_title(video)

    async def _channel_job(self, ch: dict, video: dict, user_id: int, force: bool,
                           delay: float, abort: asyncio.Event, done0: int = 0,
                           files: int = 1) -> Optional[Result]:
        label = self._display_name(video)
        try:
            finished, mid = await self.progress.run_channel(
                self.bot, ch["chat_id"], label, video.get("file_size"), delay, abort, done0, files)
        except PublishError as e:
            msg = f"Cannot post progress in channel: {e}"
            pid = await self.db.add_pub(video["id"], ch["id"], None, "failed", msg, user_id)
            return Result(ch, False, error=msg, pub_id=pid)
        if not finished:
            await self._drop(ch["chat_id"], mid, "🚫 Upload cancelled")
            return None
        removed = await self._drop(ch["chat_id"], mid, "✅ Upload complete")
        res = (await self.publish_core(video, [ch], user_id, force))[0]
        if not res.ok and not removed and mid is not None:
            try:
                await self.bot.edit_message_text("❌ Upload failed", chat_id=ch["chat_id"], message_id=mid)
            except Exception:
                pass
        return res

    async def run_interactive(self, msg, video: dict, channels: list[dict], user_id: int, force: bool) -> None:
        job_id = uuid.uuid4().hex[:8]
        abort = asyncio.Event()
        self.jobs[job_id] = abort
        self.busy.add(video["id"])
        try:
            delay = SPEEDS.get(await self.db.get_setting("progress_speed", "normal"), 1.0)
            results: list[Result] = []
            to_run: list[dict] = []
            for ch in channels:
                if not force and await self.db.has_success(video["id"], ch["id"]):
                    results.append(Result(ch, False, error="Already published (duplicate prevented)", skipped=True))
                else:
                    to_run.append(ch)
            if to_run:
                names = "\n".join(f"• {esc(c['name'])}" for c in to_run)
                await msg.edit_text(
                    f"📡 <b>Live progress is running inside:</b>\n{names}\n\n"
                    f"When it reaches 100% the progress card disappears and the video is posted "
                    f"(without a forward label).",
                    reply_markup=kb([("❌ Cancel Publication", f"p:abort:{job_id}")]))
                outs = await asyncio.gather(
                    *(self._channel_job(c, video, user_id, force, delay, abort) for c in to_run))
                results += [r for r in outs if r]
                if any(r is None for r in outs):
                    await self.db.log(user_id, "publish_cancelled", f"video #{video['id']}")
            if abort.is_set() and not results:
                await msg.edit_text("🚫 <b>Publication cancelled.</b>\nNothing was published.",
                                    reply_markup=kb([("📤 Back to video", f"v:open:{video['id']}"), HOME]))
                return
            text, markup = self.build_report(video, results)
            await msg.edit_text(text, reply_markup=markup)
        except Exception as e:
            log.exception("Interactive publish crashed")
            try:
                await msg.edit_text(f"❌ <b>Publishing failed</b>\n{esc(e)}", reply_markup=kb([HOME]))
            except Exception:
                pass
        finally:
            self.jobs.pop(job_id, None)
            self.busy.discard(video["id"])


    # ---------- batch: many videos, one by one, per channel ----------
    async def _batch_channel(self, ch: dict, videos: list[dict], user_id: int, delay: float,
                             abort: asyncio.Event) -> list[Result]:
        out: list[Result] = []
        todo: list[dict] = []
        for v in videos:
            if await self.db.has_success(v["id"], ch["id"]):
                out.append(Result(ch, False, error="Already published (duplicate prevented)",
                                  skipped=True, video=v))
            else:
                todo.append(v)
        for i, v in enumerate(todo):
            if abort.is_set():
                break
            r = await self._channel_job(ch, v, user_id, False, delay, abort, done0=i, files=len(todo))
            if r is None:          # cancelled
                break
            r.video = v
            out.append(r)
            if not r.ok and not r.skipped and (r.error or "").startswith("Cannot post progress"):
                out += [Result(ch, False, error="Skipped (channel error above)", skipped=True, video=x)
                        for x in todo[i + 1:]]
                break
        return out

    @staticmethod
    def build_batch_report(total: int, channels: list[dict], outs: list[list[Result]], cancelled: bool):
        failed_all = [r for o in outs for r in o if not r.ok and not r.skipped]
        any_ok = any(r.ok for o in outs for r in o)
        if cancelled:
            head = "🚫 <b>Batch cancelled</b>"
        elif any_ok and not failed_all:
            head = "🎉 <b>Batch published successfully</b>"
        elif any_ok:
            head = "⚠️ <b>Batch published with some errors</b>"
        elif failed_all:
            head = "❌ <b>Batch failed</b>"
        else:
            head = "⏭ <b>Nothing published</b>"
        lines = [head, "", f"📦 <b>Files:</b> {total}", ""]
        for ch, res in zip(channels, outs):
            ok = sum(1 for r in res if r.ok)
            skip = sum(1 for r in res if r.skipped)
            line = f"📺 <b>{esc(ch['name'])}</b> — ✅ {ok}/{total} published"
            if skip:
                line += f" · ⏭ {skip} skipped"
            lines.append(line)
            for r in [r for r in res if not r.ok and not r.skipped][:5]:
                lines.append(f"   ❌ {esc(episode_title(r.video or {'id': 0}))[:40]} — {esc(r.error)}")
        rows = [[(f"🔁 Retry · {episode_title(r.video)[:20]}", f"p:retry:{r.pub_id}")]
                for r in failed_all[:5] if r.pub_id and r.video]
        rows.append([("📂 Library", "m:library"), HOME])
        return "\n".join(lines), kb(*rows)

    async def run_batch(self, msg, videos: list[dict], channels: list[dict], user_id: int) -> None:
        job_id = uuid.uuid4().hex[:8]
        abort = asyncio.Event()
        self.jobs[job_id] = abort
        ids = [v["id"] for v in videos]
        self.busy.update(ids)
        try:
            delay = SPEEDS.get(await self.db.get_setting("progress_speed", "normal"), 1.0)
            names = "\n".join(f"• {esc(c['name'])}" for c in channels)
            await msg.edit_text(
                f"📡 <b>Batch started — {len(videos)} file(s)</b>\n\nLive progress is running inside:\n{names}\n\n"
                f"Files are uploaded one by one. After each file the card disappears and the video is "
                f"posted (without a forward label).",
                reply_markup=kb([("❌ Cancel Batch", f"p:abort:{job_id}")]))
            outs = await asyncio.gather(
                *(self._batch_channel(c, videos, user_id, delay, abort) for c in channels))
            if abort.is_set():
                await self.db.log(user_id, "batch_cancelled", f"{len(videos)} videos")
            await self.db.log(user_id, "batch_done", f"{len(videos)} videos -> {len(channels)} channel(s)")
            text, markup = self.build_batch_report(len(videos), channels, list(outs), abort.is_set())
            await msg.edit_text(text, reply_markup=markup)
        except Exception as e:
            log.exception("Batch publish crashed")
            try:
                await msg.edit_text(f"❌ <b>Batch failed</b>\n{esc(e)}", reply_markup=kb([HOME]))
            except Exception:
                pass
        finally:
            self.jobs.pop(job_id, None)
            self.busy.difference_update(ids)

    # ---------- scheduler ----------
    async def run_scheduler(self) -> None:
        log.info("Scheduler started")
        while True:
            try:
                now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
                for s in await self.db.due_sched(now):
                    await self._run_scheduled(s)
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("Scheduler iteration failed")
            await asyncio.sleep(20)

    async def _run_scheduled(self, s: dict) -> None:
        video = await self.db.get_video(s["video_id"])
        channel = await self.db.get_channel(s["channel_id"])
        if not video or not channel:
            await self.db.set_sched_status(s["id"], "failed", "Video or channel no longer exists")
            return
        await self.db.set_sched_status(s["id"], "done")  # claim first: prevents double runs
        results = await self.publish_core(video, [channel], s["created_by"] or 0, bool(s["force"]))
        r = results[0]
        if not r.ok:
            await self.db.set_sched_status(s["id"], "failed", r.error)
        text, markup = self.build_report(video, results)
        try:
            await self.bot.send_message(s["created_by"], "🕒 <b>Scheduled post executed</b>\n\n" + text,
                                        reply_markup=markup)
        except Exception:
            log.warning("Could not notify user %s about scheduled post", s["created_by"])
