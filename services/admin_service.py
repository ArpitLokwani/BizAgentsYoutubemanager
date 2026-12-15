"""Server-owned Gynee accounts, billing and analytics in Cloud Firestore."""

import hashlib
import json
import os
import time
import uuid
from datetime import datetime, timedelta, timezone
from functools import lru_cache

from google.api_core.exceptions import AlreadyExists, NotFound
from google.cloud import firestore
from google.cloud.firestore_v1.base_query import FieldFilter
from google.oauth2 import service_account


@lru_cache(maxsize=1)
def _client():
    project = os.getenv("FIREBASE_PROJECT_ID", "brandlinker-8fadd")
    secret = os.getenv("FIREBASE_SERVICE_ACCOUNT_JSON")
    credentials = None
    if secret and not os.getenv("FIRESTORE_EMULATOR_HOST"):
        credentials = service_account.Credentials.from_service_account_info(json.loads(secret))
    return firestore.Client(project=project, credentials=credentials)


def collection(name):
    return _client().collection("gyneeAdmin").document("v1").collection(name)


def verify_admin_storage():
    # Fail startup before serving traffic if the deployment lacks Firestore access.
    collection("users").limit(1).get(timeout=10)


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _by(field, value, name, transaction=None):
    query = collection(name).where(filter=FieldFilter(field, "==", value))
    return [doc.to_dict() for doc in query.stream(transaction=transaction)]


def _user(uid):
    if not uid or "/" in uid:
        raise ValueError("Invalid account identifier.")
    return collection("users").document(uid)


def user_is_disabled(uid):
    return bool((_user(uid).get().to_dict() or {}).get("disabled"))


def record_user_seen(user):
    now = _now()
    uid = user["uid"]
    ref = _user(uid)
    fields = dict(uid=uid, email=(user.get("email") or "").lower(),
                  name=user.get("name") or "", last_seen=now)
    try:
        ref.update(fields)
    except NotFound:
        try:
            ref.create(dict(fields, first_seen=now, total_shorts=0, disabled=False,
                            plan_name="free", plan_monthly_limit=0, plan_shorts_used=0))
        except AlreadyExists:
            ref.update(fields)


def record_page_view(visitor_id, page):
    now = _now()
    visitor = collection("visitors").document(visitor_id)

    @firestore.transactional
    def visit(tx):
        existing = visitor.get(transaction=tx).to_dict() or {}
        tx.set(visitor, dict(visitor_id=visitor_id, first_seen=existing.get("first_seen", now),
                             last_seen=now, page_views=firestore.Increment(1)), merge=True)
        tx.create(collection("page_views").document(), dict(visitor_id=visitor_id, page=page, created_at=now))

    visit(_client().transaction())


def record_activity(user, action, detail=""):
    collection("activity").document().create(dict(uid=user["uid"], action=action[:80],
                                                  detail=detail[:300], created_at=_now()))


def record_short(user, result, request, reservation_id=None):
    return record_short_for_user(
        user["uid"], result, request.topic, request.duration, request.visual_mode, reservation_id
    )


def account_plan_label(uid):
    user = _user(uid).get().to_dict() or {}
    if not user.get("plan_started_at") or not user["plan_started_at"] <= _now() < (user.get("plan_expires_at") or ""):
        return "Free"
    plan = (user.get("plan_name") or "free").lower()
    return "Starter" if plan == "standard" else plan.capitalize()


def reserve_short_slot(uid):
    ref = _user(uid)
    reservation = collection("reservations").document()

    @firestore.transactional
    def reserve(tx):
        user = ref.get(transaction=tx).to_dict()
        if not user or user.get("disabled"):
            raise ValueError("This Gynee account is not enabled.")
        now = _now()
        if not user.get("plan_started_at") or not user["plan_started_at"] <= now < (user.get("plan_expires_at") or ""):
            raise ValueError("Choose an active Basic, Starter or Professional plan to create Shorts.")
        limit = int(user.get("plan_monthly_limit") or 0)
        cutoff = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat(timespec="seconds")
        pending = {key: date for key, date in user.get("reservations", {}).items() if date >= cutoff}
        if user.get("plan_shorts_used", 0) + len(pending) >= limit:
            raise ValueError(f"Your plan includes {limit} Shorts per billing period. Upgrade or renew to create more.")
        pending[reservation.id] = now
        tx.update(ref, {"reservations": pending})
        tx.create(reservation, dict(uid=uid, created_at=now))

    reserve(_client().transaction())
    return reservation.id


def release_short_slot(reservation_id):
    if not reservation_id:
        return
    ref = collection("reservations").document(reservation_id)

    @firestore.transactional
    def release(tx):
        reservation = ref.get(transaction=tx).to_dict()
        if reservation:
            tx.update(_user(reservation["uid"]), {f"reservations.{reservation_id}": firestore.DELETE_FIELD})
            tx.delete(ref)

    release(_client().transaction())


def record_short_for_user(uid, result, topic, duration, visual_mode, reservation_id=None):
    ref = _user(uid)
    short = collection("shorts").document(reservation_id or uuid.uuid4().hex)

    @firestore.transactional
    def save(tx):
        user = ref.get(transaction=tx).to_dict()
        if not user:
            raise ValueError("Gynee user account was not found while saving the Short.")
        if reservation_id and short.get(transaction=tx).exists:
            return
        now = _now()
        changes = {"total_shorts": firestore.Increment(1)}
        if user.get("plan_started_at") and user["plan_started_at"] <= now < (user.get("plan_expires_at") or ""):
            changes["plan_shorts_used"] = firestore.Increment(1)
        if reservation_id and reservation_id in user.get("reservations", {}):
            changes[f"reservations.{reservation_id}"] = firestore.DELETE_FIELD
            tx.delete(collection("reservations").document(reservation_id))
        tx.update(ref, changes)
        tx.create(short, dict(job_id=str(result.get("job_id", "")), uid=uid, email=user["email"],
                              name=user["name"], topic=topic.strip()[:300], duration=duration,
                              visual_mode=visual_mode, video_url=str(result.get("video_url", ""))[:500],
                              created_at=now))
        tx.create(collection("activity").document(), dict(uid=uid, action="short_created",
                                                         detail=topic.strip()[:300], created_at=now))

    save(_client().transaction())


RAZORPAY_PLAN_PAGES = {
    os.getenv("RAZORPAY_STARTER_PAGE_ID", "pl_UBsNEWJJvZex76"): ("standard", 49900, 30),
    os.getenv("RAZORPAY_PROFESSIONAL_PAGE_ID", "pl_UBtiGCCHKv3zGM"): ("professional", 99900, 60),
    "amount:19900": ("basic", 19900, 15),
    "legacy:basic:100": ("basic", 100, 15),
    "legacy:starter:100": ("standard", 100, 30),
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
    collection("payment_intents").document(intent_id).create(dict(
        intent_id=intent_id, uid=uid, email=str(email or "").strip().lower(),
        plan_name=plan_name, amount=plan[1], status="pending", created_at=now, expires_at=expires_at))
    return intent_id


def _pending(field, value, amount, tx=None):
    now = _now()
    return sorted((row for row in _by(field, value, "payment_intents", tx)
                   if row["status"] == "pending" and row["amount"] == amount and row["expires_at"] > now),
                  key=lambda row: row["created_at"], reverse=True)


def user_can_claim_payment(uid, payment_id, amount, payment_email=""):
    if not payment_id or "/" in payment_id:
        return False
    payment = collection("payments").document(payment_id).get().to_dict()
    if payment and payment["status"] == "captured":
        return payment["uid"] == uid
    if _pending("uid", uid, amount):
        return True
    user = _user(uid).get().to_dict() or {}
    return bool(payment_email and user.get("email", "").lower() == payment_email.strip().lower())


def record_captured_payment(payment, page_id, user_uid="", plan_hint=""):
    return _capture(_client().transaction(), payment, page_id, user_uid, plan_hint)


@firestore.transactional
def _capture(tx, payment, page_id, user_uid, plan_hint):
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

    if not payment_id or "/" in payment_id:
        raise ValueError("Captured Razorpay payment has no payment ID.")
    intent = None
    ref = collection("payments").document(payment_id)
    existing = ref.get(transaction=tx).to_dict()
    if existing and existing["status"] == "captured":
        return {"duplicate": True, "status": "captured", "plan": existing["plan_name"], "uid": existing["uid"]}
    user = _user(user_uid).get(transaction=tx).to_dict() if user_uid else None
    if user:
        intent = next(iter(_pending("uid", user_uid, amount, tx)), None)
    elif email:
        intent = next(iter(_pending("email", email, amount, tx)), None)
        if intent:
            user = _user(intent["uid"]).get(transaction=tx).to_dict()
        if not user:
            user = next(iter(_by("email", email, "users", tx)), None)
    if not user:
        intents = _pending("amount", amount, amount, tx)
        if len(intents) == 1:
            intent = intents[0]
            user = _user(intent["uid"]).get(transaction=tx).to_dict()

    if not normalized_hint and intent:
        normalized_hint = plan_aliases.get(str(intent["plan_name"] or "").lower(), "")
    if normalized_hint:
        hinted = next((plan for plan in RAZORPAY_PLAN_PAGES.values()
                       if plan[0] == normalized_hint and plan[1] == amount), None)
        if hinted:
            configured = hinted
    if not configured and currency == "INR":
        matching = [plan for plan in RAZORPAY_PLAN_PAGES.values() if plan[1] == amount]
        configured = matching[0] if len({plan[0] for plan in matching}) == 1 and matching else None
    plan_name, expected_amount, plan_limit = configured if configured else ("", 0, 0)

    if not configured:
        status = "ambiguous_plan" if currency == "INR" and any(plan[1] == amount for plan in RAZORPAY_PLAN_PAGES.values()) else "unrecognized_page"
    elif currency != "INR" or amount != expected_amount:
        status = "amount_mismatch"
    elif user:
        matched_uid = user["uid"]
        status = "captured"
        expires_at = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat(timespec="seconds")
        tx.update(_user(matched_uid), dict(plan_name=plan_name, plan_started_at=captured_at,
                                           plan_expires_at=expires_at, plan_monthly_limit=plan_limit,
                                           plan_shorts_used=0))
        tx.create(collection("activity").document(), dict(uid=matched_uid, action="payment_captured",
                  detail=f"{plan_name} · ₹{amount // 100}", created_at=captured_at))
        if intent and intent["uid"] == matched_uid:
            tx.update(collection("payment_intents").document(intent["intent_id"]),
                      dict(status="captured", payment_id=payment_id))
    else:
        status = "user_not_found"
    tx.set(ref, dict(payment_id=payment_id, uid=matched_uid, email=email, plan_name=plan_name,
                     amount=amount, currency=currency, status=status, page_id=str(page_id or ""),
                     captured_at=captured_at, expires_at=expires_at))
    return {"duplicate": False, "status": status, "plan": plan_name, "uid": matched_uid}


def set_user_disabled(uid, disabled):
    try:
        _user(uid).update({"disabled": bool(disabled)})
        return True
    except NotFound:
        return False


def dashboard_data():
    def recent(name, field="created_at", limit=200):
        query = collection(name).order_by(field, direction=firestore.Query.DESCENDING).limit(limit)
        return [doc.to_dict() for doc in query.stream()]

    stats = {name: int(collection(name).count().get()[0][0].value)
             for name in ("visitors", "page_views", "users", "shorts")}
    users = recent("users", "last_seen", 500)
    activity = recent("activity")
    payments = recent("payments", "captured_at")
    profiles = {row["uid"]: row for row in users}
    missing = {row["uid"] for row in activity + payments if row["uid"]} - profiles.keys()
    if missing:
        profiles.update({doc.id: doc.to_dict() for doc in _client().get_all([_user(uid) for uid in missing])
                         if doc.exists})
    for row in activity + payments:
        profile = profiles.get(row["uid"], {})
        row["email"] = row.get("email") or profile.get("email", "")
        row["name"] = profile.get("name", "")
    for user in users:
        user.pop("reservations", None)
    return dict(stats=stats, users=users, shorts=recent("shorts"), activity=activity, payments=payments)


def _attempts(ip_address):
    return collection("login_attempts").document(hashlib.sha256(ip_address.encode()).hexdigest())


def admin_login_limited(ip_address):
    attempts = _attempts(ip_address).get().to_dict() or {}
    return sum(date >= time.time() - 900 for date in attempts.get("times", [])) >= 10


def record_admin_login_failure(ip_address):
    ref = _attempts(ip_address)

    @firestore.transactional
    def record(tx):
        previous = ref.get(transaction=tx).to_dict() or {}
        now = time.time()
        times = [date for date in previous.get("times", []) if date >= now - 900]
        tx.set(ref, {"times": times[-9:] + [now]})

    record(_client().transaction())


def clear_admin_login_failures(ip_address):
    _attempts(ip_address).delete()
