"""The feedback question in signatures: per-sender links that can't be forged for someone else.

A link is /f/<token>/<rating>, where the token is the sender's address plus a keyed signature
(HMAC with CODE_SECRET). Opening it only shows a page; the answer is stored when the recipient
presses Send, because mail security scanners open every link in an email by themselves.
"""
import base64
import hashlib
import hmac

from .config import settings

RATINGS = {"great": "Great", "ok": "OK", "poor": "Poor"}


def _sign(email: str) -> str:
    return hmac.new(settings.code_secret.encode(), f"feedback:{email.lower()}".encode(), hashlib.sha256).hexdigest()[:24]


def token_for(email: str) -> str:
    raw = base64.urlsafe_b64encode(email.lower().encode()).decode().rstrip("=")
    return f"{raw}.{_sign(email)}"


def sender_of(token: str) -> str | None:
    """The sender a token was made for, or None if it was changed."""
    try:
        raw, sig = token.split(".", 1)
        email = base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)).decode()
    except (ValueError, UnicodeDecodeError):
        return None
    return email if hmac.compare_digest(sig, _sign(email)) else None


def url_for(email: str) -> str:
    return f"{settings.base_url}/f/{token_for(email)}"


def source_hash(ip: str) -> str:
    return hmac.new(settings.code_secret.encode(), f"ip:{ip}".encode(), hashlib.sha256).hexdigest()
