"""HMAC-SHA256 webhook signing: signature = HMAC(secret, f"{timestamp}.{raw_body}")."""

import hashlib
import hmac
import time

from django.conf import settings


def sign(body: bytes, *, timestamp: int | None = None, secret: str | None = None) -> dict[str, str]:
    ts = str(int(time.time()) if timestamp is None else timestamp)
    key = (secret or settings.PAYMENT_WEBHOOK_SECRET).encode()
    digest = hmac.new(key, ts.encode() + b"." + body, hashlib.sha256).hexdigest()
    return {"X-Webhook-Timestamp": ts, "X-Webhook-Signature": digest}


def verify(body: bytes, timestamp: str, signature: str, *, now: float | None = None) -> bool:
    try:
        ts = int(timestamp)
    except (TypeError, ValueError):
        return False
    current = time.time() if now is None else now
    if abs(current - ts) > settings.PAYMENT_WEBHOOK_TOLERANCE_SECONDS:
        return False
    expected = sign(body, timestamp=ts)["X-Webhook-Signature"]
    return hmac.compare_digest(expected, signature or "")
