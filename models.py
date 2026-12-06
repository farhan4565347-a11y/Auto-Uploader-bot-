"""SQLite schema. All tables use unique IDs and proper foreign keys."""

SCHEMA = """
CREATE TABLE IF NOT EXISTS admins (
    user_id   INTEGER PRIMARY KEY,
    role      TEXT NOT NULL CHECK (role IN ('owner','admin','editor')),
    added_by  INTEGER,
    added_at  TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS channels (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id    INTEGER NOT NULL UNIQUE,
    name       TEXT NOT NULL,
    username   TEXT,
    is_default INTEGER NOT NULL DEFAULT 0,
    added_by   INTEGER REFERENCES admins(user_id) ON DELETE SET NULL,
    added_at   TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS videos (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    uploader_id      INTEGER,
    src_chat_id      INTEGER NOT NULL,
    src_message_id   INTEGER NOT NULL,
    kind             TEXT NOT NULL CHECK (kind IN ('video','document')),
    file_id          TEXT NOT NULL,
    file_unique_id   TEXT,
    file_name        TEXT,
    file_size        INTEGER,
    duration         INTEGER,
    caption          TEXT,
    original_caption TEXT,
    targets          TEXT NOT NULL DEFAULT '',
    status           TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','managed')),
    created_at       TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS publications (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    video_id        INTEGER NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
    channel_id      INTEGER NOT NULL REFERENCES channels(id) ON DELETE CASCADE,
    dest_message_id INTEGER,
    status          TEXT NOT NULL CHECK (status IN ('success','failed','deleted')),
    error           TEXT,
    published_by    INTEGER,
    created_at      TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS caption_templates (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT NOT NULL UNIQUE,
    text       TEXT NOT NULL,
    is_default INTEGER NOT NULL DEFAULT 0,
    created_by INTEGER,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS scheduled_posts (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    video_id   INTEGER NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
    channel_id INTEGER NOT NULL REFERENCES channels(id) ON DELETE CASCADE,
    run_at     TEXT NOT NULL,
    force      INTEGER NOT NULL DEFAULT 0,
    status     TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','done','failed','cancelled')),
    error      TEXT,
    created_by INTEGER,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS bot_settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS activity_logs (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER,
    action     TEXT NOT NULL,
    details    TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_pub_video ON publications(video_id);
CREATE INDEX IF NOT EXISTS idx_sched_due ON scheduled_posts(status, run_at);
"""

DEFAULT_SETTINGS = {
    "progress_speed": "normal",          # fast | normal | slow
    "auto_default_caption": "0",
    "protect_content": "0",
    "disable_notification": "0",
    "received_total": "0",
}
