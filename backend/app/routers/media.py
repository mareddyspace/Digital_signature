"""Public images used inside signatures: QR codes and social icons. No sign-in (email apps fetch them)."""
import re

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import designer, extras, feedback, icons, qr
from ..config import settings
from ..db import get_db
from ..models import Employee

router = APIRouter(tags=["media"])
HEX6 = re.compile(r"^[0-9a-fA-F]{6}$")
CACHE = {"Cache-Control": "public, max-age=86400", "X-Content-Type-Options": "nosniff"}


def _color(c: str | None, default: str = "111111") -> str:
    return c if c and HEX6.match(c) else default


def _size(s: int | None, default: int = 240) -> int:
    return max(40, min(800, s or default))


@router.get("/qr/u/{payload}.png", include_in_schema=False)
def qr_link(payload: str, c: str | None = None, s: int | None = None):
    data = qr.data_of(payload)
    if data is None:
        raise HTTPException(404, "Not found")
    return Response(qr.png(data, _color(c), _size(s)), media_type="image/png", headers=CACHE)


@router.get("/qr/c/{token}.png", include_in_schema=False)
def qr_card(token: str, c: str | None = None, s: int | None = None, db: Session = Depends(get_db)):
    email = feedback.sender_of(token)
    e = db.scalar(select(Employee).where(Employee.email == email, Employee.active)) if email else None
    if e is None:
        raise HTTPException(404, "Not found")
    brand = extras.get_brand(db)
    card = qr.vcard(e.name, e.job_title, brand.company_name or settings.company_name, e.phone, e.mobile, e.email, brand.website)
    # Details can change, so cards are cached for an hour only.
    return Response(qr.png(card, _color(c), _size(s)), media_type="image/png",
                    headers={**CACHE, "Cache-Control": "public, max-age=3600"})


@router.get("/icons/glyph/{kind}/{color}/{size}.png", include_in_schema=False)
def contact_icon(kind: str, color: str, size: int):
    if kind not in icons.GLYPHS or not HEX6.match(color) or not 10 <= size <= 64:
        raise HTTPException(404, "Not found")
    return Response(icons.glyph(kind, color.lower(), size), media_type="image/png",
                    headers={**CACHE, "Cache-Control": "public, max-age=604800, immutable"})


@router.get("/greetings/{occasion}/{color}.png", include_in_schema=False)
def greeting_banner(occasion: str, color: str):
    """Occasion greeting banner in a brand colour (greetings.py). Public: email apps fetch it."""
    from .. import greetings
    if occasion not in greetings.WORDS or not HEX6.match(color):
        raise HTTPException(404, "Not found")
    return Response(greetings.banner(occasion, color.lower()), media_type="image/png",
                    headers={**CACHE, "Cache-Control": "public, max-age=604800"})


@router.get("/icons/o/{network}/{variant}/{frame}/{tile}/{size}.png", include_in_schema=False)
def official_icon(network: str, variant: str, frame: str, tile: str, size: int, db: Session = Depends(get_db)):
    """The Brand kit's official icon for a network (colour, black or white version) in a frame.

    Looked up when the email is opened, so replacing an icon in the Brand kit updates every signature
    (the HTML adds ?v=<version> so caches fetch the new one). Without an upload: SignGuard's letter mark."""
    if (network not in designer.SOCIAL_MARKS or variant not in icons.VARIANTS or frame not in icons.FRAMES
            or not HEX6.match(tile) or not 12 <= size <= 64):
        raise HTTPException(404, "Not found")
    from ..models import Asset
    uploaded = extras.icon_images(extras.get_brand(db))
    # Only the colour icon is asked for in the Brand kit; a black or white one is used if it was uploaded earlier.
    url = uploaded.get(f"{network}_{variant}", "") if variant != "colour" else ""
    url = url or uploaded.get(network, "")
    asset = db.get(Asset, url.rsplit("/img/", 1)[-1].split(".", 1)[0]) if "/img/" in url else None
    body = (icons.official(asset.data, frame, tile.lower(), size) if asset
            else icons.fallback(network, variant, frame, tile.lower(), size))
    return Response(body, media_type="image/png", headers={**CACHE, "Cache-Control": "public, max-age=86400"})


@router.get("/icons/{network}/{color}/{size}.png", include_in_schema=False)
def social_icon(network: str, color: str, size: int, shape: str = "circle", ink: str = "ffffff"):
    if (network not in designer.SOCIAL_MARKS or not HEX6.match(color) or not HEX6.match(ink)
            or not 12 <= size <= 64 or shape not in designer.ICON_SHAPES):
        raise HTTPException(404, "Not found")
    return Response(icons.png(network, color.lower(), size, shape, ink.lower()), media_type="image/png",
                    headers={**CACHE, "Cache-Control": "public, max-age=604800, immutable"})
