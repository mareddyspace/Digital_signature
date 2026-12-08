"""Emails sent from SignGuard: whether sending is set up, your sent list with delivery status, and retry."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit, mailer
from ..auth import current_user
from ..db import get_db
from ..models import Employee, SentEmail

router = APIRouter(prefix="/api/mail", tags=["mail"])


def sent_out(r: SentEmail) -> dict:
    return {"id": r.id, "sender_email": r.sender_email, "recipients": r.recipients, "cc": r.cc, "subject": r.subject,
            "source": r.source, "signature_name": r.signature_name, "verification_code": r.verification_code,
            "status": r.status, "error": r.error, "attempts": r.attempts, "created_at": r.created_at, "sent_at": r.sent_at,
            "can_retry": r.status == "failed" and bool(r.body_html), "next_attempt_at": r.next_attempt_at}


@router.get("/status")
def mail_status(_: Employee = Depends(current_user)):
    return mailer.status()


@router.get("/sent")
def sent(everyone: bool = False, db: Session = Depends(get_db), user: Employee = Depends(current_user)):
    """Your emails sent from SignGuard, newest first. Admins and auditors may see everyone's (everyone=true)."""
    q = select(SentEmail).order_by(SentEmail.id.desc()).limit(200)
    if not (everyone and user.role in ("admin", "auditor")):
        q = q.where(SentEmail.sender_email == user.email)
    return [sent_out(r) for r in db.scalars(q)]


def retry_row(db: Session, r: SentEmail, actor: str) -> SentEmail:
    sender = db.scalar(select(Employee).where(Employee.email == r.sender_email))
    mailer.deliver(r, sender.entra_object_id if sender else None)
    audit.record(db, actor, "email.sent" if r.status == "sent" else "email.send_failed", "sent_email", r.id,
                 attempt=r.attempts, error=r.error[:200])
    db.commit()
    return r


@router.post("/sent/{email_id}/retry")
def retry(email_id: int, db: Session = Depends(get_db), user: Employee = Depends(current_user)):
    """Try a failed email again (the sender, or an admin). Only from the sender's own mailbox, as before."""
    r = db.get(SentEmail, email_id)
    if r is None or (r.sender_email != user.email and user.role != "admin"):
        raise HTTPException(404, "Not found")
    if r.status != "failed" or not r.body_html:
        raise HTTPException(409, "Only a failed email can be tried again")
    return sent_out(retry_row(db, r, user.email))
