import os
import json
from pathlib import Path

from dotenv import load_dotenv
from google_auth_oauthlib.flow import Flow
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload


# ============================================================
# PATHS
# ============================================================

BASE_DIR = Path(__file__).resolve().parent.parent

load_dotenv(BASE_DIR / ".env")

CLIENT_SECRETS_FILE = BASE_DIR / "client_secrets.json"
LEGACY_CLIENT_SECRET_FILE = BASE_DIR / "client_secret.json"
CLIENT_SECRET_ENV = "YOUTUBE_CLIENT_SECRET_JSON"

DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)

TOKEN_FILE = DATA_DIR / "youtube_token.json"
OWNER_FILE = DATA_DIR / "youtube_owner.json"

REDIRECT_URI = os.getenv(
    "YOUTUBE_REDIRECT_URI",
    "http://127.0.0.1:8001/api/youtube/callback",
)


# ============================================================
# YOUTUBE SCOPES
# ============================================================

SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
]


# ============================================================
# DEBUG
# ============================================================

print("================================================")
print("YouTube Service Loaded")
print(f"BASE_DIR           : {BASE_DIR}")
print(f"CLIENT_SECRETS     : {CLIENT_SECRETS_FILE}")
print(f"TOKEN_FILE         : {TOKEN_FILE}")
print(f"REDIRECT_URI       : {REDIRECT_URI}")
print("================================================")


# ============================================================
# CREATE OAUTH FLOW
# ============================================================

def create_oauth_flow(
    state=None,
    code_verifier=None,
):
    """
    Create a Google OAuth Flow.

    On the first step, code_verifier is automatically generated.

    On the callback step, the previously generated code_verifier
    is passed back into this function.
    """

    flow_options = {
        "state": state,
        "redirect_uri": REDIRECT_URI,
        "code_verifier": code_verifier,
        "autogenerate_code_verifier": code_verifier is None,
    }

    client_secret_json = os.getenv(CLIENT_SECRET_ENV)

    if client_secret_json:
        try:
            client_config = json.loads(client_secret_json)
        except json.JSONDecodeError as error:
            raise RuntimeError(
                f"{CLIENT_SECRET_ENV} must contain valid Google OAuth JSON."
            ) from error

        flow = Flow.from_client_config(
            client_config,
            scopes=SCOPES,
            **flow_options,
        )

    else:
        client_secret_file = next(
            (
                path
                for path in (CLIENT_SECRETS_FILE, LEGACY_CLIENT_SECRET_FILE)
                if path.is_file()
            ),
            None,
        )

        if client_secret_file is None:
            raise FileNotFoundError(
                "Google OAuth client JSON is missing. Set "
                f"{CLIENT_SECRET_ENV} in the server environment, or include "
                "client_secrets.json."
            )

        flow = Flow.from_client_secrets_file(
            str(client_secret_file),
            scopes=SCOPES,
            **flow_options,
        )

    return flow


# ============================================================
# GENERATE AUTHORIZATION URL
# ============================================================

def get_authorization_url(state: str):

    flow = create_oauth_flow(
        state=state
    )

    authorization_url, returned_state = flow.authorization_url(
        access_type="offline",
        include_granted_scopes="true",
        prompt="consent",
    )

    print("================================================")
    print("GOOGLE OAUTH URL CREATED")
    print(f"State         : {returned_state}")
    print(f"Code verifier : {bool(flow.code_verifier)}")
    print("================================================")

    return {
        "authorization_url": authorization_url,
        "state": returned_state,
        "code_verifier": flow.code_verifier,
    }


# ============================================================
# EXCHANGE CODE FOR CREDENTIALS
# ============================================================

def exchange_code_for_credentials(
    code: str,
    state: str,
    code_verifier: str,
    save: bool = True,
):

    print("------------------------------------------------")
    print("Exchanging Google authorization code...")
    print(f"State received       : {state}")
    print(f"Code verifier exists : {bool(code_verifier)}")
    print(f"Redirect URI         : {REDIRECT_URI}")
    print("------------------------------------------------")

    if not code_verifier:
        raise RuntimeError(
            "OAuth code verifier is missing."
        )

    flow = create_oauth_flow(
        state=state,
        code_verifier=code_verifier,
    )

    flow.fetch_token(
        code=code
    )

    credentials = flow.credentials

    print("Google authorization successful.")

    if save:
        save_credentials(credentials)

    return credentials


# ============================================================
# SAVE CREDENTIALS
# ============================================================

def save_credentials(credentials):

    TOKEN_FILE.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    with open(TOKEN_FILE, "w") as f:
        f.write(credentials.to_json())

    print("------------------------------------------------")
    print("YouTube credentials saved")
    print(TOKEN_FILE)
    print("------------------------------------------------")


# ============================================================
# LOAD CREDENTIALS
# ============================================================

def load_credentials():

    if not TOKEN_FILE.exists():
        return None

    try:

        from google.oauth2.credentials import Credentials

        credentials = Credentials.from_authorized_user_file(
            str(TOKEN_FILE),
            SCOPES,
        )

        return credentials

    except Exception as e:

        print("Failed to load YouTube credentials:")
        print(repr(e))

        return None


# ============================================================
# GET YOUTUBE SERVICE
# ============================================================

def get_youtube_service(credentials=None):

    if credentials is None:
        credentials = load_credentials()

    if credentials is None:
        raise RuntimeError(
            "YouTube is not connected."
        )

    return build(
        "youtube",
        "v3",
        credentials=credentials,
    )


# ============================================================
# GET CONNECTED CHANNEL
# ============================================================

def get_connected_channel(credentials=None):

    print("Fetching connected YouTube channel...")

    youtube = get_youtube_service(credentials)

    response = youtube.channels().list(
        part="snippet,statistics",
        mine=True,
    ).execute()

    items = response.get("items", [])

    if not items:
        raise RuntimeError(
            "No YouTube channel was found for this Google account."
        )

    channel = items[0]

    snippet = channel.get(
        "snippet",
        {}
    )

    statistics = channel.get(
        "statistics",
        {}
    )

    result = {
        "id": channel.get("id"),

        "title": snippet.get(
            "title",
            "",
        ),

        "description": snippet.get(
            "description",
            "",
        ),

        "custom_url": snippet.get(
            "customUrl",
            "",
        ),

        "thumbnail": (
            snippet
            .get("thumbnails", {})
            .get("default", {})
            .get("url", "")
        ),

        "subscriber_count": statistics.get(
            "subscriberCount",
            "0",
        ),

        "video_count": statistics.get(
            "videoCount",
            "0",
        ),

        "view_count": statistics.get(
            "viewCount",
            "0",
        ),
    }

    print("Connected YouTube channel:")
    print(json.dumps(result, indent=2))

    return result


# ============================================================
# CHECK YOUTUBE CONNECTION
# ============================================================

def is_youtube_connected():

    credentials = load_credentials()

    if credentials is None:
        return False

    try:

        if credentials.expired and credentials.refresh_token:

            from google.auth.transport.requests import Request

            credentials.refresh(
                Request()
            )

            save_credentials(credentials)

        get_connected_channel(
            credentials
        )

        return True

    except Exception as e:

        print("YouTube connection check failed:")
        print(repr(e))

        return False


# ============================================================
# DISCONNECT
# ============================================================

def disconnect_youtube():

    if TOKEN_FILE.exists():

        TOKEN_FILE.unlink()

        print("YouTube credentials deleted.")

    if OWNER_FILE.exists():
        OWNER_FILE.unlink()
        print("YouTube connection owner deleted.")

    return True


def get_youtube_owner():
    """Return the Firebase UID that owns the saved YouTube credentials."""
    if not OWNER_FILE.exists():
        return None
    try:
        return json.loads(OWNER_FILE.read_text()).get("user_id")
    except Exception as exc:
        print("Failed to load YouTube connection owner:", repr(exc))
        return None


def set_youtube_owner(user_id: str):
    OWNER_FILE.parent.mkdir(parents=True, exist_ok=True)
    OWNER_FILE.write_text(json.dumps({"user_id": user_id}))


# ============================================================
# UPLOAD VIDEO
# ============================================================

def upload_video(
    video_path: str,
    title: str,
    description: str = "",
    privacy_status: str = "private",
    tags=None,
):

    if tags is None:
        tags = []

    credentials = load_credentials()

    if credentials is None:
        raise RuntimeError(
            "YouTube is not connected."
        )

    if credentials.expired and credentials.refresh_token:

        from google.auth.transport.requests import Request

        credentials.refresh(
            Request()
        )

        save_credentials(credentials)

    youtube = get_youtube_service(
        credentials
    )

    body = {
        "snippet": {
            "title": title,
            "description": description,
            "tags": tags,
            "categoryId": "22",
        },

        "status": {
            "privacyStatus": privacy_status,
        },
    }

    media = MediaFileUpload(
        video_path,
        mimetype="video/mp4",
        chunksize=8 * 1024 * 1024,
        resumable=True,
    )

    print("Uploading video to YouTube...")

    request = youtube.videos().insert(
        part="snippet,status",
        body=body,
        media_body=media,
    )

    response = request.execute(num_retries=5)

    video_id = response.get("id")

    if not video_id:
        raise RuntimeError(
            "YouTube upload completed but no video ID was returned."
        )

    print(
        f"YouTube upload successful: {video_id}"
    )

    return {
        "video_id": video_id,
        "url": (
            f"https://www.youtube.com/watch?v={video_id}"
        ),
    }
