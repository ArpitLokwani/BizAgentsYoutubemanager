"""Lightweight, persistent Gynee analytics and account controls."""

import os
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DB_PATH = Path(os.getenv("GYNEE_ADMIN_DB_PATH", str(BASE_DIR / "data" / "gynee_admin.db")))
DB_PATH.parent.mkdir(parents=True, exist_ok=True)


def _connect():
    connection = sqlite3.connect(str(DB_PATH), timeout=30)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA busy_timeout = 30000")
    return connection


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def init_database():
    with _connect() as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS gynee_users (
                uid TEXT PRIMARY KEY,
                email TEXT NOT NULL DEFAULT '',
                name TEXT NOT NULL DEFAULT '',
                first_seen TEXT NOT NULL,
                last_seen TEXT NOT NULL,
                total_shorts INTEGER NOT NULL DEFAULT 0,
                disabled INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS gynee_visitors (
                visitor_id TEXT PRIMARY KEY,
                first_seen TEXT NOT NULL,
                last_seen TEXT NOT NULL,
                page_views INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS gynee_page_views (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                visitor_id TEXT NOT NULL,
                page TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS gynee_shorts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                job_id TEXT NOT NULL,
                uid TEXT NOT NULL,
                email TEXT NOT NULL DEFAULT '',
                name TEXT NOT NULL DEFAULT '',
                topic TEXT NOT NULL,
                duration INTEGER NOT NULL,
                visual_mode TEXT NOT NULL,
                video_url TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS gynee_activity (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                uid TEXT NOT NULL,
                action TEXT NOT NULL,
                detail TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS admin_login_attempts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ip_address TEXT NOT NULL,
                created_at REAL NOT NULL
            );
            CREATE INDEX IF NOT EXISTS gynee_shorts_created_idx ON gynee_shorts(created_at DESC);
            CREATE INDEX IF NOT EXISTS gynee_activity_created_idx ON gynee_activity(created_at DESC);
        """)


init_database()


def user_is_disabled(uid):
    with _connect() as db:
        row = db.execute("SELECT disabled FROM gynee_users WHERE uid = ?", (uid,)).fetchone()
    return bool(row and row["disabled"])


def record_user_seen(user):
    now = _now()
    with _connect() as db:
        db.execute("""
            INSERT INTO gynee_users(uid, email, name, first_seen, last_seen)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(uid) DO UPDATE SET
                email = excluded.email,
                name = excluded.name,
                last_seen = excluded.last_seen
        """, (user["uid"], user.get("email", ""), user.get("name", ""), now, now))


def record_page_view(visitor_id, page):
    now = _now()
    with _connect() as db:
        db.execute("""
            INSERT INTO gynee_visitors(visitor_id, first_seen, last_seen, page_views)
            VALUES (?, ?, ?, 1)
            ON CONFLICT(visitor_id) DO UPDATE SET
                last_seen = excluded.last_seen,
                page_views = gynee_visitors.page_views + 1
        """, (visitor_id, now, now))
        db.execute("INSERT INTO gynee_page_views(visitor_id, page, created_at) VALUES (?, ?, ?)",
                   (visitor_id, page, now))


def record_activity(user, action, detail=""):
    with _connect() as db:
        db.execute("INSERT INTO gynee_activity(uid, action, detail, created_at) VALUES (?, ?, ?, ?)",
                   (user["uid"], action[:80], detail[:300], _now()))


def record_short(user, result, request):
    now = _now()
    with _connect() as db:
        db.execute("""
            INSERT INTO gynee_shorts(job_id, uid, email, name, topic, duration, visual_mode, video_url, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (str(result.get("job_id", "")), user["uid"], user.get("email", ""), user.get("name", ""),
              request.topic.strip()[:300], request.duration, request.visual_mode,
              str(result.get("video_url", ""))[:500], now))
        db.execute("UPDATE gynee_users SET total_shorts = total_shorts + 1 WHERE uid = ?", (user["uid"],))
        db.execute("INSERT INTO gynee_activity(uid, action, detail, created_at) VALUES (?, ?, ?, ?)",
                   (user["uid"], "short_created", request.topic.strip()[:300], now))


def set_user_disabled(uid, disabled):
    with _connect() as db:
        updated = db.execute("UPDATE gynee_users SET disabled = ? WHERE uid = ?", (int(disabled), uid)).rowcount
    return updated > 0


def dashboard_data():
    with _connect() as db:
        visitor_count = db.execute("SELECT COUNT(*) AS n FROM gynee_visitors").fetchone()["n"]
        page_views = db.execute("SELECT COUNT(*) AS n FROM gynee_page_views").fetchone()["n"]
        short_count = db.execute("SELECT COUNT(*) AS n FROM gynee_shorts").fetchone()["n"]
        user_count = db.execute("SELECT COUNT(*) AS n FROM gynee_users").fetchone()["n"]
        users = [dict(row) for row in db.execute("""
            SELECT uid, email, name, first_seen, last_seen, total_shorts, disabled
            FROM gynee_users ORDER BY last_seen DESC LIMIT 500
        """)]
        shorts = [dict(row) for row in db.execute("""
            SELECT job_id, uid, email, name, topic, duration, visual_mode, video_url, created_at
            FROM gynee_shorts ORDER BY created_at DESC LIMIT 200
        """)]
        activity = [dict(row) for row in db.execute("""
            SELECT a.uid, COALESCE(u.email, '') AS email, COALESCE(u.name, '') AS name,
                   a.action, a.detail, a.created_at
            FROM gynee_activity a LEFT JOIN gynee_users u ON u.uid = a.uid
            ORDER BY a.created_at DESC LIMIT 200
        """)]
    return {"stats": {"visitors": visitor_count, "page_views": page_views,
                       "users": user_count, "shorts": short_count},
            "users": users, "shorts": shorts, "activity": activity}


def admin_login_limited(ip_address):
    with _connect() as db:
        cutoff = time.time() - 15 * 60
        db.execute("DELETE FROM admin_login_attempts WHERE created_at < ?", (cutoff,))
        count = db.execute(
            "SELECT COUNT(*) AS n FROM admin_login_attempts WHERE ip_address = ?",
            (ip_address,),
        ).fetchone()["n"]
    return count >= 10


def record_admin_login_failure(ip_address):
    with _connect() as db:
        db.execute("INSERT INTO admin_login_attempts(ip_address, created_at) VALUES (?, ?)",
                   (ip_address, time.time()))


def clear_admin_login_failures(ip_address):
    with _connect() as db:
        db.execute("DELETE FROM admin_login_attempts WHERE ip_address = ?", (ip_address,))

