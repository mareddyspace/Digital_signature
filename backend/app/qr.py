"""QR codes for signatures: a fixed link, the company website, or each person's contact card.

Image addresses are signed (HMAC with CODE_SECRET), so /qr/... can't be used as an open QR
generator for arbitrary text. The images are PNG, which every email app shows.
"""
import base64
import hashlib
import hmac
import io
from functools import lru_cache

from .config import settings


def _sig(data: str) -> str:
    return hmac.new(settings.code_secret.encode(), f"qr:{data}".encode(), hashlib.sha256).hexdigest()[:20]


def _b64(data: str) -> str:
    return base64.urlsafe_b64encode(data.encode()).decode().rstrip("=")


def data_url(data: str) -> str:
    """Signed image address for a QR code holding `data` (colour and size are added by the template)."""
    return f"{settings.base_url}/qr/u/{_b64(data)}.{_sig(data)}.png"


def signed_url(data: str, dark: str = "#111111", size: int = 240) -> str:
    return f"{data_url(data)}?c={dark.lstrip('#')}&s={size}"


def data_of(payload: str) -> str | None:
    """The text a signed payload holds, or None if it was changed."""
    try:
        raw, sig = payload.rsplit(".", 1)
        data = base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)).decode()
    except (ValueError, UnicodeDecodeError):
        return None
    return data if hmac.compare_digest(sig, _sig(data)) else None


def card_url(email: str) -> str:
    from . import feedback  # same signed per-person token as feedback links
    return f"{settings.base_url}/qr/c/{feedback.token_for(email)}.png"


def vcard(name: str, title: str, company: str, phone: str, mobile: str, email: str, website: str) -> str:
    def clean(v: str) -> str:
        return " ".join(str(v or "").replace(";", ",").split())
    lines = ["BEGIN:VCARD", "VERSION:3.0", f"FN:{clean(name)}", f"N:{';'.join(reversed(clean(name).split(' ', 1)))};;;"]
    for key, value in (("ORG", company), ("TITLE", title), ("TEL;TYPE=WORK,VOICE", phone), ("TEL;TYPE=CELL", mobile),
                       ("EMAIL;TYPE=INTERNET", email), ("URL", website)):
        if clean(value):
            lines.append(f"{key}:{clean(value)}")
    lines.append("END:VCARD")
    return "\r\n".join(lines)


@lru_cache(maxsize=512)
def png(data: str, dark: str = "111111", size: int = 240) -> bytes:
    import segno  # pure Python; in requirements.txt
    code = segno.make(data, error="m", micro=False)
    modules = code.symbol_size(border=2)[0]
    buf = io.BytesIO()
    code.save(buf, kind="png", scale=max(1, round(size / modules)), border=2, dark=f"#{dark}", light="#ffffff")
    return buf.getvalue()
