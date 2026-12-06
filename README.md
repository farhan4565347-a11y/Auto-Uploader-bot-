# Telegram Multi-Channel Video Manager Bot

Python 3.11 · aiogram 3.x · SQLite · Render-ready.
Forward a video to the bot → choose channel(s) → edit caption → simulated progress bar → the video is published with `copyMessage` (no "Forwarded from" label).

## Features
- Inline admin panel — every button has a working callback
- Unlimited channels (verified: bot is admin + can post), default channel, rename/remove/check permissions
- Pending videos stored independently (no overwriting), caption manager with Telegram-HTML + templates (`{caption}`, `{filename}`)
- Publish now / multiple channels / schedule / cancel / retry failed / republish
- Duplicate-publication protection, retry on network errors and flood limits, real success/failure reporting
- Library of **bot-managed** videos (Telegram's Bot API cannot list old channel messages), search, delete record, remove channel post
- Roles: `owner`, `admin`, `editor` · activity logs · statistics
- Database backup to Telegram (auto every N hours + manual) and `/restore`

## 1. Create the bot
1. Open **@BotFather** → `/newbot` → copy the token.
2. Get your numeric user ID from **@userinfobot** (this is `OWNER_ID`).

## 2. Add the bot to channels
Channel → Administrators → Add Administrator → select your bot → enable **Post Messages** (and **Delete Messages** if you want "Remove channel post").
In the bot: *Add New Channel* → send `-100…` ID or `@username`.

## 3. GitHub
```bash
git init && git add . && git commit -m "Initial commit"
git branch -M main
git remote add origin https://github.com/<you>/telegram-video-manager.git
git push -u origin main
```
`.env` and `*.db` are git-ignored — never commit your token.

## 4. Deploy on Render (see chat guide for screenshots-free steps)
- New → **Web Service** → connect the GitHub repo
- Runtime `Python 3`, Build: `pip install -r requirements.txt`, Start: `python bot.py`
- Environment: `BOT_TOKEN`, `OWNER_ID`, `PYTHON_VERSION=3.11.9`, optional `TIMEZONE`
- **Data persistence:** free Render disks are wiped on every restart/redeploy.
  - Free plan: keep `BACKUP_HOURS=6` — the bot sends `bot_backup_*.db` to you; after a redeploy send that file back to the bot with caption `/restore`.
  - Paid plan: add a Disk (mount `/var/data`) and set `DB_PATH=/var/data/bot.db`.
- Free plan sleeps after 15 min without HTTP traffic: the bot pings itself via `RENDER_EXTERNAL_URL`; for extra safety add the URL + `/health` to UptimeRobot (5-min interval).

## 5. Run locally
```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env   # fill BOT_TOKEN and OWNER_ID
python bot.py
```

## 6. VPS (systemd)
```ini
# /etc/systemd/system/videobot.service
[Unit]
Description=Telegram Video Manager
After=network.target
[Service]
WorkingDirectory=/opt/telegram-video-manager
EnvironmentFile=/opt/telegram-video-manager/.env
ExecStart=/opt/telegram-video-manager/.venv/bin/python bot.py
Restart=always
[Install]
WantedBy=multi-user.target
```
`sudo systemctl enable --now videobot` · logs: `journalctl -u videobot -f`

## Troubleshooting
| Problem | Fix |
|---|---|
| "BOT_TOKEN is missing" | Set env vars (Render → Environment) |
| "Channel not found" when adding | Add bot as admin first; use `-100…` ID |
| "lacks Post Messages" | Enable the permission in channel admin settings |
| `terminated by other getUpdates request` | Two instances running (old deploy / local run). Stop the other one |
| Publishing fails "can't be copied" | The original message was deleted — the bot falls back to file_id automatically |
| Data lost after redeploy | Use Disk + `DB_PATH`, or `/restore` the latest backup |
| Bot silent | You are not in the admins table — check `OWNER_ID` |

## Notes
- Progress bars are **simulated** by design; nothing is downloaded or re-uploaded.
- The source message must stay in your private chat with the bot for `copyMessage` (otherwise the file_id fallback is used).

## Progress card in the channel
When you press **Publish Now**, the bot posts a progress card **inside each selected channel** (Anime Name / Status / bar / Size / Speed / Time Took / Time Left / File(s) Uploaded) and keeps editing it. At 100% the card is deleted and the video is copied to the channel with `copyMessage` (no "Forwarded from"). Give the bot the **Delete Messages** admin right so it can remove the card; without it the card is edited to "Upload complete". The numbers are a display simulation (only the total size is the real file size). Change the label text in `services/progress_service.py` (`LABEL`).
