"""Fetch public metadata and available captions for a YouTube reference."""

import json
import re
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode, urlparse
from urllib.request import Request, urlopen


VIDEO_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{11}$")


def extract_youtube_video_id(url: str) -> str:
    parsed = urlparse(url.strip())
    host = (parsed.hostname or "").lower()

    if host in {"youtu.be", "www.youtu.be"}:
        video_id = parsed.path.strip("/").split("/")[0]
    elif host in {"youtube.com", "www.youtube.com", "m.youtube.com", "youtube-nocookie.com", "www.youtube-nocookie.com"}:
        if parsed.path == "/watch":
            video_id = parse_qs(parsed.query).get("v", [""])[0]
        else:
            parts = parsed.path.strip("/").split("/")
            video_id = parts[1] if len(parts) > 1 and parts[0] in {"shorts", "embed", "live"} else ""
    else:
        video_id = ""

    if not VIDEO_ID_PATTERN.fullmatch(video_id):
        raise ValueError("Enter a valid YouTube video URL.")
    return video_id


def _get_json(url: str) -> dict:
    request = Request(url, headers={"User-Agent": "GyneeStudio/1.0"})
    with urlopen(request, timeout=12) as response:
        return json.loads(response.read().decode("utf-8"))


def get_video_reference(url: str) -> dict:
    video_id = extract_youtube_video_id(url)
    metadata_url = "https://www.youtube.com/oembed?" + urlencode({
        "url": f"https://www.youtube.com/watch?v={video_id}",
        "format": "json",
    })

    try:
        metadata = _get_json(metadata_url)
    except (HTTPError, URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise ValueError("Could not read this video. It may be private, unavailable, or blocked.") from exc

    transcript = ""
    transcript_status = "unavailable"
    try:
        from youtube_transcript_api import YouTubeTranscriptApi

        fetched = YouTubeTranscriptApi().fetch(video_id)
        transcript = " ".join(
            segment.text.strip() for segment in fetched if segment.text.strip()
        )
        if transcript:
            transcript_status = "available"
    except Exception:
        # Captions are optional: the user can paste a transcript in the UI.
        pass

    return {
        "video_id": video_id,
        "url": f"https://www.youtube.com/watch?v={video_id}",
        "title": metadata.get("title", ""),
        "author": metadata.get("author_name", ""),
        "thumbnail_url": metadata.get("thumbnail_url", ""),
        "transcript": transcript,
        "transcript_status": transcript_status,
    }
