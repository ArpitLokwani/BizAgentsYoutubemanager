"""Send signed-in Studio feedback to the fixed Gynee support address."""

import json
import os
from urllib.request import Request, urlopen

FEEDBACK_TO = "info@gyneeai.com"


class FeedbackUnavailable(Exception):
    pass


def send_feedback(user, improvements, likes, comments):
    api_key = os.getenv("RESEND_API_KEY", "").strip()
    if not api_key:
        raise FeedbackUnavailable("Email delivery is not configured yet.")

    sections = [
        ("What could we improve?", improvements),
        ("What do you like?", likes),
        ("Anything else?", comments),
    ]
    account = user.get("email") or user["uid"]
    lines = [f"Gynee Studio feedback from {account}"]
    lines.extend(f"{label}\n{text.strip()}" for label, text in sections if text.strip())
    payload = {
        "from": os.getenv("GYNEE_FEEDBACK_FROM") or "Gynee Studio <feedback@gyneeai.com>",
        "to": [FEEDBACK_TO],
        "subject": "New Gynee Studio feedback",
        "text": "\n\n".join(lines),
    }
    if user.get("email_verified") and user.get("email"):
        payload["reply_to"] = user["email"]

    request = Request(
        "https://api.resend.com/emails",
        data=json.dumps(payload).encode(),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "User-Agent": "GyneeStudio/1.0",
        },
        method="POST",
    )
    try:
        with urlopen(request, timeout=15) as response:
            result = json.load(response)
        if not isinstance(result, dict) or not result.get("id"):
            raise ValueError("Missing delivery receipt")
    except (OSError, ValueError) as exc:
        raise FeedbackUnavailable("We couldn't confirm email delivery. Your comments are still here.") from exc
