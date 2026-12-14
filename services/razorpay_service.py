"""Create fixed-price Razorpay payment links for Gynee Studio plans."""

import base64
import json
import os
import secrets
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


PLANS = {
    "basic": {"amount": 100, "name": "Basic monthly test plan"},
    "starter": {"amount": 100, "name": "Starter monthly test plan"},
    "professional": {"amount": 99900, "name": "Professional monthly plan"},
}


def create_razorpay_payment_link(plan_id: str, user_id: str, email: str = "") -> str:
    key_id = os.getenv("RAZORPAY_KEY_ID", "").strip()
    key_secret = os.getenv("RAZORPAY_KEY_SECRET", "").strip()
    if not key_id or not key_secret:
        raise RuntimeError(
            "Razorpay checkout is not configured. Add RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET to Railway."
        )

    plan = PLANS.get(plan_id)
    if not plan:
        raise ValueError("Choose a valid Gynee Studio plan.")

    frontend_url = os.getenv("GYNEE_PUBLIC_URL", "https://gyneeai.com").rstrip("/")
    payload = {
        "amount": plan["amount"],
        "currency": "INR",
        "accept_partial": False,
        "reference_id": secrets.token_hex(12),
        "description": f"Gynee Studio {plan['name']}",
        "customer": {"email": email} if email else {},
        "notify": {"sms": False, "email": False},
        "reminder_enable": False,
        "callback_url": f"{frontend_url}/payment-complete?plan={plan_id}",
        "callback_method": "get",
        "notes": {"plan_id": plan_id, "gynee_user_id": user_id},
    }
    auth_value = base64.b64encode(f"{key_id}:{key_secret}".encode()).decode()
    request = Request(
        "https://api.razorpay.com/v1/payment_links",
        data=json.dumps(payload).encode(),
        method="POST",
        headers={
            "Authorization": f"Basic {auth_value}",
            "Content-Type": "application/json",
        },
    )
    try:
        with urlopen(request, timeout=20) as response:
            result = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Razorpay could not create checkout ({exc.code}): {detail}") from exc
    except URLError as exc:
        raise RuntimeError(f"Could not reach Razorpay: {exc.reason}") from exc

    payment_url = result.get("short_url")
    if not payment_url:
        raise RuntimeError("Razorpay did not return a payment link.")
    return payment_url


def fetch_razorpay_payment(payment_id: str) -> dict:
    key_id = os.getenv("RAZORPAY_KEY_ID", "").strip()
    key_secret = os.getenv("RAZORPAY_KEY_SECRET", "").strip()
    if not key_id or not key_secret:
        raise RuntimeError("Razorpay API credentials are not configured.")
    if not payment_id.startswith("pay_") or len(payment_id) > 64:
        raise ValueError("Razorpay payment ID is invalid.")
    auth_value = base64.b64encode(f"{key_id}:{key_secret}".encode()).decode()
    request = Request(
        f"https://api.razorpay.com/v1/payments/{payment_id}",
        headers={"Authorization": f"Basic {auth_value}"},
        method="GET",
    )
    try:
        with urlopen(request, timeout=20) as response:
            return json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Razorpay payment lookup failed ({exc.code}): {detail}") from exc
    except URLError as exc:
        raise RuntimeError(f"Could not reach Razorpay: {exc.reason}") from exc
