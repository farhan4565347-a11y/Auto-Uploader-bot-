"""Progress card posted INSIDE the target channel.

The card is a display-only simulation (nothing is really encoded / re-uploaded), but every
number is generated per file so it looks real and changes for every video:
  * name       -> the forwarded video's file name
  * total size -> the real size of that file
  * speed      -> random per file, fluctuating on every update (smoothed)
  * took/left  -> calculated from the real clock and the current speed
"""
import asyncio
import random
import time
from typing import Optional

from aiogram import Bot
from aiogram.exceptions import (TelegramBadRequest, TelegramForbidden, TelegramNetworkError,
                                TelegramRetryAfter)

from services.telegram_service import PublishError
from utils.helpers import esc

# Setting "progress_speed" -> multiplier of the simulated duration (smaller = faster card).
SPEEDS = {"fast": 0.5, "normal": 1.0, "slow": 1.8}
LABEL = "Anime Name"          # change this text if you want another label
STAGES = (("Encoding", "Encoded"), ("Uploading", "Uploaded"))   # (status text, counter word)
TICK = 3.0                    # seconds between card edits (keeps Telegram flood limits safe)
MIN_DUR, MAX_DUR = 15.0, 120.0   # simulated seconds per stage, before the speed multiplier
SPEED_RANGE = (250 * 1024, 3 * 1048576)   # random per-file base speed (bytes/s)
DEFAULT_SIZE = 30 * 1024 * 1024


def bar(p: float, width: int = 12) -> str:
    filled = int(width * p / 100)
    return "■" * filled + "□" * (width - filled)


def _size(b: float) -> str:
    mb = b / 1048576
    return f"{mb / 1024:.2f} GB" if mb >= 1024 else f"{mb:.2f} MB"


def _speed(bps: float) -> str:
    return f"{bps / 1048576:.2f} MB/s" if bps >= 1048576 else f"{bps / 1024:.2f} KB/s"


def _dur(s: float) -> str:
    s = max(0, int(round(s)))
    m, sec = divmod(s, 60)
    return f"{m}m, {sec}s" if m else f"{sec}s"


def render(name: str, status: str, word: str, p: float, total: float, took: float, left: float,
           speed: float, done: int, files: int = 1) -> str:
    return (f"‣ <b>{LABEL} :</b> {esc(name)}\n\n"
            f"‣ <b>Status :</b> {status}\n"
            f"    <code>[{bar(p)}]</code> {p:.2f}%\n"
            f"   ‣ <b>Size :</b> {_size(total * p / 100)} out of ~ {_size(total)}\n"
            f"    ‣ <b>Speed :</b> {_speed(speed)}\n"
            f"    ‣ <b>Time Took :</b> {_dur(took)}\n"
            f"    ‣ <b>Time Left :</b> {_dur(left)}\n"
            f"‣ <b>File(s) {word} :</b> {done} / {files}")


class ProgressService:
    async def run_channel(self, bot: Bot, chat_id: int, name: str, size: Optional[int],
                          speed_mult: float, abort: asyncio.Event, done0: int = 0,
                          files: int = 1) -> tuple[bool, Optional[int]]:
        """Posts one progress message in the channel and keeps editing it.
        Returns (finished, progress_message_id). Raises PublishError if the bot cannot post."""
        total = float(size or DEFAULT_SIZE)
        mid: Optional[int] = None
        for idx, (status, word) in enumerate(STAGES):
            last_stage = idx == len(STAGES) - 1
            # random base speed for THIS file/stage -> how long the stage lasts
            base = random.uniform(*SPEED_RANGE)
            dur = min(max(total / base, MIN_DUR), MAX_DUR) * speed_mult
            s0 = last = time.monotonic()
            p, ema = 0.0, total / dur
            while True:
                now = time.monotonic()
                took = now - s0
                if p >= 100:
                    left, shown_speed = 0.0, ema
                else:
                    left = (100 - p) / 100 * total / max(ema, 1.0)
                    shown_speed = ema
                done = done0 + 1 if (last_stage and p >= 100) else done0
                text = render(name, status, word, p, total, took, left, shown_speed, done, files)
                if mid is None:
                    try:
                        mid = (await bot.send_message(chat_id, text)).message_id
                    except (TelegramBadRequest, TelegramForbidden) as e:
                        raise PublishError(str(e).replace("Telegram server says - ", "")[:200])
                    except TelegramNetworkError:
                        raise PublishError("Network error while posting progress")
                else:
                    await self._edit(bot, chat_id, mid, text)
                if p >= 100:
                    break
                try:
                    await asyncio.wait_for(abort.wait(), timeout=TICK)
                    return False, mid
                except asyncio.TimeoutError:
                    pass
                now = time.monotonic()
                dt = max(now - last, 0.001)
                last = now
                inc = min(100.0 * dt / dur * random.uniform(0.4, 1.6), 100 - p)
                p = min(100.0, p + inc)
                inst = total * inc / 100 / dt
                ema = 0.6 * ema + 0.4 * inst        # smooth but still changes every update
            if abort.is_set():
                return False, mid
            if not last_stage:
                await asyncio.sleep(1)
        return True, mid

    @staticmethod
    async def _edit(bot: Bot, chat_id: int, mid: int, text: str) -> None:
        try:
            await bot.edit_message_text(text, chat_id=chat_id, message_id=mid)
        except TelegramRetryAfter as e:
            await asyncio.sleep(e.retry_after)
        except (TelegramBadRequest, TelegramNetworkError):
            pass
