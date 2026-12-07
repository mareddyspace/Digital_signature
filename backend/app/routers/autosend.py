"""Automatic emails: rules for birthdays, work anniversaries and meeting reminders.

Occasion managers write rules; an admin approves each one once (following the approval setting), and an
approved, switched-on rule then sends on its own. Changing an approved rule makes it a draft again.
"""
import hmac
from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit, autosend, automation, mailer
from ..auth import require_role
from ..config import settings
from ..db import get_db
from ..models import AutoSendRule, Employee, OccasionTemplate, SentEmail, utcnow
from .mail import sent_out
from .occasions import manager

router = APIRouter(prefix="/api/autosend", tags=["automatic emails"])
# Which template purpose each kind of rule uses.
KIND_OCCASION = {"birthday": "birthday", "work_anniversary": "work_anniversary", "meeting_reminder": "meeting_reminder"}


class RuleIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    kind: Literal["birthday", "work_anniversary", "meeting_reminder"]
    template_id: int
    sender_email: str = Field(default="", max_length=320)
    send_time: str = Field(default="09:00", pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    utc_offset_minutes: int = Field(default=330, ge=-720, le=840)
    hours_before: int = Field(default=24, ge=1, le=168)
    external_only: bool = True
    departments: str = Field(default="", max_length=1000)

    @field_validator("sender_email")
    @classmethod
    def _sender(cls, v: str) -> str:
        return v.strip().lower()


def rule_out(db: Session, r: AutoSendRule) -> dict:
    t = db.get(OccasionTemplate, r.template_id)
    last = db.scalars(select(SentEmail).join(autosend.AutoSend, autosend.AutoSend.sent_email_id == SentEmail.id)
                      .where(autosend.AutoSend.rule_id == r.id).order_by(SentEmail.id.desc()).limit(10)).all()
    return {
        "id": r.id, "name": r.name, "kind": r.kind, "kind_label": autosend.KINDS[r.kind], "template_id": r.template_id,
        "template_name": t.name if t else None, "template_approved": bool(t and t.status == "approved"),
        "sender_email": r.sender_email, "send_time": r.send_time, "utc_offset_minutes": r.utc_offset_minutes,
        "hours_before": r.hours_before, "external_only": r.external_only, "departments": r.departments,
        "enabled": r.enabled, "status": r.status, "decision_note": r.decision_note, "created_by": r.created_by,
        "updated_by": r.updated_by, "decided_by": r.decided_by, "last_run_at": r.last_run_at, "last_error": r.last_error,
        "recent": [sent_out(x) for x in last],
    }


def _check(db: Session, body: RuleIn) -> None:
    problems = []
    t = db.get(OccasionTemplate, body.template_id)
    if t is None or t.occasion != KIND_OCCASION[body.kind]:
        problems.append(f"Choose a {autosend.KINDS[body.kind].lower()} template")
    if body.kind != "meeting_reminder":
        if not body.sender_email:
            problems.append("Choose the company mailbox the emails come from")
        elif not db.scalar(select(Employee).where(Employee.email == body.sender_email, Employee.active)):
            problems.append(f"{body.sender_email} isn't in SignGuard's directory")
    if problems:
        raise HTTPException(422, {"problems": problems})


def _apply(r: AutoSendRule, body: RuleIn, actor: str) -> None:
    r.name, r.kind, r.template_id = body.name.strip(), body.kind, body.template_id
    r.sender_email = body.sender_email if body.kind != "meeting_reminder" else ""
    r.send_time, r.utc_offset_minutes = body.send_time, body.utc_offset_minutes
    r.hours_before, r.external_only = body.hours_before, body.external_only
    r.departments = ",".join(sorted({d.strip() for d in body.departments.split(",") if d.strip()}))
    r.updated_by, r.updated_at = actor, utcnow()


def _get(db: Session, rule_id: int) -> AutoSendRule:
    r = db.get(AutoSendRule, rule_id)
    if r is None:
        raise HTTPException(404, "Not found")
    return r


@router.get("/rules")
def list_rules(db: Session = Depends(get_db), _: Employee = Depends(manager)):
    return {"rules": [rule_out(db, r) for r in db.scalars(select(AutoSendRule).order_by(AutoSendRule.id))],
            "mail": mailer.status(), "approval_mode": automation.approval_mode(db),
            "wake_up": bool(settings.autosend_tick_secret)}


@router.post("/rules")
def create_rule(body: RuleIn, db: Session = Depends(get_db), user: Employee = Depends(manager)):
    _check(db, body)
    r = AutoSendRule(created_by=user.email, status="draft", enabled=False)
    _apply(r, body, user.email)
    db.add(r)
    db.flush()
    audit.record(db, user.email, "autosend.rule_created", "autosend_rule", r.id, name=r.name, kind=r.kind)
    db.commit()
    return rule_out(db, r)


@router.put("/rules/{rule_id}")
def update_rule(rule_id: int, body: RuleIn, db: Session = Depends(get_db), user: Employee = Depends(manager)):
    r = _get(db, rule_id)
    if r.status == "pending":
        raise HTTPException(409, "This rule is waiting for approval; withdraw it or wait for a decision")
    _check(db, body)
    _apply(r, body, user.email)
    if r.status in ("approved", "rejected"):
        r.status, r.enabled = "draft", False  # nothing changed goes out without a new approval
    audit.record(db, user.email, "autosend.rule_edited", "autosend_rule", r.id)
    db.commit()
    return rule_out(db, r)


@router.delete("/rules/{rule_id}")
def delete_rule(rule_id: int, db: Session = Depends(get_db), user: Employee = Depends(manager)):
    r = _get(db, rule_id)
    if db.scalar(select(autosend.AutoSend.id).where(autosend.AutoSend.rule_id == r.id).limit(1)):
        r.enabled, r.status = False, "draft"
        audit.record(db, user.email, "autosend.rule_switched_off", "autosend_rule", r.id, reason="has sent emails; kept for the record")
        db.commit()
        raise HTTPException(409, "This rule has sent emails, so it's kept for the record. It has been switched off.")
    audit.record(db, user.email, "autosend.rule_deleted", "autosend_rule", r.id, name=r.name)
    db.delete(r)
    db.commit()
    return {"ok": True}


@router.post("/rules/{rule_id}/submit")
def submit_rule(rule_id: int, db: Session = Depends(get_db), user: Employee = Depends(manager)):
    r = _get(db, rule_id)
    if r.status not in ("draft", "rejected"):
        raise HTTPException(409, "Only a draft can be submitted")
    t = db.get(OccasionTemplate, r.template_id)
    if not t or t.status != "approved":
        raise HTTPException(422, {"problems": ["Its template must be approved first"]})
    r.status, r.updated_by = "pending", user.email
    audit.record(db, user.email, "autosend.rule_submitted", "autosend_rule", r.id)
    if automation.approval_mode(db) == "off":
        r.status, r.decided_by = "approved", user.email
        audit.record(db, user.email, "autosend.rule_approved", "autosend_rule", r.id, note="approval switched off")
    db.commit()
    return rule_out(db, r)


class DecisionIn(BaseModel):
    decision: Literal["approve", "reject"]
    note: str = Field(default="", max_length=500)


@router.post("/rules/{rule_id}/decide")
def decide_rule(rule_id: int, body: DecisionIn, db: Session = Depends(get_db), user: Employee = Depends(require_role("admin"))):
    r = _get(db, rule_id)
    if r.status != "pending":
        raise HTTPException(409, "Nothing is waiting for approval")
    if body.decision == "approve" and automation.approval_mode(db) == "two_admins" and user.email in (r.created_by, r.updated_by):
        raise HTTPException(403, "You worked on this rule, so another admin must approve it")
    if body.decision == "reject" and not body.note.strip():
        raise HTTPException(422, {"problems": ["Say why it's rejected"]})
    r.status = "approved" if body.decision == "approve" else "rejected"
    r.decided_by, r.decision_note = user.email, body.note.strip()
    audit.record(db, user.email, f"autosend.rule_{r.status}", "autosend_rule", r.id, note=r.decision_note)
    db.commit()
    return rule_out(db, r)


class EnabledIn(BaseModel):
    enabled: bool


@router.put("/rules/{rule_id}/enabled")
def set_enabled(rule_id: int, body: EnabledIn, db: Session = Depends(get_db), user: Employee = Depends(manager)):
    """Switch an approved rule on or off (off is always allowed; on only once approved)."""
    r = _get(db, rule_id)
    if body.enabled and r.status != "approved":
        raise HTTPException(409, "Only an approved rule can be switched on")
    r.enabled = body.enabled
    audit.record(db, user.email, "autosend.rule_on" if body.enabled else "autosend.rule_off", "autosend_rule", r.id)
    db.commit()
    return rule_out(db, r)


@router.get("/rules/{rule_id}/upcoming")
def upcoming(rule_id: int, days: int = 30, db: Session = Depends(get_db), _: Employee = Depends(manager)):
    return autosend.upcoming(db, _get(db, rule_id), max(1, min(days, 366)))


@router.post("/run")
def run_now(db: Session = Depends(get_db), user: Employee = Depends(require_role("admin"))):
    """Send whatever is due now (the same as the automatic run; nothing is sent twice)."""
    out = autosend.run_due(db, force=True)
    audit.record(db, user.email, "autosend.run_now", "autosend", "", sent=out["sent"], failed=out["failed"])
    db.commit()
    return out


@router.post("/tick", include_in_schema=False)
def tick(x_signguard_tick: str = Header(default=""), db: Session = Depends(get_db)):
    """Called by a free scheduled job (GitHub Actions) every 30 minutes: wakes the server and sends what's due."""
    secret = settings.autosend_tick_secret
    if not secret or not hmac.compare_digest(x_signguard_tick, secret):
        raise HTTPException(404, "Not found")
    out = autosend.run_due(db)
    return {"sent": out["sent"], "failed": out["failed"], "rules": out["rules"]}
