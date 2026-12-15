
import os
import json
import re
import secrets
import base64
import hashlib
import hmac
import threading
import time
from uuid import UUID
from datetime import datetime, timezone as dt_timezone
from pathlib import Path
from contextlib import asynccontextmanager
from urllib.parse import urlencode
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from backend.agent import create_short, generate_youtube_metadata
from services.script_service import generate_script
from services.video_reference_service import (
    extract_youtube_video_id,
    get_video_reference,
    analyze_video_reference as analyze_video_reference_content,
)

from services.youtube_service import (
    get_authorization_url,
    exchange_code_for_credentials,
    get_connected_channel,
    get_youtube_owner,
    is_youtube_connected,
    disconnect_youtube,
    save_credentials,
    set_youtube_owner,
    upload_video,
)

from services.scheduler_service import (
    start_scheduler,
    get_jobs,
    get_job,
    update_job,
    create_scheduled_job,
    delete_job,
)
from services.ffmpeg_utils import get_ffmpeg_executable
from services.razorpay_service import create_razorpay_payment_link
from services.admin_service import (
    account_plan_label,
    check_short_slot,
    free_video_available,
    SubscriptionRequired,
    dashboard_data,
    admin_login_limited,
    clear_admin_login_failures,
    record_activity,
    record_admin_login_failure,
    record_page_view,
    record_short,
    create_payment_intent,
    user_can_claim_payment,
    reserve_short_slot,
    release_short_slot,
    record_user_seen,
    set_user_disabled,
    user_is_disabled,
    supported_plan_catalog,
)

# ============================================================
# CONFIG
# ============================================================

BASE_DIR = Path(__file__).resolve().parent.parent

load_dotenv(BASE_DIR / ".env")

FRONTEND_DIR = BASE_DIR / "frontend"
CONTENT_DIR = BASE_DIR / "content"
OUTPUT_DIR = CONTENT_DIR / "output"
TEMP_DIR = BASE_DIR / "temp"

OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
TEMP_DIR.mkdir(parents=True, exist_ok=True)

ALLOWED_DURATIONS = {10, 15, 25}
FIREBASE_PROJECT_ID = os.getenv("FIREBASE_PROJECT_ID", "brandlinker-8fadd")
DEFAULT_FRONTEND_APP_URL = (
    "https://gyneeai.com/studio"
    if os.getenv("RAILWAY_ENVIRONMENT") or os.getenv("RAILWAY_PUBLIC_DOMAIN")
    else "http://localhost:8001/studio.html"
)
FRONTEND_APP_URL = os.getenv("FRONTEND_APP_URL", DEFAULT_FRONTEND_APP_URL)
firebase_bearer = HTTPBearer(auto_error=False)
_youtube_oauth_lock = threading.RLock()


def require_firebase_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(firebase_bearer),
):
    if not credentials or credentials.scheme.lower() != "bearer":
        raise HTTPException(status_code=401, detail="Sign in with Google to continue.")
    try:
        from google.auth.transport.requests import Request
        from google.oauth2 import id_token

        decoded = id_token.verify_firebase_token(
            credentials.credentials,
            Request(),
            audience=FIREBASE_PROJECT_ID,
        )
        expected_issuer = f"https://securetoken.google.com/{FIREBASE_PROJECT_ID}"
        if decoded.get("iss") != expected_issuer or decoded.get("aud") != FIREBASE_PROJECT_ID:
            raise ValueError("Firebase token issuer or audience did not match this project.")
        uid = decoded.get("user_id") or decoded.get("sub")
        if not uid:
            raise ValueError("Firebase token did not contain a user ID.")
        decoded["uid"] = uid
    except HTTPException:
        raise
    except Exception as exc:
        print("Firebase ID token verification failed:", repr(exc))
        raise HTTPException(status_code=401, detail="Your sign-in expired. Please sign in again.") from exc

    try:
        if user_is_disabled(uid):
            raise HTTPException(status_code=403, detail="This Gynee account is disabled. Contact support.")
        record_user_seen(decoded)
        return decoded
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Account storage is temporarily unavailable.") from exc


# ============================================================
# DURATION VALIDATION
# ============================================================

def validate_duration(duration: int):

    if duration not in ALLOWED_DURATIONS:

        raise HTTPException(
            status_code=400,
            detail="Duration must be 10, 15 or 25 seconds.",
        )

    return duration

# ============================================================
# FASTAPI LIFESPAN
# ============================================================

@asynccontextmanager
async def lifespan(app: FastAPI):

    print("================================================")
    print("BIZAGENTS YOUTUBE CREATOR STARTING")
    print("================================================")

    try:

        start_scheduler()

        print("Scheduler started successfully.")

    except Exception as e:

        print("Scheduler failed to start:")
        print(repr(e))

    print("================================================")

    yield

    print("================================================")
    print("BIZAGENTS YOUTUBE CREATOR SHUTTING DOWN")
    print("================================================")


# ============================================================
# FASTAPI
# ============================================================

app = FastAPI(
    title="BizAgents YouTube Creator",
    description="AI-powered YouTube Shorts Creator",
    version="1.1.0",
    lifespan=lifespan,
)


# ============================================================
# CORS
# ============================================================

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ============================================================
# MODELS
# ============================================================

class CreateShortRequest(BaseModel):

    topic: str
    language: str = "English"
    duration: int = Field(default=15)
    voice_preset: str = "female_soft"
    source_context: str = ""
    script_override: str = ""
    metadata_override: dict | None = None
    visual_mode: str = "images"


class PrepareShortRequest(BaseModel):
    topic: str
    language: str = "English"
    duration: int = Field(default=15)
    source_context: str = ""


class VideoReferenceRequest(BaseModel):
    video_url: str


class YouTubeUploadRequest(BaseModel):

    video_url: str
    title: str
    description: str = ""
    privacy_status: str = "public"
    tags: list[str] = Field(default_factory=list)


class ActiveYouTubeChannelRequest(BaseModel):
    channel_id: str


class CreatePaymentLinkRequest(BaseModel):
    plan_id: str


class VisitorEventRequest(BaseModel):
    visitor_id: UUID
    page: str = Field(default="/", max_length=200)


class UserDisabledRequest(BaseModel):
    disabled: bool


class AdminLoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=256)


class ScheduleShortRequest(BaseModel):

    topic: str
    language: str = "English"
    duration: int = Field(default=15)
    schedule_type: str = "once"
    scheduled_at: str


class CreateAutomationRequest(BaseModel):

    topic: str
    language: str = "English"
    duration: int = Field(default=15)
    schedule_type: str = "daily"
    frequency: str | None = None
    scheduled_at: str
    schedule_timezone: str = "UTC"
    weekly_day: int | None = None
    voice_preset: str = "female_soft"


# ============================================================
# HEALTH
# ============================================================

@app.get("/api/health")
def health():

    try:
        get_ffmpeg_executable()
        ffmpeg_available = True
    except RuntimeError:
        ffmpeg_available = False

    return {
        "status": "ok",
        "service": "BizAgents YouTube Creator",
        "supported_durations": sorted(ALLOWED_DURATIONS),
        "supported_plans": supported_plan_catalog(),
        "ffmpeg_available": ffmpeg_available,
    }


@app.post("/api/analytics/visit", status_code=204)
def record_site_visit(request: VisitorEventRequest):
    try:
        record_page_view(str(request.visitor_id), request.page)
    except Exception as exc:
        print("Visitor analytics write failed:", repr(exc))
    return None


@app.post("/api/account/session")
def register_account_session(user: dict = Depends(require_firebase_user)):
    uid = user["uid"]
    plan = account_plan_label(uid)
    return {"success": True, "uid": uid, "plan": plan,
            "free_video_available": plan == "Free" and free_video_available(uid)}


def _admin_session_key():
    return os.getenv("GYNEE_ADMIN_SESSION_SECRET", "").encode("utf-8")


def _issue_admin_session(email: str):
    expires_at = int(time.time()) + 8 * 60 * 60
    payload = base64.urlsafe_b64encode(
        json.dumps({"email": email, "exp": expires_at}, separators=(",", ":")).encode("utf-8")
    ).decode("ascii").rstrip("=")
    signature = hmac.new(_admin_session_key(), payload.encode("ascii"), hashlib.sha256).digest()
    token_signature = base64.urlsafe_b64encode(signature).decode("ascii").rstrip("=")
    return f"{payload}.{token_signature}", expires_at


def _verify_admin_session(token: str):
    try:
        payload, token_signature = token.split(".", 1)
        expected_signature = base64.urlsafe_b64encode(
            hmac.new(_admin_session_key(), payload.encode("ascii"), hashlib.sha256).digest()
        ).decode("ascii").rstrip("=")
        if not hmac.compare_digest(token_signature, expected_signature):
            raise ValueError("Invalid signature")
        encoded_payload = payload + "=" * (-len(payload) % 4)
        session = json.loads(base64.urlsafe_b64decode(encoded_payload).decode("utf-8"))
        if int(session.get("exp", 0)) <= int(time.time()):
            raise ValueError("Session expired")
        expected_email = os.getenv("GYNEE_ADMIN_EMAIL", "arpit.lokwani@gmail.com").strip().lower()
        if session.get("email", "").lower() != expected_email:
            raise ValueError("Unknown administrator")
        return {"email": expected_email, "uid": expected_email}
    except Exception as exc:
        raise HTTPException(status_code=401, detail="Admin session expired. Please sign in again.") from exc


def require_admin_user(credentials=Depends(firebase_bearer)):
    if not credentials or credentials.scheme.lower() != "bearer":
        raise HTTPException(status_code=401, detail="Sign in to the admin panel.")
    if not _admin_session_key():
        raise HTTPException(status_code=503, detail="Admin session signing is not configured in Railway.")
    return _verify_admin_session(credentials.credentials)


@app.post("/api/admin/login")
def admin_login(request: AdminLoginRequest, http_request: Request):
    ip_address = http_request.client.host if http_request.client else "unknown"
    if admin_login_limited(ip_address):
        raise HTTPException(status_code=429, detail="Too many login attempts. Try again in 15 minutes.")

    configured_password = os.getenv("GYNEE_ADMIN_PASSWORD", "")
    signing_secret = _admin_session_key()
    if not configured_password or not signing_secret:
        raise HTTPException(status_code=503, detail="Admin login is not configured in Railway.")

    configured_email = os.getenv("GYNEE_ADMIN_EMAIL", "arpit.lokwani@gmail.com").strip().lower()
    provided_email = request.email.strip().lower()
    email_matches = hmac.compare_digest(provided_email, configured_email)
    password_matches = hmac.compare_digest(request.password, configured_password)
    if not (email_matches and password_matches):
        record_admin_login_failure(ip_address)
        raise HTTPException(status_code=401, detail="Incorrect admin email or password.")

    clear_admin_login_failures(ip_address)
    token, expires_at = _issue_admin_session(configured_email)
    return {"access_token": token, "token_type": "bearer", "expires_at": expires_at}


def track_activity(user: dict, action: str, detail: str = ""):
    try:
        record_activity(user, action, detail)
    except Exception as analytics_error:
        print("User activity write failed:", repr(analytics_error))


@app.get("/api/admin/dashboard")
def admin_dashboard(_: dict = Depends(require_admin_user)):
    return dashboard_data()


@app.put("/api/admin/users/{uid}/status")
def admin_set_user_status(
    uid: str,
    request: UserDisabledRequest,
    admin: dict = Depends(require_admin_user),
):
    if not set_user_disabled(uid, request.disabled):
        raise HTTPException(status_code=404, detail="User not found in Gynee activity records.")
    return {"success": True, "uid": uid, "disabled": request.disabled}


@app.post("/api/payments/razorpay/create-link")
def create_razorpay_checkout(
    request: CreatePaymentLinkRequest,
    user: dict = Depends(require_firebase_user),
):
    try:
        return {
            "payment_url": create_razorpay_payment_link(
                request.plan_id,
                user["uid"],
                user.get("email", ""),
            )
        }
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        print("Razorpay checkout creation failed:", repr(exc))
        raise HTTPException(
            status_code=502,
            detail="Could not start Razorpay checkout. Please try again shortly.",
        ) from exc


@app.post("/api/payments/razorpay/intent")
def create_razorpay_intent(
    request: CreatePaymentLinkRequest,
    user: dict = Depends(require_firebase_user),
):
    try:
        intent_id = create_payment_intent(user["uid"], user.get("email", ""), request.plan_id)
        return {"success": True, "intent_id": intent_id}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/payments/razorpay/webhook")
async def razorpay_webhook(request: Request):
    secret = os.getenv("RAZORPAY_WEBHOOK_SECRET", "")
    if not secret:
        raise HTTPException(status_code=503, detail="Razorpay webhook is not configured.")
    raw_body = await request.body()
    supplied_signature = request.headers.get("X-Razorpay-Signature", "")
    expected_signature = hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(supplied_signature, expected_signature):
        raise HTTPException(status_code=400, detail="Invalid Razorpay webhook signature.")
    try:
        event = json.loads(raw_body)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise HTTPException(status_code=400, detail="Invalid Razorpay webhook payload.") from exc

    event_type = event.get("event")
    payload = event.get("payload") or {}
    payment = (payload.get("payment") or {}).get("entity") or {}
    payment_link = (payload.get("payment_link") or {}).get("entity") or {}
    if event_type == "payment.captured":
        if payment.get("status") != "captured" or not payment.get("captured"):
            return {"success": True, "ignored": True}
    elif event_type == "payment_link.paid":
        if payment.get("status") != "captured" or not payment.get("captured"):
            return {"success": True, "ignored": True}
        payment["email"] = payment.get("email") or (payment_link.get("customer") or {}).get("email", "")
    else:
        return {"success": True, "ignored": True}

    notes = payment.get("notes") or {}
    note_page_id = notes.get("page_id", "") if isinstance(notes, dict) else ""
    note_uid = (notes.get("gynee_user_id") or notes.get("user_uid") or "") if isinstance(notes, dict) else ""
    plan_hint = notes.get("plan_id", "") if isinstance(notes, dict) else ""
    link_notes = payment_link.get("notes") or {}
    if not note_uid and isinstance(link_notes, dict):
        note_uid = link_notes.get("gynee_user_id") or link_notes.get("user_uid") or ""
    if not plan_hint and isinstance(link_notes, dict):
        plan_hint = link_notes.get("plan_id", "")
    page_id = (payment_link.get("id") or payment.get("invoice_id") or
               payment.get("payment_link_id") or note_page_id)
    from services.admin_service import record_captured_payment
    try:
        result = record_captured_payment(payment, page_id, user_uid=note_uid, plan_hint=plan_hint)
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=400, detail="Payment payload was incomplete.") from exc
    return {"success": True, "payment_status": result["status"]}


@app.post("/api/payments/razorpay/claim")
def claim_razorpay_payment(
    request: dict,
    user: dict = Depends(require_firebase_user),
):
    payment_id = str(request.get("payment_id") or "").strip()
    try:
        from services.razorpay_service import fetch_razorpay_payment
        payment = fetch_razorpay_payment(payment_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        print("Razorpay payment claim lookup failed:", repr(exc))
        raise HTTPException(status_code=502, detail="Could not verify the Razorpay payment yet.") from exc

    if payment.get("status") != "captured" or not payment.get("captured"):
        raise HTTPException(status_code=409, detail="Razorpay has not captured this payment.")
    if not user_can_claim_payment(
        user["uid"], payment_id, int(payment.get("amount") or 0), payment.get("email") or ""
    ):
        raise HTTPException(status_code=403, detail="This payment is not linked to a recent checkout for your Gynee account.")
    from services.admin_service import record_captured_payment
    result = record_captured_payment(payment, "", user_uid=user["uid"])
    if result.get("status") != "captured":
        raise HTTPException(status_code=409, detail="This payment could not be assigned to your Gynee plan.")
    return {"success": True, "plan": result.get("plan"), "status": result["status"]}


# ============================================================
# CREATE SHORT
# ============================================================

@app.post("/api/video-reference")
def analyze_video_reference(request: VideoReferenceRequest):
    try:
        video_id = extract_youtube_video_id(request.video_url)
        canonical_url = f"https://www.youtube.com/watch?v={video_id}"
        reference = {
            "video_id": video_id,
            "url": canonical_url,
            "title": "",
            "author": "",
            "thumbnail_url": f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg",
            "transcript": "",
            "transcript_status": "unavailable",
        }
        try:
            reference.update(get_video_reference(canonical_url))
        except ValueError:
            # The analyzer can still provide a limited title-based response
            # when YouTube's optional metadata or captions endpoint fails.
            pass
        reference["analysis"] = analyze_video_reference_content(reference)
        return reference
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        print("Video reference lookup failed:", repr(exc))
        raise HTTPException(
            status_code=502,
            detail="Could not analyze this video right now. You can still paste its transcript manually.",
        ) from exc


def _check_video_access(uid):
    try:
        check_short_slot(uid)
    except SubscriptionRequired as exc:
        raise HTTPException(status_code=402, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@app.post("/api/prepare-short")
def prepare_short(request: PrepareShortRequest, user: dict = Depends(require_firebase_user)):
    validate_duration(request.duration)
    if not request.topic.strip():
        raise HTTPException(status_code=400, detail="Topic is required.")
    _check_video_access(user["uid"])
    try:
        script = generate_script(
            topic=request.topic.strip(),
            language=request.language,
            duration=request.duration,
            source_context=request.source_context[:12000],
        )
        metadata = generate_youtube_metadata(
            topic=request.topic.strip(),
            language=request.language,
            script=script,
        )
        track_activity(user, "script_prepared", request.topic.strip())
        return {"script": script, "metadata": metadata}
    except Exception as exc:
        print("Short preparation failed:", repr(exc))
        raise HTTPException(status_code=500, detail=str(exc)) from exc

@app.post("/api/create-short")
def create_youtube_short(request: CreateShortRequest, user: dict = Depends(require_firebase_user)):

    validate_duration(request.duration)

    if not request.topic.strip():

        raise HTTPException(
            status_code=400,
            detail="Topic is required.",
        )

    reservation_id = None
    try:
        reservation_id = reserve_short_slot(user["uid"])

        result = create_short(
            topic=request.topic.strip(),
            language=request.language,
            duration=request.duration,
            voice_preset=request.voice_preset,
            source_context=request.source_context[:12000],
            script_override=request.script_override,
            metadata_override=request.metadata_override,
            visual_mode=request.visual_mode,
        )

        if not isinstance(result, dict) or not result.get("video_url"):

            raise ValueError(
                "Video generation returned an invalid response."
            )

        metadata = (
            result.get("youtube_metadata")
            or result.get("metadata")
            or {}
        )

        if not isinstance(metadata, dict):
            metadata = {}

        result["title"] = (
            result.get("title")
            or result.get("youtube_title")
            or metadata.get("title")
            or ""
        )

        result["description"] = (
            result.get("description")
            or result.get("youtube_description")
            or metadata.get("description")
            or ""
        )

        result["hashtags"] = (
            result.get("hashtags")
            or metadata.get("hashtags")
            or []
        )

        result["tags"] = (
            result.get("tags")
            or metadata.get("tags")
            or []
        )

        result["duration"] = request.duration

        result["free_video_used"] = record_short(user, result, request, reservation_id)
        reservation_id = None
        return result

    except HTTPException:
        raise
    except SubscriptionRequired as exc:
        raise HTTPException(status_code=402, detail=str(exc)) from exc
    except ValueError as e:
        raise HTTPException(status_code=403, detail=str(e)) from e

    except Exception as e:

        print("================================================")
        print("SHORT GENERATION FAILED")
        print("================================================")

        print(f"Exception type: {type(e).__name__}")
        print(f"Exception     : {repr(e)}")

        print("================================================")

        raise HTTPException(
            status_code=500,
            detail=str(e),
        )
    finally:
        if reservation_id:
            release_short_slot(reservation_id)



# ============================================================
# YOUTUBE STATUS
# ============================================================

@app.get("/api/youtube/status")
def youtube_status(
    credentials: HTTPAuthorizationCredentials | None = Depends(firebase_bearer),
):

    print("GET /api/youtube/status")

    try:

        user = require_firebase_user(credentials) if credentials else None

        owner_id = get_youtube_owner()
        if not owner_id and is_youtube_connected():
            # Remove credentials created before connections were tied to a
            # Gynee sign-in, so they cannot carry into an account session.
            disconnect_youtube()
            return {"connected": False, "channel": None}

        if not user or owner_id != user["uid"]:
            return {"connected": False, "channel": None}

        connected = is_youtube_connected()

        if not connected:

            return {
                "connected": False,
                "channel": None,
            }

        channel = get_connected_channel()

        return {
            "connected": True,
            "channel": channel,
        }

    except HTTPException:
        raise

    except Exception as e:

        print("YouTube status check failed:")
        print(repr(e))

        return {
            "connected": False,
            "channel": None,
        }


@app.get("/api/youtube/accounts")
def youtube_accounts(user: dict = Depends(require_firebase_user)):
    """Return the YouTube channel connected to this Gynee account."""
    if get_youtube_owner() != user["uid"] or not is_youtube_connected():
        return {"accounts": []}

    try:
        source = get_connected_channel()
    except Exception as exc:
        print("Could not load connected YouTube account:", repr(exc))
        raise HTTPException(status_code=502, detail="Could not load your YouTube channel.") from exc

    channel = {
        "id": source.get("id", ""),
        "title": source.get("title", "YouTube Channel"),
        "handle": source.get("custom_url", ""),
        "thumbnail": source.get("thumbnail", ""),
        "subscribers": source.get("subscriber_count", "0"),
        "active": True,
        "account_email": "",
    }
    return {
        "accounts": [{
            "id": channel["id"],
            "email": "",
            "channels": [channel],
        }]
    }


@app.post("/api/youtube/channels/active")
def set_active_youtube_channel(
    request: ActiveYouTubeChannelRequest,
    user: dict = Depends(require_firebase_user),
):
    """Confirm the only channel available to the currently connected account."""
    if get_youtube_owner() != user["uid"] or not is_youtube_connected():
        raise HTTPException(status_code=401, detail="Connect your YouTube account first.")

    channel = get_connected_channel()
    if request.channel_id != channel.get("id"):
        raise HTTPException(status_code=404, detail="That channel is not connected to this account.")
    return {"success": True, "active_channel_id": channel["id"]}


# ============================================================
# YOUTUBE CONNECT
# ============================================================

@app.get("/api/youtube/connect")
def youtube_connect(user: dict = Depends(require_firebase_user)):

    print("================================================")
    print("YOUTUBE CONNECT")
    print("================================================")

    try:

        state = secrets.token_urlsafe(32)

        oauth_data = get_authorization_url(
            state=state
        )

        state_file = TEMP_DIR / "youtube_oauth_state.json"

        state_file.write_text(
            json.dumps(
                {
                    "state": oauth_data["state"],
                    "code_verifier": oauth_data["code_verifier"],
                    "user_id": user["uid"],
                }
            )
        )

        print(f"OAuth state saved to: {state_file}")

        print(
            "Code verifier saved: "
            f"{bool(oauth_data['code_verifier'])}"
        )

        return {
            "authorization_url": oauth_data["authorization_url"]
        }

    except Exception as e:

        print("================================================")
        print("YOUTUBE CONNECT FAILED")
        print("================================================")

        print(f"Exception type: {type(e).__name__}")
        print(f"Exception     : {repr(e)}")

        print("================================================")

        raise HTTPException(
            status_code=500,
            detail=str(e),
        )


# ============================================================
# YOUTUBE CALLBACK
# ============================================================

def youtube_frontend_redirect(**params):
    separator = "&" if "?" in FRONTEND_APP_URL else "?"
    return RedirectResponse(
        url=f"{FRONTEND_APP_URL}{separator}{urlencode(params)}"
    )

@app.get("/api/youtube/callback")
def youtube_callback(
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
):

    print("================================================")
    print("YOUTUBE OAUTH CALLBACK")
    print("================================================")

    print(f"Code received : {bool(code)}")
    print(f"State received: {bool(state)}")
    print(f"Google error  : {error}")

    if error:

        return youtube_frontend_redirect(youtube_error=error)

    if not code:

        return youtube_frontend_redirect(youtube_error="missing_code")

    if not state:

        return youtube_frontend_redirect(youtube_error="invalid_state")

    state_file = TEMP_DIR / "youtube_oauth_state.json"

    if not state_file.exists():

        return youtube_frontend_redirect(youtube_error="invalid_state")

    try:

        oauth_data = json.loads(
            state_file.read_text()
        )

    except Exception as e:

        print("Failed to read OAuth state file.")
        print(repr(e))

        return youtube_frontend_redirect(youtube_error="invalid_state")

    saved_state = oauth_data.get("state")
    code_verifier = oauth_data.get("code_verifier")
    user_id = oauth_data.get("user_id")

    if not saved_state or not user_id:

        return youtube_frontend_redirect(youtube_error="invalid_state")

    if not secrets.compare_digest(saved_state, state):
        return youtube_frontend_redirect(youtube_error="invalid_state")

    if not code_verifier:

        return youtube_frontend_redirect(youtube_error="authorization_failed")

    try:

        credentials = exchange_code_for_credentials(
            code=code,
            state=state,
            code_verifier=code_verifier,
            save=False,
        )

        channel = get_connected_channel(
            credentials=credentials
        )

        if not channel:
            return youtube_frontend_redirect(youtube_error="channel_not_found")

        # Validate and persist atomically against sign-out, which removes the
        # pending state while holding the same lock.
        with _youtube_oauth_lock:
            if not state_file.exists():
                return youtube_frontend_redirect(youtube_error="invalid_state")
            latest_state = json.loads(state_file.read_text())
            if (
                latest_state.get("state") != state
                or latest_state.get("user_id") != user_id
            ):
                return youtube_frontend_redirect(youtube_error="invalid_state")
            save_credentials(credentials)
            set_youtube_owner(user_id)
            state_file.unlink()

        print("YouTube channel connected successfully.")
        print(f"Channel: {channel.get('title')}")

        return youtube_frontend_redirect(youtube_connected="true")

    except Exception as e:

        print("================================================")
        print("YOUTUBE AUTHORIZATION FAILED")
        print("================================================")

        print(f"Exception type: {type(e).__name__}")
        print(f"Exception     : {repr(e)}")

        print("================================================")

        return youtube_frontend_redirect(youtube_error="authorization_failed")


# ============================================================
# YOUTUBE DISCONNECT
# ============================================================

@app.post("/api/youtube/disconnect")
def youtube_disconnect(user: dict = Depends(require_firebase_user)):

    print("Disconnecting YouTube...")

    try:

        # Cancel an OAuth flow started by this user so its callback cannot
        # recreate YouTube credentials after sign-out.
        state_file = TEMP_DIR / "youtube_oauth_state.json"
        with _youtube_oauth_lock:
            owner_id = get_youtube_owner()
            if owner_id and owner_id != user["uid"]:
                raise HTTPException(
                    status_code=403,
                    detail="This YouTube channel belongs to another Gynee account.",
                )

            if state_file.exists():
                try:
                    pending = json.loads(state_file.read_text())
                    if pending.get("user_id") == user["uid"]:
                        state_file.unlink()
                except Exception as state_error:
                    print("Could not clear pending YouTube OAuth state:", repr(state_error))

            if owner_id == user["uid"] or not owner_id:
                disconnect_youtube()

        return {
            "success": True,
            "message": "YouTube disconnected.",
        }

    except HTTPException:
        raise

    except Exception as e:

        print("YouTube disconnect failed:")
        print(repr(e))

        raise HTTPException(
            status_code=500,
            detail=str(e),
        )


# ============================================================
# YOUTUBE UPLOAD
# ============================================================

@app.post("/api/youtube/upload")
def youtube_upload(
    request: YouTubeUploadRequest,
    user: dict = Depends(require_firebase_user),
):

    print("================================================")
    print("YOUTUBE UPLOAD")
    print("================================================")

    if get_youtube_owner() != user["uid"] or not is_youtube_connected():

        raise HTTPException(
            status_code=401,
            detail="YouTube is not connected.",
        )

    video_url = request.video_url

    if not video_url.startswith("/content/"):

        raise HTTPException(
            status_code=400,
            detail="Invalid video URL.",
        )

    relative_path = video_url.replace(
        "/content/",
        "",
        1,
    )

    video_path = CONTENT_DIR / relative_path

    try:

        video_path.resolve().relative_to(
            CONTENT_DIR.resolve()
        )

    except ValueError:

        raise HTTPException(
            status_code=400,
            detail="Invalid video path.",
        )

    if not video_path.exists():

        raise HTTPException(
            status_code=404,
            detail="Video file not found.",
        )

    if video_path.suffix.lower() != ".mp4":

        raise HTTPException(
            status_code=400,
            detail="Only MP4 videos are supported.",
        )

    allowed_privacy = {
        "private",
        "unlisted",
        "public",
    }

    if request.privacy_status not in allowed_privacy:

        raise HTTPException(
            status_code=400,
            detail="Invalid privacy status.",
        )

    try:

        result = upload_video(
            video_path=str(video_path),
            title=request.title,
            description=request.description,
            privacy_status=request.privacy_status,
            tags=request.tags,
        )

        track_activity(user, "youtube_video_uploaded", request.title)

        return {
            "success": True,
            **result,
        }

    except Exception as e:

        print("================================================")
        print("YOUTUBE UPLOAD FAILED")
        print("================================================")

        print(f"Exception type: {type(e).__name__}")
        print(f"Exception     : {repr(e)}")

        print("================================================")

        raise HTTPException(
            status_code=500,
            detail=str(e),
        )


@app.get("/api/download/{job_id}")
def download_generated_video(job_id: str):

    if not re.fullmatch(r"[0-9a-f]{8}", job_id):
        raise HTTPException(status_code=404, detail="Video not found.")

    video_path = OUTPUT_DIR / f"{job_id}.mp4"

    if not video_path.is_file():
        raise HTTPException(status_code=404, detail="Video not found.")

    return FileResponse(
        path=video_path,
        media_type="video/mp4",
        filename=f"{job_id}.mp4",
    )


# ============================================================
# SCHEDULER - GET JOBS
# ============================================================

@app.get("/api/scheduler/jobs")
def scheduler_jobs(user: dict = Depends(require_firebase_user)):

    try:

        jobs = get_jobs()

        return {
            "success": True,
            "jobs": jobs,
        }

    except Exception as e:

        print("================================================")
        print("GET SCHEDULER JOBS FAILED")
        print("================================================")

        print(repr(e))

        raise HTTPException(
            status_code=500,
            detail=str(e),
        )


# ============================================================
# SCHEDULER - CREATE JOB
# ============================================================

@app.post("/api/scheduler/jobs")
def scheduler_create(request: ScheduleShortRequest, user: dict = Depends(require_firebase_user)):

    if not request.topic.strip():

        raise HTTPException(
            status_code=400,
            detail="Topic is required.",
        )

    validate_duration(request.duration)

    if request.schedule_type != "once":

        raise HTTPException(
            status_code=400,
            detail="Schedule type must be once.",
        )

    if not request.scheduled_at.strip():

        raise HTTPException(
            status_code=400,
            detail="Scheduled date and time are required.",
        )

    _check_video_access(user["uid"])
    try:

        job = create_scheduled_job(
            topic=request.topic.strip(),
            language=request.language,
            duration=request.duration,
            schedule_type=request.schedule_type,
            scheduled_at=request.scheduled_at,
            owner_uid=user["uid"],
        )
        track_activity(user, "short_scheduled", request.topic.strip())

        print(f"Scheduled job created: {job.get('id')}")

        return {
            "success": True,
            "job": job,
        }

    except Exception as e:

        print("================================================")
        print("CREATE SCHEDULED SHORT FAILED")
        print("================================================")

        print(f"Exception type: {type(e).__name__}")
        print(f"Exception     : {repr(e)}")

        print("================================================")

        raise HTTPException(
            status_code=500,
            detail=str(e),
        )


# ============================================================
# SCHEDULER - DELETE JOB
# ============================================================

@app.delete("/api/scheduler/jobs/{job_id}")
def scheduler_delete(job_id: str, user: dict = Depends(require_firebase_user)):

    print(f"Deleting scheduled job: {job_id}")

    try:

        deleted = delete_job(job_id)

        if not deleted:

            raise HTTPException(
                status_code=404,
                detail="Scheduled job not found.",
            )

        return {
            "success": True,
            "message": "Scheduled job deleted.",
        }

    except HTTPException:
        raise

    except Exception as e:

        print("================================================")
        print("DELETE SCHEDULED JOB FAILED")
        print("================================================")

        print(repr(e))

        raise HTTPException(
            status_code=500,
            detail=str(e),
        )


# ============================================================
# SCHEDULER AUTOMATIONS - GET
# ============================================================

@app.get("/api/scheduler/automations")
def list_automations(user: dict = Depends(require_firebase_user)):

    try:

        automations = get_jobs()

        for job in automations:
            job["last_video_url"] = (
                job.get("youtube_url") or job.get("video_url")
            )

        return {
            "success": True,
            "automations": automations,
        }

    except Exception as e:

        raise HTTPException(
            status_code=500,
            detail=str(e),
        )


# ============================================================
# SCHEDULER AUTOMATIONS - CREATE
# ============================================================

@app.post("/api/scheduler/automations")
def create_automation(request: CreateAutomationRequest, user: dict = Depends(require_firebase_user)):

    schedule_type = request.frequency or request.schedule_type

    if not request.topic.strip():

        raise HTTPException(
            status_code=400,
            detail="Topic is required.",
        )

    validate_duration(request.duration)

    if schedule_type not in (
        "once",
        "daily",
        "weekly",
    ):

        raise HTTPException(
            status_code=400,
            detail="Schedule type must be once, daily, or weekly.",
        )

    if request.weekly_day is not None and request.weekly_day not in range(7):
        raise HTTPException(
            status_code=400,
            detail="Weekly day must be between 0 and 6.",
        )

    try:
        ZoneInfo(request.schedule_timezone)
    except (ZoneInfoNotFoundError, ValueError):
        raise HTTPException(
            status_code=400,
            detail="Schedule timezone is invalid.",
        )

    if not request.scheduled_at.strip():

        raise HTTPException(
            status_code=400,
            detail="Scheduled date and time are required.",
        )

    if not is_youtube_connected():

        raise HTTPException(
            status_code=401,
            detail="Connect your YouTube account before creating an automation.",
        )

    _check_video_access(user["uid"])
    try:

        job = create_scheduled_job(
            topic=request.topic.strip(),
            language=request.language,
            duration=request.duration,
            schedule_type=schedule_type,
            scheduled_at=request.scheduled_at,
            schedule_timezone=request.schedule_timezone,
            weekly_day=request.weekly_day,
            voice_preset=request.voice_preset,
            owner_uid=user["uid"],
        )
        track_activity(user, "automation_created", request.topic.strip())

        return {
            "success": True,
            "message": "Automation created successfully.",
            "automation": job,
        }

    except Exception as e:

        print("AUTOMATION CREATION FAILED:", repr(e))

        raise HTTPException(
            status_code=500,
            detail=str(e),
        )


@app.post("/api/scheduler/automations/{automation_id}/pause")
def pause_automation(automation_id: str, user: dict = Depends(require_firebase_user)):

    job = get_job(automation_id)
    if not job:
        raise HTTPException(status_code=404, detail="Automation not found.")
    if job["status"] != "SCHEDULED":
        raise HTTPException(
            status_code=409,
            detail="Only scheduled automations can be paused.",
        )

    update_job(automation_id, status="PAUSED")
    track_activity(user, "automation_paused", job.get("topic", ""))
    return {"success": True, "status": "PAUSED"}


@app.post("/api/scheduler/automations/{automation_id}/resume")
def resume_automation(automation_id: str, user: dict = Depends(require_firebase_user)):

    job = get_job(automation_id)
    if not job:
        raise HTTPException(status_code=404, detail="Automation not found.")
    if job["status"] != "PAUSED":
        raise HTTPException(
            status_code=409,
            detail="Only paused automations can be resumed.",
        )

    update_job(automation_id, status="SCHEDULED")
    track_activity(user, "automation_resumed", job.get("topic", ""))
    return {"success": True, "status": "SCHEDULED"}


@app.post("/api/scheduler/automations/{automation_id}/retry")
def retry_automation(automation_id: str, user: dict = Depends(require_firebase_user)):

    job = get_job(automation_id)
    if not job:
        raise HTTPException(status_code=404, detail="Automation not found.")
    if job["status"] not in ("FAILED", "SCHEDULED") or not job.get("error"):
        raise HTTPException(
            status_code=409,
            detail="Only failed automations can be retried.",
        )

    update_job(
        automation_id,
        status="SCHEDULED",
        scheduled_at=datetime.now(dt_timezone.utc).isoformat(timespec="seconds"),
        error=None,
    )
    track_activity(user, "automation_retried", job.get("topic", ""))
    return {"success": True, "status": "SCHEDULED"}


# ============================================================
# SCHEDULER AUTOMATIONS - DELETE
# ============================================================

@app.delete("/api/scheduler/automations/{automation_id}")
def remove_automation(automation_id: str, user: dict = Depends(require_firebase_user)):

    try:

        deleted = delete_job(automation_id)

        if not deleted:

            raise HTTPException(
                status_code=404,
                detail="Automation not found.",
            )

        track_activity(user, "automation_deleted", automation_id)

        return {
            "success": True,
            "message": "Automation deleted.",
        }

    except HTTPException:
        raise

    except Exception as e:

        raise HTTPException(
            status_code=500,
            detail=str(e),
        )


# ============================================================
# CONTENT FILES
# ============================================================

app.mount(
    "/content",
    StaticFiles(
        directory=str(CONTENT_DIR)
    ),
    name="content",
)

# ============================================================
# FRONTEND
# ============================================================

app.mount(
    "/",
    StaticFiles(
        directory=str(FRONTEND_DIR),
        html=True,
    ),
    name="frontend",
)
