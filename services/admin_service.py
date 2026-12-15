"""Lightweight, persistent Gynee analytics and account controls."""

import logging
import os
import sqlite3
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from services.razorpay_service import PLANS

BASE_DIR = Path(__file__).resolve().parent.parent
volume = os.getenv("RAILWAY_VOLUME_MOUNT_PATH")
data_dir = Path(volume) if volume else BASE_DIR / "data"
DB_PATH = Path(os.getenv("GYNEE_ADMIN_DB_PATH") or data_dir / "gynee_admin.db").resolve()
if os.getenv("RAILWAY_PROJECT_ID") and (not volume or Path(volume).resolve() not in DB_PATH.parents):
    logging.getLogger(__name__).warning(
        "Admin SQLite storage is outside a Railway volume. Records may be lost on redeploy."
    )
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
                disabled INTEGER NOT NULL DEFAULT 0,
                plan_name TEXT NOT NULL DEFAULT 'free',
                plan_started_at TEXT,
                plan_expires_at TEXT,
                plan_monthly_limit INTEGER NOT NULL DEFAULT 0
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
            CREATE TABLE IF NOT EXISTS gynee_payments (
                payment_id TEXT PRIMARY KEY,
                uid TEXT NOT NULL DEFAULT '',
                email TEXT NOT NULL DEFAULT '',
                plan_name TEXT NOT NULL DEFAULT '',
                amount INTEGER NOT NULL DEFAULT 0,
                currency TEXT NOT NULL DEFAULT 'INR',
                status TEXT NOT NULL,
                page_id TEXT NOT NULL DEFAULT '',
                captured_at TEXT NOT NULL,
                expires_at TEXT NOT NULL DEFAULT ''
            );
            CREATE TABLE IF NOT EXISTS gynee_payment_intents (
                intent_id TEXT PRIMARY KEY,
                uid TEXT NOT NULL,
                email TEXT NOT NULL DEFAULT '',
                plan_name TEXT NOT NULL,
                amount INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                payment_id TEXT NOT NULL DEFAULT ''
            );
            CREATE TABLE IF NOT EXISTS gynee_short_reservations (
                reservation_id TEXT PRIMARY KEY,
                uid TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS gynee_shorts_uid_created_idx ON gynee_shorts(uid, created_at);
            CREATE INDEX IF NOT EXISTS gynee_shorts_created_idx ON gynee_shorts(created_at DESC);
            CREATE INDEX IF NOT EXISTS gynee_activity_created_idx ON gynee_activity(created_at DESC);
        """)
        if "is_free" not in {row[1] for row in db.execute("PRAGMA table_info(gynee_shorts)")}:
            db.execute("ALTER TABLE gynee_shorts ADD COLUMN is_free INTEGER NOT NULL DEFAULT 0")
        columns = {row[1] for row in db.execute("PRAGMA table_info(gynee_users)")}
        migrations = {
            "plan_name": "TEXT NOT NULL DEFAULT 'free'",
            "plan_started_at": "TEXT",
            "plan_expires_at": "TEXT",
            "plan_monthly_limit": "INTEGER NOT NULL DEFAULT 0",
        }
        for column, definition in migrations.items():
            if column not in columns:
                db.execute(f"ALTER TABLE gynee_users ADD COLUMN {column} {definition}")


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


def record_short(user, result, request, reservation_id):
    return record_short_for_user(
        user["uid"], result, request.topic, request.duration, request.visual_mode, reservation_id
    )


def account_plan_label(uid):
    now = _now()
    with _connect() as db:
        row = db.execute("""
            SELECT plan_name FROM gynee_users
            WHERE uid = ? AND plan_started_at <= ? AND plan_expires_at > ?
        """, (uid, now, now)).fetchone()
    if not row or not row["plan_name"]:
        return "Free"
    plan = row["plan_name"].lower()
    return "Starter" if plan == "standard" else plan.capitalize()


class SubscriptionRequired(ValueError):
    pass


def _has_created_video(db, uid):
    return bool(db.execute("""
        SELECT 1 FROM gynee_users WHERE uid = ? AND
        (total_shorts > 0 OR EXISTS (SELECT 1 FROM gynee_shorts WHERE uid = ?))
    """, (uid, uid)).fetchone())


def free_video_available(uid):
    with _connect() as db:
        return not _has_created_video(db, uid)


def _check_slot(db, uid, now):
    user = db.execute("SELECT * FROM gynee_users WHERE uid = ?", (uid,)).fetchone()
    if not user or user["disabled"]:
        raise ValueError("This Gynee account is not enabled.")
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat(timespec="seconds")
    reserved = db.execute("""
        SELECT COUNT(*) FROM gynee_short_reservations WHERE uid = ? AND created_at >= ?
    """, (uid, cutoff)).fetchone()[0]
    if not (user["plan_started_at"] and user["plan_started_at"] <= now < (user["plan_expires_at"] or "")):
        if _has_created_video(db, uid):
            raise SubscriptionRequired("You've created your first video. Choose a subscription to create more.")
        if reserved:
            raise ValueError("Your first video is already being created. Please wait for it to finish.")
        return True

    limit = int(user["plan_monthly_limit"] or 0)
    used = db.execute("""
        SELECT COUNT(*) FROM gynee_shorts
        WHERE uid = ? AND is_free = 0 AND created_at >= ? AND created_at < ?
    """, (uid, user["plan_started_at"], user["plan_expires_at"])).fetchone()[0]
    if used + reserved >= limit:
        raise ValueError(f"Your plan includes {limit} Shorts per billing period. Upgrade or renew to create more.")
    return False


def check_short_slot(uid):
    # This preview does not claim a slot. Generation checks again under a write lock.
    with _connect() as db:
        _check_slot(db, uid, _now())


def reserve_short_slot(uid):
    with _connect() as db:
        db.execute("BEGIN IMMEDIATE")
        now = _now()
        is_free = _check_slot(db, uid, now)
        cutoff = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat(timespec="seconds")
        db.execute("DELETE FROM gynee_short_reservations WHERE created_at < ?", (cutoff,))
        reservation_id = ("free-" if is_free else "") + uuid.uuid4().hex
        db.execute("INSERT INTO gynee_short_reservations(reservation_id, uid, created_at) VALUES (?, ?, ?)",
                   (reservation_id, uid, now))
    return reservation_id


def release_short_slot(reservation_id):
    if not reservation_id:
        return
    with _connect() as db:
        db.execute("DELETE FROM gynee_short_reservations WHERE reservation_id = ?", (reservation_id,))


def record_short_for_user(uid, result, topic, duration, visual_mode, reservation_id):
    now = _now()
    with _connect() as db:
        db.execute("BEGIN IMMEDIATE")
        user = db.execute("SELECT email, name FROM gynee_users WHERE uid = ?", (uid,)).fetchone()
        if not user:
            raise ValueError("Gynee user account was not found while saving the Short.")
        if not reservation_id or not db.execute(
            "DELETE FROM gynee_short_reservations WHERE reservation_id = ? AND uid = ?", (reservation_id, uid)
        ).rowcount:
            raise ValueError("This video reservation is no longer valid.")
        is_free = reservation_id.startswith("free-")
        if is_free and _has_created_video(db, uid):
            raise SubscriptionRequired("Choose a subscription to create more videos.")
        db.execute("""
            INSERT INTO gynee_shorts(job_id, uid, email, name, topic, duration, visual_mode, video_url, created_at, is_free)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (str(result.get("job_id", "")), uid, user["email"], user["name"],
              topic.strip()[:300], duration, visual_mode,
              str(result.get("video_url", ""))[:500], now, is_free))
        db.execute("UPDATE gynee_users SET total_shorts = total_shorts + 1 WHERE uid = ?", (uid,))
        db.execute("INSERT INTO gynee_activity(uid, action, detail, created_at) VALUES (?, ?, ?, ?)",
                   (uid, "short_created", topic.strip()[:300], now))
    return is_free


RAZORPAY_PLAN_PAGES = {
    "basic": ("basic", PLANS["basic"]["amount"], 15),
    os.getenv("RAZORPAY_STARTER_PAGE_ID", "pl_UBsNEWJJvZex76"): ("standard", PLANS["starter"]["amount"], 30),
    os.getenv("RAZORPAY_PROFESSIONAL_PAGE_ID", "pl_UBtiGCCHKv3zGM"): ("professional", PLANS["professional"]["amount"], 60),
    # Recognize outstanding full-price links without advertising those prices.
    "legacy:basic:19900": ("basic", 19900, 15),
    "legacy:starter:49900": ("standard", 49900, 30),
}


def supported_plan_catalog():
    catalog = {}
    for plan_name, amount, short_limit in RAZORPAY_PLAN_PAGES.values():
        public_name = "starter" if plan_name == "standard" else plan_name
        catalog.setdefault(public_name, {"price_inr": amount // 100, "shorts_per_month": short_limit})
    return catalog


def create_payment_intent(uid, email, requested_plan):
    plan_aliases = {
        "basic": "basic", "starter": "standard", "standard": "standard", "professional": "professional"
    }
    plan_name = plan_aliases.get(str(requested_plan or "").lower())
    if not plan_name:
        raise ValueError("Choose a valid Basic, Starter or Professional plan.")
    plan = next((value for value in RAZORPAY_PLAN_PAGES.values() if value[0] == plan_name), None)
    if not plan:
        raise ValueError("The selected plan is not configured.")
    now_dt = datetime.now(timezone.utc)
    now = now_dt.isoformat(timespec="seconds")
    intent_id = uuid.uuid4().hex
    expires_at = (now_dt + timedelta(hours=3)).isoformat(timespec="seconds")
    with _connect() as db:
        db.execute("UPDATE gynee_payment_intents SET status = 'expired' WHERE status = 'pending' AND expires_at <= ?", (now,))
        db.execute("""
            INSERT INTO gynee_payment_intents(intent_id, uid, email, plan_name, amount, status, created_at, expires_at)
            VALUES (?, ?, ?, ?, ?, 'pending', ?, ?)
        """, (intent_id, uid, str(email or "").strip().lower(), plan_name, plan[1], now, expires_at))
    return intent_id


def user_can_claim_payment(uid, payment_id, amount, payment_email=""):
    now = _now()
    with _connect() as db:
        payment = db.execute("SELECT uid, status FROM gynee_payments WHERE payment_id = ?", (payment_id,)).fetchone()
        if payment and payment["status"] == "captured":
            return payment["uid"] == uid
        has_intent = db.execute("""
            SELECT 1 FROM gynee_payment_intents
            WHERE uid = ? AND amount = ? AND status = 'pending' AND expires_at > ? LIMIT 1
        """, (uid, amount, now)).fetchone() is not None
        if has_intent:
            return True
        if payment_email:
            user = db.execute("SELECT email FROM gynee_users WHERE uid = ?", (uid,)).fetchone()
            return bool(user and str(user["email"] or "").strip().lower() == payment_email.strip().lower())
        return False


def record_captured_payment(payment, page_id, user_uid="", plan_hint=""):
    payment_id = str(payment.get("id") or "").strip()
    email = str(payment.get("email") or "").strip().lower()
    amount = int(payment.get("amount") or 0)
    currency = str(payment.get("currency") or "").upper()
    captured_at = _now()
    plan_aliases = {"basic": "basic", "starter": "standard", "standard": "standard", "professional": "professional"}
    normalized_hint = plan_aliases.get(str(plan_hint or "").strip().lower(), "")
    configured = RAZORPAY_PLAN_PAGES.get(str(page_id or ""))
    status = "captured_unmatched"
    matched_uid = ""
    expires_at = ""

    if not payment_id:
        raise ValueError("Captured Razorpay payment has no payment ID.")
    intent = None
    user = None
    with _connect() as db:
        if user_uid:
            user = db.execute("SELECT uid, email FROM gynee_users WHERE uid = ?", (user_uid,)).fetchone()
            if user:
                intent = db.execute("""
                    SELECT intent_id, uid, email, plan_name FROM gynee_payment_intents
                    WHERE uid = ? AND status = 'pending' AND amount = ? AND expires_at > ?
                    ORDER BY created_at DESC LIMIT 1
                """, (user_uid, amount, captured_at)).fetchone()
        if not user and email:
            intent = db.execute("""
                SELECT intent_id, uid, email, plan_name FROM gynee_payment_intents
                WHERE status = 'pending' AND amount = ? AND lower(email) = ? AND expires_at > ?
                ORDER BY created_at DESC LIMIT 1
            """, (amount, email, captured_at)).fetchone()
            if intent:
                user = db.execute("SELECT uid, email FROM gynee_users WHERE uid = ?", (intent["uid"],)).fetchone()
        if not user and email:
            user = db.execute("SELECT uid, email FROM gynee_users WHERE lower(email) = ? LIMIT 1", (email,)).fetchone()
        if not user:
            intents = db.execute("""
                SELECT intent_id, uid, email, plan_name FROM gynee_payment_intents
                WHERE status = 'pending' AND amount = ? AND expires_at > ?
                ORDER BY created_at DESC LIMIT 2
            """, (amount, captured_at)).fetchall()
            if len(intents) == 1:
                intent = intents[0]
                user = db.execute("SELECT uid, email FROM gynee_users WHERE uid = ?", (intent["uid"],)).fetchone()

    if not normalized_hint and intent:
        normalized_hint = plan_aliases.get(str(intent["plan_name"] or "").lower(), "")
    if normalized_hint:
        hinted = next((plan for plan in RAZORPAY_PLAN_PAGES.values()
                       if plan[0] == normalized_hint and plan[1] == amount), None)
        if hinted:
            configured = hinted
        elif not configured:
            configured = next((plan for plan in RAZORPAY_PLAN_PAGES.values()
                               if plan[0] == normalized_hint), None)
    if configured and configured[1] != amount:
        # Older links can carry the same page ID with a previous price.
        page_plan = configured[0]
        configured = next((plan for plan in RAZORPAY_PLAN_PAGES.values()
                           if plan[0] == page_plan and plan[1] == amount), configured)
    if not configured and currency == "INR":
        matching = [plan for plan in RAZORPAY_PLAN_PAGES.values() if plan[1] == amount]
        configured = matching[0] if len({plan[0] for plan in matching}) == 1 and matching else None
    plan_name, expected_amount, plan_limit = configured if configured else ("", 0, 0)

    if not configured:
        status = "ambiguous_plan" if currency == "INR" and any(plan[1] == amount for plan in RAZORPAY_PLAN_PAGES.values()) else "unrecognized_page"
    elif currency != "INR" or amount != expected_amount:
        status = "amount_mismatch"
    else:
        with _connect() as db:
            if user:
                matched_uid = user["uid"]
                status = "captured"
                expires_at = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat(timespec="seconds")
            else:
                status = "user_not_found"

    with _connect() as db:
        existing = db.execute("SELECT status FROM gynee_payments WHERE payment_id = ?", (payment_id,)).fetchone()
        if existing and existing["status"] == "captured":
            return {"duplicate": True, "status": "captured", "plan": plan_name}
        db.execute("""
            INSERT INTO gynee_payments(payment_id, uid, email, plan_name, amount, currency, status, page_id, captured_at, expires_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(payment_id) DO UPDATE SET
                uid = excluded.uid, email = excluded.email, plan_name = excluded.plan_name,
                amount = excluded.amount, currency = excluded.currency, status = excluded.status,
                page_id = excluded.page_id, captured_at = excluded.captured_at, expires_at = excluded.expires_at
        """, (payment_id, matched_uid, email, plan_name, amount, currency, status, str(page_id or ""), captured_at, expires_at))
        if status == "captured":
            db.execute("""
                UPDATE gynee_users
                SET plan_name = ?, plan_started_at = ?, plan_expires_at = ?, plan_monthly_limit = ?
                WHERE uid = ?
            """, (plan_name, captured_at, expires_at, plan_limit, matched_uid))
            db.execute("INSERT INTO gynee_activity(uid, action, detail, created_at) VALUES (?, ?, ?, ?)",
                       (matched_uid, "payment_captured", f"{plan_name} · ₹{amount // 100}", captured_at))
            if intent:
                db.execute("UPDATE gynee_payment_intents SET status = 'captured', payment_id = ? WHERE intent_id = ?",
                           (payment_id, intent["intent_id"]))
    return {"duplicate": False, "status": status, "plan": plan_name, "uid": matched_uid}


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
            SELECT u.uid, u.email, u.name, u.first_seen, u.last_seen, u.total_shorts, u.disabled,
                   u.plan_name, u.plan_started_at, u.plan_expires_at, u.plan_monthly_limit,
                   (SELECT COUNT(*) FROM gynee_shorts s WHERE s.uid = u.uid AND s.is_free = 0
                    AND u.plan_started_at IS NOT NULL AND s.created_at >= u.plan_started_at
                    AND s.created_at < COALESCE(u.plan_expires_at, '')) AS plan_shorts_used
            FROM gynee_users u ORDER BY u.last_seen DESC LIMIT 500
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
        payments = [dict(row) for row in db.execute("""
            SELECT p.payment_id, p.uid,
                   COALESCE(NULLIF(p.email, ''), u.email,
                            CASE WHEN p.uid != '' THEN 'Gynee account' ELSE '' END) AS email,
                   p.plan_name, p.amount, p.currency, p.status, p.page_id, p.captured_at, p.expires_at
            FROM gynee_payments p
            LEFT JOIN gynee_users u ON u.uid = p.uid
            ORDER BY p.captured_at DESC LIMIT 200
        """)]
    return {"stats": {"visitors": visitor_count, "page_views": page_views,
                       "users": user_count, "shorts": short_count},
            "users": users, "shorts": shorts, "activity": activity, "payments": payments}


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
