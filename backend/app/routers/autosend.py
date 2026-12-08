"""Automatic emails: rules for people's dates and moments, festivals, scheduled emails and meeting reminders.

Occasion managers (admins, and the people an admin lists) write rules; an admin approves each rule once,
following the approval setting, and an approved, switched-on rule then runs on its own on the server, whether
or not anyone has SignGuard open. Changing an approved rule makes it a draft again. With approval "each",
every email also waits for an admin before it goes out.
"""
import hmac
from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit, autosend, automation, mailer, occasions, schedule
from ..auth import require_role
from ..config import settings
from ..db import get_db
from ..models import AutoSend, AutoSendRule, Employee, OccasionTemplate, PersonEvent, SentEmail, utcnow
from .mail import sent_out
from .occasions import manager

router = APIRouter(prefix="/api/autosend", tags=["automatic emails"])
Kind = Literal["birthday", "work_anniversary", "wedding_anniversary", "festival", "promotion", "onboarding", "achievement",
               "farewell", "custom_event", "meeting_reminder", "scheduled"]


class RuleIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    kind: Kind
    content_mode: Literal["template", "prompt"] = "template"
    template_id: int | None = None
    prompt_occasion: str = Field(default="", max_length=40)
    prompt_text: str = Field(default="", max_length=occasions.MAX_PROMPT)
    tone: str = "warm"
    language: str = "English"
    subject_hint: str = Field(default="", max_length=300)
    sender_mode: Literal["mailbox", "manager", "organiser"] = "mailbox"
    sender_email: str = Field(default="", max_length=320)
    recipient_mode: Literal["person", "person_cc_manager", "team", "everyone", "list"] = "person"
    recipients: str = Field(default="", max_length=20000)
    cc: str = Field(default="", max_length=2000)
    signature_template_id: int | None = None
    send_time: str = Field(default="09:00", pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    utc_offset_minutes: int = Field(default=330, ge=-720, le=840)
    # Scheduled emails: daily | weekdays | weekly | monthly | yearly | custom (cron).
    recurrence: str = ""
    weekdays: list[int] = Field(default_factory=list, max_length=7)
    day_of_month: int = 1
    month: int = 1
    cron: str = Field(default="", max_length=100)
    start_date: date | None = None
    end_date: date | None = None
    hours_before: int = Field(default=24, ge=1, le=168)
    external_only: bool = True
    departments: str = Field(default="", max_length=1000)
    approval: Literal["once", "each"] = "once"
    holiday_rule: Literal["send", "skip", "next", "previous"] = "send"
    weekend_days: list[int] = Field(default_factory=lambda: [5, 6], max_length=7)

    @field_validator("sender_email")
    @classmethod
    def _sender(cls, v: str) -> str:
        return v.strip().lower()


def _emails(text: str) -> list[str]:
    return autosend._list(text)


def rule_out(db: Session, r: AutoSendRule) -> dict:
    t = db.get(OccasionTemplate, r.template_id) if r.template_id else None
    recent = db.scalars(select(SentEmail).where(SentEmail.rule_id == r.id).order_by(SentEmail.id.desc()).limit(15)).all()
    return {
        "id": r.id, "name": r.name, "kind": r.kind, "kind_label": autosend.KINDS.get(r.kind, r.kind),
        "content_mode": r.content_mode, "template_id": r.template_id, "template_name": t.name if t else None,
        "template_approved": bool(t and t.status == "approved"), "prompt_occasion": r.prompt_occasion, "prompt_text": r.prompt_text,
        "tone": r.tone, "language": r.language, "subject_hint": r.subject_hint,
        "sender_mode": r.sender_mode, "sender_email": r.sender_email, "recipient_mode": r.recipient_mode,
        "recipients": r.recipients, "cc": r.cc, "signature_template_id": r.signature_template_id,
        "send_time": r.send_time, "utc_offset_minutes": r.utc_offset_minutes, "recurrence": r.recurrence, "cron": r.cron,
        "schedule_text": schedule.describe(r.cron) if r.cron else "", "start_date": r.start_date, "end_date": r.end_date,
        "hours_before": r.hours_before, "external_only": r.external_only, "departments": r.departments,
        "approval": r.approval, "holiday_rule": r.holiday_rule, "weekend_days": [int(x) for x in r.weekend_days.split(",") if x],
        "enabled": r.enabled, "status": r.status, "decision_note": r.decision_note, "created_by": r.created_by,
        "updated_by": r.updated_by, "decided_by": r.decided_by, "last_run_at": r.last_run_at, "last_error": r.last_error,
        "held": sum(1 for x in recent if x.status == "held"), "recent": [sent_out(x) for x in recent],
    }


def _check(db: Session, body: RuleIn) -> str:
    """Problems in plain words (422), and the cron expression for a scheduled email."""
    problems: list[str] = []
    cron = ""
    if body.content_mode == "template":
        t = db.get(OccasionTemplate, body.template_id) if body.template_id else None
        if t is None:
            problems.append("Choose a template")
    else:
        purpose = body.prompt_occasion or autosend.KIND_PURPOSE[body.kind]
        if purpose not in occasions.OCCASIONS:
            problems.append("Choose a prompt from the library")
        if purpose == "custom" and not body.prompt_text.strip():
            problems.append("Write the custom prompt")
        if body.tone not in occasions.TONES:
            problems.append("Unknown tone")
        if body.language not in occasions.LANGUAGES:
            problems.append("Unsupported language")
    person = body.kind in autosend.PERSON_KINDS
    if body.kind == "meeting_reminder":
        if body.sender_mode != "organiser":
            problems.append("Meeting reminders come from each meeting's organiser")
    else:
        if body.sender_mode == "organiser":
            problems.append("Only meeting reminders come from the organiser")
        if body.sender_mode == "manager" and not person:
            problems.append("\"The person's manager\" needs a rule about a person")
        # The company mailbox is needed always: it's the sender, or the fallback when someone has no manager.
        if not body.sender_email:
            problems.append("Choose the mailbox the emails come from")
        elif not db.scalar(select(Employee).where(Employee.email == body.sender_email, Employee.active)):
            problems.append(f"{body.sender_email} isn't in SignGuard's directory")
        if not person and body.recipient_mode in ("person", "person_cc_manager"):
            problems.append("Choose who receives it: everyone, departments, or a list")
        if body.recipient_mode == "list":
            listed = _emails(body.recipients)
            bad = [a for a in listed if "@" not in a or " " in a]
            if not listed:
                problems.append("Add at least one recipient")
            if bad:
                problems.append("Not email addresses: " + ", ".join(bad[:5]))
    if [a for a in _emails(body.cc) if "@" not in a]:
        problems.append("Cc must be email addresses")
    if body.signature_template_id and not autosend.signature_is_official(db, body.signature_template_id):
        problems.append("The chosen signature isn't live (approved) yet")
    if body.kind == "scheduled":
        try:
            cron = schedule.build(body.recurrence, body.send_time, body.weekdays, body.day_of_month, body.month, body.cron)
        except (schedule.CronError, ValueError) as exc:
            problems.append(str(exc))
        if body.start_date and body.end_date and body.end_date < body.start_date:
            problems.append("The end date is before the start date")
    if problems:
        raise HTTPException(422, {"problems": problems})
    return cron


def _apply(r: AutoSendRule, body: RuleIn, cron: str, actor: str) -> None:
    r.name, r.kind, r.content_mode = body.name.strip(), body.kind, body.content_mode
    r.template_id = body.template_id if body.content_mode == "template" else None
    r.prompt_occasion, r.prompt_text = body.prompt_occasion, body.prompt_text.strip()
    r.tone, r.language, r.subject_hint = body.tone, body.language, body.subject_hint.strip()
    r.sender_mode = body.sender_mode
    r.sender_email = body.sender_email if body.kind != "meeting_reminder" else ""
    r.recipient_mode, r.recipients, r.cc = body.recipient_mode, ",".join(_emails(body.recipients)), ",".join(_emails(body.cc))
    r.signature_template_id = body.signature_template_id
    r.send_time, r.utc_offset_minutes = body.send_time, body.utc_offset_minutes
    r.recurrence, r.cron = (body.recurrence, cron) if body.kind == "scheduled" else ("", "")
    r.start_date, r.end_date = body.start_date, body.end_date
    r.hours_before, r.external_only = body.hours_before, body.external_only
    r.departments = ",".join(sorted({d.strip() for d in body.departments.split(",") if d.strip()}))
    r.approval, r.holiday_rule = body.approval, body.holiday_rule
    r.weekend_days = ",".join(str(d) for d in sorted({d for d in body.weekend_days if 0 <= d <= 6}))
    r.updated_by, r.updated_at = actor, utcnow()


def _get(db: Session, rule_id: int) -> AutoSendRule:
    r = db.get(AutoSendRule, rule_id)
    if r is None:
        raise HTTPException(404, "Not found")
    return r


@router.get("/rules")
def list_rules(db: Session = Depends(get_db), _: Employee = Depends(manager)):
    return {"rules": [rule_out(db, r) for r in db.scalars(select(AutoSendRule).order_by(AutoSendRule.id))],
            "kinds": autosend.KINDS, "mail": mailer.status(), "approval_mode": automation.approval_mode(db),
            "wake_up": bool(settings.autosend_tick_secret)}


@router.post("/rules")
def create_rule(body: RuleIn, db: Session = Depends(get_db), user: Employee = Depends(manager)):
    cron = _check(db, body)
    r = AutoSendRule(created_by=user.email, status="draft", enabled=False)
    _apply(r, body, cron, user.email)
    db.add(r)
    db.flush()
    audit.record(db, user.email, "autosend.rule_created", "autosend_rule", r.id, name=r.name, kind=r.kind)
    db.commit()
    return rule_out(db, r)


@router.put("/rules/{rule_id}")
def update_rule(rule_id: int, body: RuleIn, db: Session = Depends(get_db), user: Employee = Depends(manager)):
    r = _get(db, rule_id)
    if r.status == "pending":
        raise HTTPException(409, "This rule is waiting for approval; wait for a decision first")
    cron = _check(db, body)
    _apply(r, body, cron, user.email)
    if r.status in ("approved", "rejected"):
        r.status, r.enabled = "draft", False  # nothing changed goes out without a new approval
    audit.record(db, user.email, "autosend.rule_edited", "autosend_rule", r.id)
    db.commit()
    return rule_out(db, r)


@router.delete("/rules/{rule_id}")
def delete_rule(rule_id: int, db: Session = Depends(get_db), user: Employee = Depends(manager)):
    """Cancel a rule. One that has sent emails is kept (switched off) so its history stays."""
    r = _get(db, rule_id)
    if db.scalar(select(AutoSend.id).where(AutoSend.rule_id == r.id).limit(1)) or \
            db.scalar(select(SentEmail.id).where(SentEmail.rule_id == r.id).limit(1)):
        r.enabled, r.status = False, "draft"
        for held in db.scalars(select(SentEmail).where(SentEmail.rule_id == r.id, SentEmail.status == "held")):
            held.status, held.body_html = "cancelled", ""
        audit.record(db, user.email, "autosend.rule_cancelled", "autosend_rule", r.id, kept_for_history=True)
        db.commit()
        return {"ok": True, "kept": True}
    audit.record(db, user.email, "autosend.rule_deleted", "autosend_rule", r.id, name=r.name)
    db.delete(r)
    db.commit()
    return {"ok": True, "kept": False}


@router.post("/rules/{rule_id}/submit")
def submit_rule(rule_id: int, db: Session = Depends(get_db), user: Employee = Depends(manager)):
    r = _get(db, rule_id)
    if r.status not in ("draft", "rejected"):
        raise HTTPException(409, "Only a draft can be submitted")
    if r.content_mode == "template":
        t = db.get(OccasionTemplate, r.template_id) if r.template_id else None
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
    """Pause or resume. Resuming needs an approved rule; scheduled times missed while paused aren't sent late."""
    r = _get(db, rule_id)
    if body.enabled and r.status != "approved":
        raise HTTPException(409, "Only an approved rule can be switched on")
    if body.enabled and not r.enabled:
        r.enabled_at = utcnow()
    r.enabled = body.enabled
    audit.record(db, user.email, "autosend.rule_resumed" if body.enabled else "autosend.rule_paused", "autosend_rule", r.id)
    db.commit()
    return rule_out(db, r)


@router.get("/rules/{rule_id}/upcoming")
def upcoming(rule_id: int, days: int = 30, db: Session = Depends(get_db), _: Employee = Depends(manager)):
    return autosend.upcoming(db, _get(db, rule_id), max(1, min(days, 366)))


@router.post("/rules/{rule_id}/test")
def test_email(rule_id: int, db: Session = Depends(get_db), user: Employee = Depends(manager)):
    """Send one real email, exactly as the rule would (wording, sender, signature), to you only, marked [Test].
    Works for drafts too; it isn't counted as the occasion's email."""
    r = _get(db, rule_id)
    ms = mailer.status()
    if not ms["configured"]:
        raise HTTPException(409, {"problems": [ms["help"]]})
    w, problem = autosend.wording(db, r, autosend.local_now(r, utcnow()).date())
    if w is None and r.content_mode == "template" and r.template_id:
        t = db.get(OccasionTemplate, r.template_id)  # a draft template can be tested before it's approved
        w = autosend.Wording(t.subject, t.message, t.image_url, t.image_alt, t.cta_text, t.cta_url, t.signature_template_id, t.id) if t else None
    if w is None:
        raise HTTPException(422, {"problems": [problem]})
    o, _ = autosend.sample(db, r, user)
    sender = autosend.sender_for(db, r, o.about) or user
    if r.kind == "meeting_reminder":
        sender = user  # the organiser in real use; you, for the test
    deliveries = autosend.deliveries(db, r, o) if r.kind != "meeting_reminder" else []
    values = deliveries[0][2] if deliveries else o.values
    row = autosend._record(db, r, w, sender, [user.email], [], values, None, source="test", subject_prefix="[Test] ")
    audit.record(db, user.email, "autosend.test_sent", "autosend_rule", r.id, status=row.status)
    db.commit()
    return sent_out(row)


@router.get("/held")
def held(db: Session = Depends(get_db), _: Employee = Depends(manager)):
    """Emails waiting for an admin's approval (rules set to approve each email)."""
    return [{**sent_out(x), "rule_id": x.rule_id} for x in db.scalars(select(SentEmail).where(SentEmail.status == "held").order_by(SentEmail.id))]


@router.post("/held/{email_id}")
def decide_held(email_id: int, body: DecisionIn, db: Session = Depends(get_db), user: Employee = Depends(require_role("admin"))):
    row = db.get(SentEmail, email_id)
    if row is None or row.status != "held":
        raise HTTPException(404, "Not waiting for approval")
    if body.decision == "reject":
        row.status, row.body_html, row.error = "cancelled", "", f"Not approved by {user.email}" + (f": {body.note}" if body.note else "")
    else:
        sender = db.scalar(select(Employee).where(Employee.email == row.sender_email))
        mailer.deliver(row, sender.entra_object_id if sender else None)
    audit.record(db, user.email, "email.held_approved" if body.decision == "approve" else "email.held_rejected", "sent_email", row.id,
                 status=row.status)
    db.commit()
    return sent_out(row)


@router.get("/history")
def history(rule_id: int | None = None, status: str = "", db: Session = Depends(get_db), _: Employee = Depends(manager)):
    """Delivery history of automatic emails (and tests), newest first."""
    q = select(SentEmail).where(SentEmail.source.in_(("auto", "test", "notice"))).order_by(SentEmail.id.desc()).limit(300)
    if rule_id:
        q = q.where(SentEmail.rule_id == rule_id)
    if status:
        q = q.where(SentEmail.status == status)
    return [{**sent_out(x), "rule_id": x.rule_id, "source": x.source} for x in db.scalars(q)]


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


# ---------------------------------------------------------------- people's moments (promotions, farewells...)

class EventIn(BaseModel):
    employee_id: int
    occasion: Literal["promotion", "onboarding", "achievement", "farewell", "custom_event"]
    day: date
    note: str = Field(default="", max_length=300)


def event_out(db: Session, e: PersonEvent) -> dict:
    p = db.get(Employee, e.employee_id)
    return {"id": e.id, "employee_id": e.employee_id, "name": p.name if p else "", "email": p.email if p else "",
            "occasion": e.occasion, "occasion_label": autosend.KINDS[e.occasion], "day": e.day, "note": e.note, "created_by": e.created_by}


@router.get("/events")
def list_events(db: Session = Depends(get_db), _: Employee = Depends(manager)):
    return [event_out(db, e) for e in db.scalars(select(PersonEvent).order_by(PersonEvent.day.desc()).limit(500))]


@router.post("/events")
def add_event(body: EventIn, db: Session = Depends(get_db), user: Employee = Depends(manager)):
    p = db.get(Employee, body.employee_id)
    if p is None or not p.active:
        raise HTTPException(422, {"problems": ["That person isn't in the directory"]})
    e = PersonEvent(employee_id=p.id, occasion=body.occasion, day=body.day, note=body.note.strip(), created_by=user.email)
    db.add(e)
    db.flush()
    audit.record(db, user.email, "person_event.added", "person_event", e.id, person=p.email, occasion=e.occasion, day=str(e.day))
    db.commit()
    return event_out(db, e)


@router.delete("/events/{event_id}")
def delete_event(event_id: int, db: Session = Depends(get_db), user: Employee = Depends(manager)):
    e = db.get(PersonEvent, event_id)
    if e is None:
        raise HTTPException(404, "Not found")
    audit.record(db, user.email, "person_event.deleted", "person_event", e.id)
    db.delete(e)
    db.commit()
    return {"ok": True}

