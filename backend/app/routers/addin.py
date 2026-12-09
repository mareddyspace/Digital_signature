"""The two endpoints the Outlook add-in (and the mock compose page) call."""
import json
import os
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from .. import audit, signature, verification
from ..auth import current_user
from ..db import get_db
from ..models import Employee, OccasionTemplate, Setting, Template, TemplateVersion, VerificationCode, utcnow
from .occasions import usable

router = APIRouter(prefix="/api/addin", tags=["add-in"])


class SignatureRequest(BaseModel):
    recipients: list[str] = Field(default_factory=list, max_length=500)
    message_type: Literal["new", "reply", "forward"] = "new"
    from_email: str | None = None
    previous_code: str | None = None
    # "outlook" from the add-in, "simulator" from the admin web's preview page.
    client: Literal["outlook", "simulator"] = "outlook"
    # A signature the person picked in the SignGuard panel (must be one of the admin's choices).
    choice: int | None = None
    # An occasion message inserted from the SignGuard panel: its signature is used if the template is
    # approved and shared with this person (checked here), so the check at Send keeps it.
    occasion: int | None = None


class SignatureResponse(BaseModel):
    html: str
    template_name: str | None
    policy_name: str | None
    recipient_type: str
    reason: str
    verification_code: str | None
    on_behalf_of: str | None
    warnings: list[str]
    campaign: str | None = None
    disclaimers: list[str] = []
    recipient_checks: list[dict] = []
    choices: list[dict] = []
    template_id: int | None = None
    # The approved signature's text and links: the add-in checks they're unchanged when Send is pressed.
    lock: dict = {}
    # Which SignGuard build answered, so the Outlook panel can show it.
    build: str = ""


@router.post("/signature", response_model=SignatureResponse)
def get_signature(
    body: SignatureRequest,
    db: Session = Depends(get_db),
    user: Employee = Depends(current_user),
):
    occasion = db.get(OccasionTemplate, body.occasion) if body.occasion else None
    result = signature.build(
        db, user, body.recipients, body.message_type, body.from_email, body.previous_code, source=body.client,
        choice=body.choice,
        occasion_template_id=occasion.signature_template_id if occasion and usable(occasion, user) else None,
    )
    out = {k: getattr(result, k) for k in SignatureResponse.model_fields if k not in ("build", "template_id", "lock")}
    if result.template_version_id:
        v = db.get(TemplateVersion, result.template_version_id)
        out["template_id"] = v.template_id if v else None
    return SignatureResponse(**out, lock=signature.fingerprint(out.get("html") or ""),
                             build=(os.environ.get("RENDER_GIT_COMMIT") or "local")[:7])


class SentRequest(BaseModel):
    verification_code: str
    subject: str = ""


@router.post("/sent")
def mark_sent(
    body: SentRequest,
    db: Session = Depends(get_db),
    user: Employee = Depends(current_user),
):
    row = db.get(VerificationCode, verification.normalize(body.verification_code))
    if row is None or row.sender_email != user.email:
        return {"ok": False}
    if row.sent_at is None:
        row.sent_at = utcnow()
        row.subject_hash = verification.subject_hash(body.subject) if body.subject else None
        audit.record(db, user.email, "email.sent_with_code", "code", row.code)
        db.commit()
    return {"ok": True}


# ---------------------------------------------------------------- the signature picker in the Outlook panel

@router.post("/signatures")
def my_signatures(body: SignatureRequest, db: Session = Depends(get_db), user: Employee = Depends(current_user)):
    """Every signature assigned to this person, each drawn exactly as it would go into this email, with what's
    in use now, their defaults, and which ones fit this email (colleague signatures don't go outside)."""
    current = signature.build(db, user, body.recipients, body.message_type, body.from_email, dry_run=True,
                              source="simulator", choice=body.choice)
    in_use = None
    if current.template_version_id:
        v = db.get(TemplateVersion, current.template_version_id)
        in_use = v.template_id if v else None
    rtype = current.recipient_type
    allowed = {"internal": signature.allowed_ids(db, user, "internal"), "external": signature.allowed_ids(db, user, "external")}
    rule_picks = set(signature.rule_template_ids(db, user, rtype))
    mine = signature.defaults(db, user.email)
    stars = set(_favourites(db, user.email))
    out = []
    for tid in dict.fromkeys(allowed["internal"] + allowed["external"]):
        t = db.get(Template, tid)
        fits = tid in allowed[rtype]
        html = ""
        if fits:
            html = signature.build(db, user, body.recipients, body.message_type, body.from_email, dry_run=True,
                                   source="simulator", choice=tid).html
        out.append({"id": tid, "name": t.name if t else str(tid), "description": t.description if t else "",
                    "audiences": [a for a in ("internal", "external") if tid in allowed[a]],
                    "fits_this_email": fits, "in_use": tid == in_use, "rules_pick": tid in rule_picks,
                    "default_for": [a for a in ("internal", "external") if mine.get(a) == tid], "html": html,
                    "favourite": tid in stars})
    out.sort(key=lambda x: (not x["in_use"], not x["favourite"], not x["fits_this_email"], x["name"].lower()))
    return {"recipient_type": rtype, "in_use": in_use, "defaults": mine, "signatures": out,
            "synced_at": utcnow(), "build": (os.environ.get("RENDER_GIT_COMMIT") or "local")[:7]}


class DefaultIn(BaseModel):
    recipient_type: Literal["internal", "external"]
    template_id: int | None = None


@router.put("/default")
def set_default(body: DefaultIn, db: Session = Depends(get_db), user: Employee = Depends(current_user)):
    """Your default signature for email to colleagues or to outside, among the ones assigned to you. None goes
    back to what the rules choose."""
    if body.template_id is not None and body.template_id not in signature.allowed_ids(db, user, body.recipient_type):
        raise HTTPException(422, "That signature isn't assigned to you for this kind of email")
    key = signature.DEFAULTS_PREFIX + user.email.lower()
    current = signature.defaults(db, user.email)
    current[body.recipient_type] = body.template_id
    row = db.get(Setting, key) or Setting(key=key)
    row.value, row.updated_by, row.updated_at = json.dumps(current), user.email, utcnow()
    db.add(row)
    audit.record(db, user.email, "signature.default_set", "setting", key, recipient_type=body.recipient_type, template_id=body.template_id)
    db.commit()
    return {"defaults": current}


# ---------------------------------------------------------------- favourites (Dec 2026)

FAVOURITES_PREFIX = "addin.favourites."


def _favourites(db: Session, email: str) -> list[int]:
    row = db.get(Setting, FAVOURITES_PREFIX + email.lower())
    try:
        return [int(x) for x in json.loads(row.value)] if row and row.value else []
    except (ValueError, TypeError):
        return []


class FavouriteIn(BaseModel):
    template_id: int
    favourite: bool = True


@router.put("/favourite")
def set_favourite(body: FavouriteIn, db: Session = Depends(get_db), user: Employee = Depends(current_user)):
    """Star a signature so it's listed first in the Outlook panel. Only signatures assigned to you."""
    assigned = set(signature.allowed_ids(db, user, "internal")) | set(signature.allowed_ids(db, user, "external"))
    if body.template_id not in assigned:
        raise HTTPException(422, "That signature isn't assigned to you")
    stars = [x for x in _favourites(db, user.email) if x in assigned and x != body.template_id]
    if body.favourite:
        stars.insert(0, body.template_id)
    key = FAVOURITES_PREFIX + user.email.lower()
    row = db.get(Setting, key) or Setting(key=key)
    row.value, row.updated_by, row.updated_at = json.dumps(stars[:20]), user.email, utcnow()
    db.add(row)
    db.commit()
    return {"favourites": stars}
