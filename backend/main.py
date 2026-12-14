
import os
import json
import re
import secrets
from datetime import datetime, timezone as dt_timezone
from pathlib import Path
from contextlib import asynccontextmanager
from urllib.parse import urlencode
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from backend.agent import create_short, generate_youtube_metadata
from services.script_service import generate_script
from services.video_reference_service import (
    extract_youtube_video_id,
    get_video_reference,
)
from services.gemini_video_service import analyze_youtube_video

from services.youtube_service import (
    get_authorization_url,
    exchange_code_for_credentials,
    get_connected_channel,
    is_youtube_connected,
    disconnect_youtube,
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
_firebase_admin = None


def get_firebase_admin():
    """Initialize Firebase Admin lazily so local app startup works without credentials."""
    global _firebase_admin
    if _firebase_admin is not None:
        return _firebase_admin
    try:
        import firebase_admin
        from firebase_admin import credentials

        if not firebase_admin._apps:
            service_json = os.getenv("FIREBASE_SERVICE_ACCOUNT_JSON")
            if service_json:
                credential = credentials.Certificate(json.loads(service_json))
                firebase_admin.initialize_app(credential, {"projectId": FIREBASE_PROJECT_ID})
            else:
                firebase_admin.initialize_app(options={"projectId": FIREBASE_PROJECT_ID})
        _firebase_admin = firebase_admin
        return firebase_admin
    except Exception as exc:
        print("Firebase Admin initialization failed:", repr(exc))
        raise HTTPException(
            status_code=503,
            detail="Firebase account storage is not configured. Set FIREBASE_SERVICE_ACCOUNT_JSON on the backend.",
        ) from exc


def require_firebase_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(firebase_bearer),
):
    if not credentials or credentials.scheme.lower() != "bearer":
        raise HTTPException(status_code=401, detail="Sign in with Google to continue.")
    firebase_admin = get_firebase_admin()
    try:
        return firebase_admin.auth.verify_id_token(credentials.credentials, check_revoked=True)
    except Exception as exc:
        raise HTTPException(status_code=401, detail="Your sign-in expired. Please sign in again.") from exc


def get_firestore():
    firebase_admin = get_firebase_admin()
    from firebase_admin import firestore
    return firestore.client()


def get_storage_bucket():
    get_firebase_admin()
    from firebase_admin import storage
    bucket_name = os.getenv("FIREBASE_STORAGE_BUCKET", "brandlinker-8fadd.firebasestorage.app")
    return storage.bucket(bucket_name)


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


@app.get("/api/me")
def get_current_user(user: dict = Depends(require_firebase_user)):
    db = get_firestore()
    ref = db.collection("gyneeStudioUsers").document(user["uid"])
    snapshot = ref.get()
    profile = snapshot.to_dict() if snapshot.exists else {}
    profile.update({
        "uid": user["uid"],
        "email": user.get("email"),
        "displayName": user.get("name"),
        "photoURL": user.get("picture"),
    })
    profile.setdefault("planId", "unassigned")
    profile.setdefault("planStatus", "inactive")
    from firebase_admin import firestore
    profile["updatedAt"] = firestore.SERVER_TIMESTAMP
    ref.set(profile, merge=True)
    saved = ref.get().to_dict() or {}
    saved.pop("updatedAt", None)
    return saved


@app.get("/api/shorts")
def list_my_shorts(user: dict = Depends(require_firebase_user)):
    docs = (get_firestore().collection("gyneeStudioShorts")
            .where("uid", "==", user["uid"])
            .stream())
    items = []
    for doc in docs:
        item = doc.to_dict()
        item["id"] = doc.id
        created = item.get("createdAt")
        if created and hasattr(created, "isoformat"):
            item["createdAt"] = created.isoformat()
        items.append(item)
    items.sort(key=lambda entry: entry.get("createdAt", ""), reverse=True)
    return {"shorts": items}


@app.get("/api/shorts/{short_id}/video")
def get_my_short_video(short_id: str, user: dict = Depends(require_firebase_user)):
    doc = get_firestore().collection("gyneeStudioShorts").document(short_id).get()
    if not doc.exists or doc.to_dict().get("uid") != user["uid"]:
        raise HTTPException(status_code=404, detail="Short not found.")
    storage_path = doc.to_dict().get("storagePath")
    if not storage_path:
        raise HTTPException(status_code=404, detail="Video file is not available in cloud storage.")
    try:
        content = get_storage_bucket().blob(storage_path).download_as_bytes()
    except Exception as exc:
        print("Stored Short download failed:", repr(exc))
        raise HTTPException(status_code=502, detail="Could not load this video from Firebase Storage.") from exc
    return StreamingResponse(iter([content]), media_type="video/mp4", headers={
        "Content-Disposition": f'inline; filename="{short_id}.mp4"'
    })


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
        "ffmpeg_available": ffmpeg_available,
    }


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
            # Gemini can still analyze a public URL when YouTube's optional
            # oEmbed or captions endpoints are unavailable.
            pass
        reference["analysis"] = analyze_youtube_video(canonical_url)
        return reference
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        print("Video reference lookup failed:", repr(exc))
        raise HTTPException(
            status_code=502,
            detail="Could not analyze this video right now. You can still paste its transcript manually.",
        ) from exc


@app.post("/api/prepare-short")
def prepare_short(request: PrepareShortRequest, user: dict = Depends(require_firebase_user)):
    validate_duration(request.duration)
    if not request.topic.strip():
        raise HTTPException(status_code=400, detail="Topic is required.")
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

    try:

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

        if not isinstance(result, dict):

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

        try:
            from firebase_admin import firestore
            db = get_firestore()
            user_ref = db.collection("gyneeStudioUsers").document(user["uid"])
            user_ref.set({
                "uid": user["uid"],
                "email": user.get("email"),
                "displayName": user.get("name"),
                "photoURL": user.get("picture"),
                "shortsCreatedCount": firestore.Increment(1),
                "updatedAt": firestore.SERVER_TIMESTAMP,
            }, merge=True)
            profile = user_ref.get().to_dict() or {}
            short_id = secrets.token_hex(12)
            storage_path = None
            try:
                video_name = Path(str(result.get("video_url", ""))).name
                video_file = OUTPUT_DIR / video_name
                if video_name and video_file.is_file():
                    storage_path = f"gyneeStudioShorts/{user['uid']}/{short_id}.mp4"
                    get_storage_bucket().blob(storage_path).upload_from_filename(
                        str(video_file), content_type="video/mp4"
                    )
            except Exception as exc:
                print("Firebase Storage upload failed:", repr(exc))
            db.collection("gyneeStudioShorts").document(short_id).set({
                "uid": user["uid"],
                "jobId": str(result.get("job_id") or short_id),
                "topic": request.topic.strip(),
                "title": result.get("title", ""),
                "script": request.script_override,
                "duration": request.duration,
                "visualMode": request.visual_mode,
                "videoUrl": f"/api/shorts/{short_id}/video" if storage_path else "",
                "storagePath": storage_path,
                "planId": profile.get("planId", "unassigned"),
                "createdAt": firestore.SERVER_TIMESTAMP,
            })
            result["account_saved"] = True
        except Exception as exc:
            print("Short created but Firebase history save failed:", repr(exc))
            result["account_saved"] = False
            result["account_save_message"] = "Video created, but account history could not be saved. Check Firebase backend configuration."

        return result

    except HTTPException:
        raise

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


# ============================================================
# YOUTUBE STATUS
# ============================================================

@app.get("/api/youtube/status")
def youtube_status():

    print("GET /api/youtube/status")

    try:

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

    except Exception as e:

        print("YouTube status check failed:")
        print(repr(e))

        return {
            "connected": False,
            "channel": None,
        }


# ============================================================
# YOUTUBE CONNECT
# ============================================================

@app.get("/api/youtube/connect")
def youtube_connect():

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

    try:
        state_file.unlink()
    except Exception:
        pass

    if not saved_state:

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
        )

        channel = get_connected_channel(
            credentials=credentials
        )

        if not channel:
            return youtube_frontend_redirect(youtube_error="channel_not_found")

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
def youtube_disconnect():

    print("Disconnecting YouTube...")

    try:

        disconnect_youtube()

        return {
            "success": True,
            "message": "YouTube disconnected.",
        }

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
def youtube_upload(request: YouTubeUploadRequest):

    print("================================================")
    print("YOUTUBE UPLOAD")
    print("================================================")

    if not is_youtube_connected():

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
def scheduler_jobs():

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
def scheduler_create(request: ScheduleShortRequest):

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

    try:

        job = create_scheduled_job(
            topic=request.topic.strip(),
            language=request.language,
            duration=request.duration,
            schedule_type=request.schedule_type,
            scheduled_at=request.scheduled_at,
        )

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
def scheduler_delete(job_id: str):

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
def list_automations():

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
def create_automation(request: CreateAutomationRequest):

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
        )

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
def pause_automation(automation_id: str):

    job = get_job(automation_id)
    if not job:
        raise HTTPException(status_code=404, detail="Automation not found.")
    if job["status"] != "SCHEDULED":
        raise HTTPException(
            status_code=409,
            detail="Only scheduled automations can be paused.",
        )

    update_job(automation_id, status="PAUSED")
    return {"success": True, "status": "PAUSED"}


@app.post("/api/scheduler/automations/{automation_id}/resume")
def resume_automation(automation_id: str):

    job = get_job(automation_id)
    if not job:
        raise HTTPException(status_code=404, detail="Automation not found.")
    if job["status"] != "PAUSED":
        raise HTTPException(
            status_code=409,
            detail="Only paused automations can be resumed.",
        )

    update_job(automation_id, status="SCHEDULED")
    return {"success": True, "status": "SCHEDULED"}


@app.post("/api/scheduler/automations/{automation_id}/retry")
def retry_automation(automation_id: str):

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
    return {"success": True, "status": "SCHEDULED"}


# ============================================================
# SCHEDULER AUTOMATIONS - DELETE
# ============================================================

@app.delete("/api/scheduler/automations/{automation_id}")
def remove_automation(automation_id: str):

    try:

        deleted = delete_job(automation_id)

        if not deleted:

            raise HTTPException(
                status_code=404,
                detail="Automation not found.",
            )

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
