"""Import a frozen Gynee SQLite backup into Firestore without replacing records."""

import argparse
import os
import sqlite3
from collections import Counter
from contextlib import closing
from pathlib import Path

from google.api_core.exceptions import AlreadyExists

from services.admin_service import collection


TABLES = {
    "users": "uid", "payments": "payment_id", "payment_intents": "intent_id",
    "visitors": "visitor_id", "page_views": "id", "activity": "id", "shorts": "id",
}


def migrate(path, apply=False):
    counts = Counter()
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "gynee_users" not in tables or db.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise ValueError("Expected a valid Gynee admin SQLite backup.")
        for name, key in TABLES.items():
            if "gynee_" + name not in tables:
                continue
            for row in db.execute(f"SELECT * FROM gynee_{name}"):
                data = dict(row)
                doc_id = str(data[key]) if key != "id" else f"sqlite-{data.pop('id')}"
                if name in ("users", "payment_intents"):
                    data["email"] = (data.get("email") or "").lower()
                if name == "users":
                    data["plan_shorts_used"] = 0
                    if "gynee_shorts" in tables and data.get("plan_started_at"):
                        data["plan_shorts_used"] = db.execute(
                            "SELECT COUNT(*) FROM gynee_shorts WHERE uid=? AND created_at>=? AND created_at<?",
                            (data["uid"], data["plan_started_at"], data.get("plan_expires_at")),
                        ).fetchone()[0]
                counts[name] += 1
                if apply:
                    ref = collection(name).document(doc_id)
                    try:
                        ref.create(data)
                        counts["created"] += 1
                    except AlreadyExists:
                        if ref.get().to_dict() != data:
                            counts["conflicts"] += 1
                            print(f"Newer or different record left unchanged: {name}/{doc_id}")
                        else:
                            counts["unchanged"] += 1
    return counts


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("backup", type=Path)
    parser.add_argument("--apply", action="store_true", help="Write missing documents to Firestore")
    args = parser.parse_args()
    if args.apply and not os.getenv("FIREBASE_PROJECT_ID"):
        parser.error("Set FIREBASE_PROJECT_ID explicitly before importing.")
    result = migrate(args.backup, args.apply)
    print("Import" if args.apply else "Dry run", dict(result))
    if result["conflicts"]:
        raise SystemExit(1)
