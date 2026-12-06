"""The two endpoints the Outlook add-in (and the mock compose page) call."""
import os
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from .. import audit, signature, verification
from ..auth import current_user
from ..db import get_db
from ..models import Employee, OccasionTemplate, TemplateVersion, VerificationCode, utcnow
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
