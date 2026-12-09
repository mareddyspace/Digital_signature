"""Upload images (logos, banner images) and serve them publicly for signatures.

Email apps load signature images from a public HTTPS address, so /img/<id> needs no sign-in.
Only PNG, JPEG and GIF are accepted (what Outlook and Gmail display reliably; SVG could carry
script and is refused). The type is taken from the file's own bytes, not from what the browser says.
"""
import base64
import binascii
import hashlib
import io
import secrets
import threading
from collections import OrderedDict

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit
from ..auth import ADMIN, current_user, require_role
from ..config import settings
from ..db import get_db
from ..models import Asset, Employee

router = APIRouter()

MAX_BYTES = 512 * 1024  # signature images should be small; Gmail caps the whole signature at 10 KB of HTML, images are separate
SIGNATURES = (
    (b"\x89PNG\r\n\x1a\n", "image/png", "png"),
    (b"\xff\xd8\xff", "image/jpeg", "jpg"),
    (b"GIF87a", "image/gif", "gif"),
    (b"GIF89a", "image/gif", "gif"),
)


def sniff(data: bytes) -> tuple[str, str] | None:
    for magic, ctype, ext in SIGNATURES:
        if data.startswith(magic):
            return ctype, ext
    return None


def public_url(a: Asset) -> str:
    ext = next(e for _, c, e in SIGNATURES if c == a.content_type)
    return f"{settings.base_url}/img/{a.id}.{ext}"


def asset_out(a: Asset) -> dict:
    return {"id": a.id, "filename": a.filename, "content_type": a.content_type, "size": a.size,
            "url": public_url(a), "created_by": a.created_by, "created_at": a.created_at}


class UploadIn(BaseModel):
    filename: str = Field(min_length=1, max_length=200)
    data_base64: str = Field(min_length=4, max_length=(MAX_BYTES * 4) // 3 + 8)


@router.post("/api/assets")
def upload(body: UploadIn, db: Session = Depends(get_db), user: Employee = Depends(require_role(*ADMIN))):
    a = store_image(db, body, user.email)
    db.commit()
    return asset_out(a)


@router.post("/api/me/photo")
def upload_my_photo(body: UploadIn, db: Session = Depends(get_db), user: Employee = Depends(current_user)):
    """Employees upload their own signature photo, when an admin allows it and the directory has none."""
    from .admin import DetailsIn, _apply_details, _self_service_fields  # admin's routes own the details rules
    allowed = tuple(_self_service_fields(db))
    if "photo_url" not in allowed:
        raise HTTPException(403, "You can't change the photo here")
    a = store_image(db, body, user.email)
    db.flush()
    return _apply_details(db, user, DetailsIn(photo_url=public_url(a)), user.email, allowed)


def store_image(db: Session, body: UploadIn, actor: str) -> Asset:
    """Check and keep one uploaded image; the caller commits. The same image twice reuses the first."""
    try:
        data = base64.b64decode(body.data_base64, validate=True)
    except (binascii.Error, ValueError):
        raise HTTPException(422, "The file couldn't be read")
    if len(data) > MAX_BYTES:
        raise HTTPException(422, f"Images must be {MAX_BYTES // 1024} KB or smaller")
    kind = sniff(data)
    if kind is None:
        raise HTTPException(422, "Use a PNG, JPEG or GIF image")
    digest = hashlib.sha256(data).hexdigest()
    same = db.scalar(select(Asset).where(Asset.sha256 == digest))
    if same:  # uploading the same image twice reuses the first address
        return same
    a = Asset(id=secrets.token_hex(16), filename=body.filename.strip()[:200], content_type=kind[0],
              size=len(data), sha256=digest, data=data, created_by=actor)
    db.add(a)
    audit.record(db, actor, "asset.uploaded", "asset", a.id, filename=a.filename, size=a.size, type=a.content_type)
    return a


@router.get("/api/assets")
def list_assets(db: Session = Depends(get_db), _: Employee = Depends(require_role(*ADMIN))):
    return [asset_out(a) for a in db.scalars(select(Asset).order_by(Asset.created_at.desc()))]


_RESIZED: "OrderedDict[tuple[str, int], bytes]" = OrderedDict()
_RESIZED_LOCK = threading.Lock()


def resized(asset_id: str, data: bytes, width: int) -> bytes | None:
    """The PNG or JPEG scaled down to this width (never up), kept in memory. None when it can't be resized."""
    key = (asset_id, width)
    with _RESIZED_LOCK:
        if key in _RESIZED:
            _RESIZED.move_to_end(key)
            return _RESIZED[key]
    try:
        from PIL import Image
        img = Image.open(io.BytesIO(data))
        if img.width <= width or getattr(img, "is_animated", False):
            return None
        fmt = "PNG" if img.format == "PNG" else "JPEG"
        img = img.resize((width, max(1, round(img.height * width / img.width))), Image.LANCZOS)
        out = io.BytesIO()
        if fmt == "PNG":
            img.save(out, "PNG", optimize=True)
        else:
            img.convert("RGB").save(out, "JPEG", quality=88, optimize=True)
        body = out.getvalue()
    except Exception:  # noqa: BLE001  anything unusual: serve the original
        return None
    if len(body) >= len(data):
        return None
    with _RESIZED_LOCK:
        _RESIZED[key] = body
        while len(_RESIZED) > 200:
            _RESIZED.popitem(last=False)
    return body


@router.get("/img/{name}", include_in_schema=False)
def serve(name: str, w: int | None = None, db: Session = Depends(get_db)):
    a = db.get(Asset, name.split(".", 1)[0])
    if a is None:
        raise HTTPException(404)
    data = a.data
    # ?w=256: a smaller copy for signatures (a 128 px logo doesn't need a 1,200 px file). Widths are limited
    # to a few sizes so the cache stays small.
    if w and a.content_type in ("image/png", "image/jpeg") and 16 <= w <= 1200 and w % 8 == 0:
        data = resized(a.id, a.data, w) or a.data
    # An id never changes content, so caches may keep it for a year.
    return Response(data, media_type=a.content_type, headers={
        "Cache-Control": "public, max-age=31536000, immutable",
        "X-Content-Type-Options": "nosniff",
        "Content-Disposition": "inline",
    })
