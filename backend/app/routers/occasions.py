"""Occasion messages: template library with approval, AI wording, preview, people's dates, calendar, scheduling.

Who can do what:
- Everyone: use approved templates shared with them, generate wording, preview, keep their own wedding
  anniversary (shared only if they choose) and opt out of the calendar, see what HR scheduled for them.
- Occasion managers (admins, plus the people an admin lists, e.g. HR): the library, people's birthdays and
  joining dates, festival/company days, the calendar and scheduling.
- Admins: approve or reject templates, choose the managers.
Prompt library: everyone's own prompt history (each generation is kept, and can be starred) and starred templates.
Sending: POST /send sends the approved message from the person's own mailbox through Microsoft Graph (mailer.py);
the Outlook panel and copying remain as other ways. Scheduled messages wait for the sender to review and send.
"""
import csv
import io
import json
from datetime import date, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from .. import audit, automation, extras, mailer, occasions, signature, verification
from ..auth import current_user, require_role
from ..config import settings
from ..db import get_db
from ..models import (AuditEvent, Employee, OccasionDay, OccasionFavourite, OccasionSchedule, OccasionTemplate, PromptRun,
                      SentEmail, Setting, Template, VerificationCode, utcnow)

router = APIRouter(prefix="/api/occasions", tags=["occasions"])
MANAGERS_KEY = "occasions.managers"


# ---------------------------------------------------------------- who

def manager_emails(db: Session) -> list[str]:
    row = db.get(Setting, MANAGERS_KEY)
    return [x for x in (row.value.split(",") if row and row.value else []) if x]


def is_manager(db: Session, user: Employee) -> bool:
    return user.role == "admin" or user.email.lower() in manager_emails(db)


def manager(db: Session = Depends(get_db), user: Employee = Depends(current_user)) -> Employee:
    if not is_manager(db, user):
        raise HTTPException(403, "Only admins and occasion managers can do this")
    return user


def _csv(value: str) -> set[str]:
    return {x.strip().lower() for x in (value or "").split(",") if x.strip()}


def can_use(t: OccasionTemplate, user: Employee) -> bool:
    """Shared with this person: by department or by name; both empty means everyone."""
    depts, people = _csv(t.departments), _csv(t.people)
    if not depts and not people:
        return True
    return (user.department or "").lower() in depts or user.email.lower() in people


def usable(t: OccasionTemplate | None, user: Employee) -> bool:
    return bool(t) and t.status == "approved" and can_use(t, user)


def _404(what: str = "Not found"):
    raise HTTPException(404, what)


# ---------------------------------------------------------------- catalogue and settings

@router.get("/catalogue")
def catalogue(db: Session = Depends(get_db), user: Employee = Depends(current_user)):
    return {
        "occasions": occasions.OCCASIONS, "tones": occasions.TONES, "languages": occasions.LANGUAGES,
        "placeholders": occasions.PLACEHOLDERS, "categories": occasions.CATEGORIES,
        "to_someone": sorted(occasions.TO_SOMEONE),
        "favourite_templates": sorted(db.scalars(select(OccasionFavourite.template_id)
                                                 .where(OccasionFavourite.employee_email == user.email))),
        "engine": "claude" if settings.anthropic_api_key else "built-in",
        "can_manage": is_manager(db, user), "can_approve": user.role == "admin",
        "approval_mode": automation.approval_mode(db),
    }


class ManagersIn(BaseModel):
    managers: list[str] = Field(default_factory=list, max_length=200)

    @field_validator("managers")
    @classmethod
    def _emails(cls, v: list[str]) -> list[str]:
        out = sorted({x.strip().lower() for x in v if x.strip()})
        bad = [x for x in out if "@" not in x or " " in x or "," in x]
        if bad:
            raise ValueError("Not email addresses: " + ", ".join(bad))
        return out


@router.get("/settings")
def get_settings(db: Session = Depends(get_db), _: Employee = Depends(manager)):
    return {"managers": manager_emails(db)}


@router.put("/settings")
def put_settings(body: ManagersIn, db: Session = Depends(get_db), user: Employee = Depends(require_role("admin"))):
    known = set(db.scalars(select(Employee.email).where(Employee.email.in_(body.managers))))
    missing = [m for m in body.managers if m not in known]
    if missing:
        raise HTTPException(422, {"problems": ["Not in SignGuard: " + ", ".join(missing)]})
    row = db.get(Setting, MANAGERS_KEY) or Setting(key=MANAGERS_KEY)
    before = manager_emails(db)
    row.value, row.updated_by, row.updated_at = ",".join(body.managers), user.email, utcnow()
    db.add(row)
    audit.record(db, user.email, "occasion.managers_changed", "setting", MANAGERS_KEY, before=before, after=body.managers)
    db.commit()
    return {"managers": body.managers}


# ---------------------------------------------------------------- templates

class Wording(BaseModel):
    subject: str = Field(default="", max_length=occasions.MAX_SUBJECT * 2)
    message: str = Field(default="", max_length=occasions.MAX_MESSAGE * 2)


class TemplateIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    occasion: str
    tone: str = "warm"
    language: str = Field(default="English", max_length=40)
    subject: str = Field(default="", max_length=occasions.MAX_SUBJECT * 2)
    message: str = Field(default="", max_length=occasions.MAX_MESSAGE * 2)
    variants: list[Wording] = Field(default_factory=list, max_length=3)
    signature_template_id: int | None = None
    image_url: str = Field(default="", max_length=500)
    image_alt: str = Field(default="", max_length=200)
    cta_text: str = Field(default="", max_length=60)
    cta_url: str = Field(default="", max_length=500)
    departments: str = Field(default="", max_length=1000)
    people: str = Field(default="", max_length=20000)

    @field_validator("occasion")
    @classmethod
    def _occasion(cls, v: str) -> str:
        if v not in occasions.OCCASIONS:
            raise ValueError("Unknown occasion")
        return v

    @field_validator("tone")
    @classmethod
    def _tone(cls, v: str) -> str:
        if v not in occasions.TONES:
            raise ValueError("Unknown tone")
        return v

    @field_validator("image_url", "cta_url")
    @classmethod
    def _url(cls, v: str) -> str:
        v = v.strip()
        # https, or an image uploaded to SignGuard (http://localhost while running on a PC).
        if v and not (v.lower().startswith("https://") or v.startswith((f"{settings.base_url}/img/", f"{settings.base_url}/greetings/"))):
            raise ValueError("Use an https:// address")
        return v

    @field_validator("people")
    @classmethod
    def _people(cls, v: str) -> str:
        items = sorted(_csv(v))
        bad = [x for x in items if "@" not in x or " " in x]
        if bad:
            raise ValueError("Not email addresses: " + ", ".join(bad[:5]))
        return ",".join(items)


def _variants(t: OccasionTemplate) -> list[dict]:
    try:
        data = json.loads(t.variants or "[]")
    except ValueError:
        return []
    return [v for v in data if isinstance(v, dict)][:3]


def _uses(db: Session) -> dict[str, int]:
    rows = db.execute(select(AuditEvent.target_id, func.count()).where(AuditEvent.action == "occasion.used")
                      .group_by(AuditEvent.target_id)).all()
    return {str(k): n for k, n in rows}


def template_out(db: Session, t: OccasionTemplate, uses: dict[str, int] | None = None) -> dict:
    sig = db.get(Template, t.signature_template_id) if t.signature_template_id else None
    return {
        "id": t.id, "name": t.name, "occasion": t.occasion, "occasion_label": occasions.OCCASIONS.get(t.occasion, t.occasion),
        "tone": t.tone, "language": t.language, "subject": t.subject, "message": t.message, "variants": _variants(t),
        "signature_template_id": t.signature_template_id, "signature_name": sig.name if sig else None,
        "signature_live": bool(sig and sig.live_version_id),
        "image_url": t.image_url, "image_alt": t.image_alt, "cta_text": t.cta_text, "cta_url": t.cta_url,
        "departments": t.departments, "people": t.people, "status": t.status, "decision_note": t.decision_note,
        "created_by": t.created_by, "updated_by": t.updated_by, "submitted_by": t.submitted_by,
        "decided_by": t.decided_by, "created_at": t.created_at, "updated_at": t.updated_at, "decided_at": t.decided_at,
        "uses": (uses if uses is not None else _uses(db)).get(str(t.id), 0),
    }


def _apply(db: Session, t: OccasionTemplate, body: TemplateIn) -> list[str]:
    if body.signature_template_id and not db.get(Template, body.signature_template_id):
        raise HTTPException(422, {"problems": ["That signature doesn't exist"]})
    subject, message, fixes = occasions.tidy(body.subject, body.message)
    variants = []
    for v in body.variants:
        s, m, f = occasions.tidy(v.subject, v.message)
        if s or m:
            variants.append({"subject": s, "message": m})
            fixes += [x for x in f if x not in fixes]
    t.name, t.occasion, t.tone, t.language = body.name.strip(), body.occasion, body.tone, body.language.strip() or "English"
    t.subject, t.message, t.variants = subject, message, json.dumps(variants)
    t.signature_template_id = body.signature_template_id
    t.image_url, t.image_alt = body.image_url, body.image_alt.strip()
    t.cta_text, t.cta_url = body.cta_text.strip(), body.cta_url
    t.departments = ",".join(sorted({d.strip() for d in body.departments.split(",") if d.strip()}))
    t.people = body.people
    return fixes


@router.get("/templates")
def list_templates(occasion: str | None = None, db: Session = Depends(get_db), user: Employee = Depends(current_user)):
    """Managers see the whole library; everyone else sees the approved templates shared with them."""
    q = select(OccasionTemplate).order_by(OccasionTemplate.occasion, OccasionTemplate.name)
    if occasion:
        q = q.where(OccasionTemplate.occasion == occasion)
    rows = db.scalars(q).all()
    if not is_manager(db, user):
        rows = [t for t in rows if usable(t, user)]
    uses = _uses(db)
    return [template_out(db, t, uses) for t in rows]


@router.get("/templates/{template_id}")
def get_template(template_id: int, db: Session = Depends(get_db), user: Employee = Depends(current_user)):
    t = db.get(OccasionTemplate, template_id)
    if t is None or not (is_manager(db, user) or usable(t, user)):
        _404()
    return template_out(db, t)


@router.post("/templates")
def create_template(body: TemplateIn, db: Session = Depends(get_db), user: Employee = Depends(manager)):
    t = OccasionTemplate(created_by=user.email, updated_by=user.email, status="draft")
    fixes = _apply(db, t, body)
    db.add(t)
    db.flush()
    audit.record(db, user.email, "occasion.template_created", "occasion_template", t.id, name=t.name, occasion=t.occasion)
    db.commit()
    return {**template_out(db, t), "fixes": fixes}


@router.put("/templates/{template_id}")
def update_template(template_id: int, body: TemplateIn, db: Session = Depends(get_db), user: Employee = Depends(manager)):
    t = db.get(OccasionTemplate, template_id) or _404()
    if t.status == "pending":
        raise HTTPException(409, "This template is waiting for approval. Withdraw it to make changes.")
    was = t.status
    fixes = _apply(db, t, body)
    # A change to an approved (or rejected) template is a new draft: it isn't used again until approved.
    t.status, t.updated_by, t.updated_at, t.decision_note = "draft", user.email, utcnow(), ""
    t.submitted_by = t.decided_by = ""
    t.decided_at = None
    audit.record(db, user.email, "occasion.template_changed", "occasion_template", t.id, was=was)
    db.commit()
    return {**template_out(db, t), "fixes": fixes}


@router.post("/templates/starters")
def add_starters(db: Session = Depends(get_db), user: Employee = Depends(manager)):
    """Add the starter library: one draft template per occasion, with wording, a greeting banner in the brand
    colour and a button where it fits. Drafts only: each still needs approval. Skips any already added."""
    brand = extras.get_brand(db)
    colour = (brand.primary_color or "#2878d0").lstrip("#").lower()
    colour = colour if len(colour) == 6 and all(c in "0123456789abcdef" for c in colour) else "2878d0"
    have = set(db.scalars(select(OccasionTemplate.name)))
    added = []
    for item in occasions.starters(settings.base_url, colour, brand.website or ""):
        if item["name"] in have:
            continue
        t = OccasionTemplate(created_by=user.email, updated_by=user.email, status="draft")
        _apply(db, t, TemplateIn(**item))
        db.add(t)
        db.flush()
        added.append(t)
    if added:
        audit.record(db, user.email, "occasion.starters_added", "occasion_template", "", count=len(added),
                     names=[t.name for t in added])
    db.commit()
    return {"added": [template_out(db, t) for t in added],
            "skipped": len(occasions.starters(settings.base_url, colour, brand.website or "")) - len(added)}


@router.post("/templates/{template_id}/duplicate")
def duplicate_template(template_id: int, db: Session = Depends(get_db), user: Employee = Depends(manager)):
    src = db.get(OccasionTemplate, template_id) or _404()
    names = set(db.scalars(select(OccasionTemplate.name)))
    name, n = f"{src.name} (copy)", 2
    while name in names:
        name, n = f"{src.name} (copy {n})", n + 1
    t = OccasionTemplate(
        name=name[:200], occasion=src.occasion, tone=src.tone, language=src.language, subject=src.subject,
        message=src.message, variants=src.variants, signature_template_id=src.signature_template_id,
        image_url=src.image_url, image_alt=src.image_alt, cta_text=src.cta_text, cta_url=src.cta_url,
        departments=src.departments, people=src.people, status="draft", created_by=user.email, updated_by=user.email,
    )
    db.add(t)
    db.flush()
    audit.record(db, user.email, "occasion.template_duplicated", "occasion_template", t.id, source=src.id)
    db.commit()
    return template_out(db, t)


@router.delete("/templates/{template_id}")
def delete_template(template_id: int, db: Session = Depends(get_db), user: Employee = Depends(manager)):
    t = db.get(OccasionTemplate, template_id) or _404()
    waiting = db.scalar(select(func.count()).select_from(OccasionSchedule).where(
        OccasionSchedule.template_id == t.id, OccasionSchedule.status == "scheduled"))
    if waiting:
        raise HTTPException(409, f"{waiting} scheduled message(s) use this template. Remove them first.")
    if db.scalar(select(func.count()).select_from(OccasionSchedule).where(OccasionSchedule.template_id == t.id)) or \
            db.scalar(select(func.count()).select_from(OccasionDay).where(OccasionDay.template_id == t.id)):
        raise HTTPException(409, "This template has history (calendar days or past messages). Edit it instead of deleting.")
    audit.record(db, user.email, "occasion.template_deleted", "occasion_template", t.id, name=t.name)
    db.execute(delete(OccasionFavourite).where(OccasionFavourite.template_id == t.id))
    db.delete(t)
    db.commit()
    return {"ok": True}


@router.post("/templates/{template_id}/submit")
def submit_template(template_id: int, db: Session = Depends(get_db), user: Employee = Depends(manager)):
    t = db.get(OccasionTemplate, template_id) or _404()
    if t.status not in ("draft", "rejected"):
        raise HTTPException(409, "Only a draft can be submitted")
    found = occasions.problems(t.subject, t.message)
    for i, v in enumerate(_variants(t), 1):
        found += [f"Variation {i}: {p}" for p in occasions.problems(v.get("subject", ""), v.get("message", ""))]
    if bool(t.cta_text) != bool(t.cta_url):
        found.append("The button needs both its text and its link")
    if t.image_url and not t.image_alt:
        found.append("Describe the greeting image (alt text) for people who can't see it")
    if t.signature_template_id:
        sig = db.get(Template, t.signature_template_id)
        if not sig or not sig.live_version_id:
            found.append("The chosen signature isn't live yet; approve it first or choose another")
    if found:
        raise HTTPException(422, {"problems": found})
    t.status, t.submitted_by, t.updated_at = "pending", user.email, utcnow()
    audit.record(db, user.email, "occasion.template_submitted", "occasion_template", t.id)
    if automation.approval_mode(db) == "off":
        _decide(db, t, "approve", user.email, "approval switched off")
    db.commit()
    return template_out(db, t)


@router.post("/templates/{template_id}/withdraw")
def withdraw_template(template_id: int, db: Session = Depends(get_db), user: Employee = Depends(manager)):
    t = db.get(OccasionTemplate, template_id) or _404()
    if t.status != "pending":
        raise HTTPException(409, "Nothing is waiting for approval")
    if user.email not in (t.submitted_by, t.updated_by, t.created_by) and user.role != "admin":
        raise HTTPException(403, "Only the author or an admin can withdraw this")
    t.status = "draft"
    audit.record(db, user.email, "occasion.template_withdrawn", "occasion_template", t.id)
    db.commit()
    return template_out(db, t)


class DecisionIn(BaseModel):
    decision: Literal["approve", "reject"]
    note: str = Field(default="", max_length=500)


def _decide(db: Session, t: OccasionTemplate, decision: str, actor: str, note: str) -> None:
    t.status = "approved" if decision == "approve" else "rejected"
    t.decided_by, t.decided_at, t.decision_note = actor, utcnow(), note
    audit.record(db, actor, f"occasion.template_{'approved' if decision == 'approve' else 'rejected'}",
                 "occasion_template", t.id, note=note)


@router.post("/templates/{template_id}/decide")
def decide_template(template_id: int, body: DecisionIn, db: Session = Depends(get_db),
                    user: Employee = Depends(require_role("admin"))):
    t = db.get(OccasionTemplate, template_id) or _404()
    if t.status != "pending":
        raise HTTPException(409, "Nothing is waiting for approval")
    # Two-admin mode: nobody approves a template they wrote, last changed or submitted.
    if body.decision == "approve" and automation.approval_mode(db) == "two_admins" and \
            user.email in (t.created_by, t.updated_by, t.submitted_by):
        raise HTTPException(403, "You worked on this template, so another admin must approve it")
    if body.decision == "reject" and not body.note.strip():
        raise HTTPException(422, {"problems": ["Say why it's rejected, so the author can fix it"]})
    _decide(db, t, body.decision, user.email, body.note.strip())
    db.commit()
    return template_out(db, t)


@router.get("/signatures")
def signatures(db: Session = Depends(get_db), _: Employee = Depends(manager)):
    """Signatures that can go under an occasion message (only live ones can be used)."""
    return [{"id": t.id, "name": t.name, "live": bool(t.live_version_id)}
            for t in db.scalars(select(Template).order_by(Template.name))]


class ImageIn(BaseModel):
    filename: str = Field(min_length=1, max_length=200)
    data_base64: str = Field(min_length=4, max_length=(512 * 1024 * 4) // 3 + 8)


@router.post("/images")
def upload_image(body: ImageIn, db: Session = Depends(get_db), user: Employee = Depends(manager)):
    """Greeting images for occasion templates (same checks and storage as other uploads)."""
    from . import assets  # PNG, JPEG or GIF only, up to 512 KB

    a = assets.store_image(db, assets.UploadIn(filename=body.filename, data_base64=body.data_base64), user.email)
    db.commit()
    return assets.asset_out(a)


# ---------------------------------------------------------------- wording and preview

class GenerateIn(BaseModel):
    occasion: str
    tone: str = "warm"
    language: str = Field(default="English", max_length=40)
    count: int = Field(default=3, ge=1, le=3)
    notes: str = Field(default="", max_length=500)
    # The person's own instructions, for occasion "custom".
    prompt: str = Field(default="", max_length=occasions.MAX_PROMPT)

    @field_validator("occasion")
    @classmethod
    def _occasion(cls, v: str) -> str:
        if v not in occasions.OCCASIONS:
            raise ValueError("Unknown purpose")
        return v

    @field_validator("language")
    @classmethod
    def _language(cls, v: str) -> str:
        if v not in occasions.LANGUAGES:
            raise ValueError("Unsupported language")
        return v


def run_out(r: PromptRun) -> dict:
    try:
        variants = [v for v in json.loads(r.variants or "[]") if isinstance(v, dict)]
    except ValueError:
        variants = []
    return {"id": r.id, "occasion": r.occasion, "occasion_label": occasions.OCCASIONS.get(r.occasion, r.occasion),
            "tone": r.tone, "language": r.language, "prompt": r.prompt, "notes": r.notes, "engine": r.engine,
            "variants": variants, "favourite": r.favourite, "created_at": r.created_at}


HISTORY_KEEP = 50  # per person; starred runs are always kept


@router.post("/generate")
def generate(body: GenerateIn, db: Session = Depends(get_db), user: Employee = Depends(current_user)):
    """Wording for a purpose (or the person's own prompt). Every run goes into their prompt history."""
    if body.occasion == "custom" and not body.prompt.strip():
        raise HTTPException(422, {"problems": ["Describe what to write"]})
    out = occasions.generate(body.occasion, body.tone, body.language, body.count, body.notes, body.prompt.strip())
    run = PromptRun(employee_email=user.email, occasion=body.occasion, tone=body.tone if body.tone in occasions.TONES else "warm",
                    language=body.language, prompt=body.prompt.strip(), notes=body.notes.strip(), engine=out["engine"],
                    variants=json.dumps([{"subject": v["subject"], "message": v["message"]} for v in out["variants"]]))
    db.add(run)
    db.flush()
    old = db.scalars(select(PromptRun.id).where(PromptRun.employee_email == user.email, PromptRun.favourite.is_(False))
                     .order_by(PromptRun.id.desc()).offset(HISTORY_KEEP)).all()
    if old:
        db.execute(delete(PromptRun).where(PromptRun.id.in_(old)))
    db.commit()
    return {**out, "run_id": run.id}


@router.get("/history")
def history(favourites: bool = False, db: Session = Depends(get_db), user: Employee = Depends(current_user)):
    """Your own prompt history: starred first, then newest (only yours: nobody else sees what you asked for)."""
    q = select(PromptRun).where(PromptRun.employee_email == user.email)
    if favourites:
        q = q.where(PromptRun.favourite.is_(True))
    return [run_out(r) for r in db.scalars(q.order_by(PromptRun.favourite.desc(), PromptRun.id.desc()).limit(HISTORY_KEEP))]


class FavouriteIn(BaseModel):
    favourite: bool


def _own_run(db: Session, run_id: int, user: Employee) -> PromptRun:
    r = db.get(PromptRun, run_id)
    if r is None or r.employee_email != user.email:
        _404()
    return r


@router.put("/history/{run_id}/favourite")
def favourite_run(run_id: int, body: FavouriteIn, db: Session = Depends(get_db), user: Employee = Depends(current_user)):
    r = _own_run(db, run_id, user)
    r.favourite = body.favourite
    db.commit()
    return run_out(r)


@router.delete("/history/{run_id}")
def delete_run(run_id: int, db: Session = Depends(get_db), user: Employee = Depends(current_user)):
    db.delete(_own_run(db, run_id, user))
    db.commit()
    return {"ok": True}


@router.put("/templates/{template_id}/favourite")
def favourite_template(template_id: int, body: FavouriteIn, db: Session = Depends(get_db), user: Employee = Depends(current_user)):
    """Star a template you can use (or, for managers, any template) so it's listed first."""
    t = db.get(OccasionTemplate, template_id)
    if t is None or not (usable(t, user) or is_manager(db, user)):
        _404("Template not found")
    row = db.get(OccasionFavourite, (user.email, t.id))
    if body.favourite and row is None:
        db.add(OccasionFavourite(employee_email=user.email, template_id=t.id))
    elif not body.favourite and row is not None:
        db.delete(row)
    db.commit()
    return {"template_id": t.id, "favourite": body.favourite}


class ComposeIn(BaseModel):
    template_id: int | None = None
    # The person's own edits; when empty the template's wording is used.
    subject: str | None = Field(default=None, max_length=occasions.MAX_SUBJECT * 2)
    message: str | None = Field(default=None, max_length=occasions.MAX_MESSAGE * 2)
    # Without a template (trying wording out): the occasion decides only the date and years.
    occasion: str | None = None
    honoree_id: int | None = None
    honoree_name: str = Field(default="", max_length=200)
    honoree_title: str = Field(default="", max_length=200)
    honoree_department: str = Field(default="", max_length=200)
    occasion_date: date | None = None
    years: int | None = Field(default=None, ge=0, le=80)
    festival_name: str = Field(default="", max_length=100)
    recipients: list[str] = Field(default_factory=list, max_length=500)
    message_type: Literal["new", "reply", "forward"] = "new"
    from_email: str | None = None
    schedule_id: int | None = None
    # Another signature the person picked: only one of the admin's Outlook choices for this kind of email.
    choice: int | None = None


def _values(db: Session, user: Employee, body: ComposeIn, occasion: str, schedule: OccasionSchedule | None) -> dict[str, str]:
    brand = extras.get_brand(db)
    honoree = None
    hid = body.honoree_id or (schedule.honoree_id if schedule else None)
    if hid:
        honoree = db.get(Employee, hid)
        if honoree is None or not honoree.active:
            raise HTTPException(422, {"problems": ["That person isn't in the directory"]})
    name = body.honoree_name.strip() or (honoree.name if honoree else "") or (schedule.honoree_name if schedule else "")
    today = date.today()
    when = body.occasion_date
    years = body.years
    if honoree and when is None:
        for ev in occasions.person_events(honoree, today, occasions.window(today, 366)):
            if ev["occasion"] == occasion:
                when, years = ev["date"], years if years is not None else ev.get("years")
                break
    if schedule and when is None:
        when = schedule.day
    if years is None and honoree and honoree.joined_on and occasion == "work_anniversary":
        years = (when or today).year - honoree.joined_on.year
    return {
        "honoree_name": name, "honoree_first_name": occasions.first_name(name),
        "honoree_title": body.honoree_title.strip() or (honoree.job_title if honoree else ""),
        "honoree_department": body.honoree_department.strip() or (honoree.department if honoree else ""),
        "occasion_date": occasions.date_label(when or today), "years": str(years) if years else "",
        "festival_name": body.festival_name.strip(),
        "sender_name": user.name, "sender_first_name": occasions.first_name(user.name), "sender_title": user.job_title,
        "company": brand.company_name or settings.company_name,
    }


@router.post("/compose")
def compose(body: ComposeIn, db: Session = Depends(get_db), user: Employee = Depends(current_user)):
    """The filled-in subject, the message block and the signature that goes under it. Changes nothing:
    the Outlook panel inserts the result into the email being written, and the person sends it."""
    t = None
    schedule = None
    if body.schedule_id:
        schedule = db.get(OccasionSchedule, body.schedule_id)
        if schedule is None or (schedule.sender_email != user.email and not is_manager(db, user)):
            _404()
    template_id = body.template_id or (schedule.template_id if schedule else None)
    if template_id:
        t = db.get(OccasionTemplate, template_id)
        # Managers may preview drafts; using one needs it approved and shared with you.
        if t is None or not (usable(t, user) or is_manager(db, user)):
            _404("Template not found")
    occasion = t.occasion if t else (body.occasion if body.occasion in occasions.OCCASIONS else "congratulations")
    subject, message, fixes = occasions.tidy(
        body.subject if body.subject is not None else (t.subject if t else ""),
        body.message if body.message is not None else (t.message if t else ""))
    values = _values(db, user, body, occasion, schedule)
    brand = extras.get_brand(db)
    block = occasions.message_html(
        message, values, image_url=t.image_url if t else "", image_alt=t.image_alt if t else "",
        cta_text=t.cta_text if t else "", cta_url=t.cta_url if t else "",
        font=brand.font_family, color=brand.primary_color)
    # A signature the person picked wins over the template's own (build allows only the admin's choices).
    sig = signature.build(db, user, body.recipients, body.message_type, body.from_email, dry_run=True,
                          source="simulator", choice=body.choice,
                          occasion_template_id=t.signature_template_id if t and not body.choice else None)
    warnings = list(sig.warnings)
    blocking = occasions.blocking(subject, message, values)
    if t and t.status != "approved":
        blocking.append(f"This template is {t.status}; it can't go into an email until it's approved")
    if body.choice and sig.template_name and body.choice not in [c["id"] for c in sig.choices]:
        warnings.append("That signature isn't one of your choices for this email, so the usual one is used.")
    return {
        "template_id": t.id if t else None, "occasion": occasion, "usable": usable(t, user) if t else False,
        "subject": occasions.fill(subject, values), "message": occasions.fill(message, values),
        "raw_subject": subject, "raw_message": message, "values": values,
        "message_html": block, "signature_html": sig.html, "signature_template": sig.template_name,
        "html": f"{block}<br>{sig.html}", "fixes": fixes, "warnings": warnings,
        # Checked before it goes into an email: the panel won't insert while anything is listed here.
        "blocking": blocking, "ready": not blocking and bool(sig.html),
        "recipient_type": sig.recipient_type, "choices": sig.choices,
    }


class SendIn(ComposeIn):
    cc: list[str] = Field(default_factory=list, max_length=100)
    # The prompt-library run the wording came from (your own), for the record.
    run_id: int | None = None


def _emails(values: list[str], what: str) -> list[str]:
    out = list(dict.fromkeys(v.strip().lower() for v in values if v.strip()))
    bad = [v for v in out if not occasions_email(v)]
    if bad:
        raise HTTPException(422, {"problems": [f"Not email addresses in {what}: " + ", ".join(bad[:5])]})
    return out


def occasions_email(v: str) -> bool:
    import re
    return bool(re.fullmatch(r"[^@\s,;<>]+@[^@\s,;<>]+\.[a-z]{2,}", v))


@router.post("/send")
def send(body: SendIn, db: Session = Depends(get_db), user: Employee = Depends(current_user)):
    """Send the message from your own mailbox: subject, message, then your signature (with a verification code
    for outside recipients). The same checks as the preview must pass first. Microsoft's answer is recorded:
    "sent" only when Microsoft accepted it; otherwise "failed" with the reason, and it can be retried."""
    ms = mailer.status()
    if not ms["configured"]:
        raise HTTPException(409, {"problems": [ms["help"]]})
    to = _emails(body.recipients, "To")
    cc = _emails(body.cc, "Cc")
    if not to:
        raise HTTPException(422, {"problems": ["Add at least one recipient"]})
    body.recipients, body.from_email = to + cc, None  # only ever from your own mailbox
    ready = compose(body, db, user)
    if not ready["ready"]:
        raise HTTPException(422, {"problems": ready["blocking"] or ["No signature applies to this email"]})
    t = db.get(OccasionTemplate, ready["template_id"]) if ready["template_id"] else None
    sig = signature.build(db, user, to + cc, body.message_type, None, dry_run=False, source="signguard", choice=body.choice,
                          occasion_template_id=t.signature_template_id if t and not body.choice else None)
    run = db.get(PromptRun, body.run_id) if body.run_id else None
    row = SentEmail(sender_email=user.email, recipients=",".join(to), cc=",".join(cc), subject=ready["subject"][:300],
                    body_html=f'{ready["message_html"]}<br>{sig.html}', source="occasion", template_id=t.id if t else None,
                    run_id=run.id if run and run.employee_email == user.email else None,
                    signature_name=sig.template_name or "", verification_code=sig.verification_code or "")
    db.add(row)
    db.flush()
    mailer.deliver(row, user.entra_object_id)
    if row.status == "sent":
        code = db.get(VerificationCode, row.verification_code) if row.verification_code else None
        if code and code.sent_at is None:
            code.sent_at, code.subject_hash = utcnow(), verification.subject_hash(row.subject)
        if body.schedule_id:
            s = db.get(OccasionSchedule, body.schedule_id)
            if s and s.sender_email == user.email and s.status == "scheduled":
                s.status, s.done_at = "used", utcnow()
        audit.record(db, user.email, "occasion.used" if t else "prompt.used", "occasion_template" if t else "prompt_run",
                     t.id if t else (row.run_id or ""), sent_email=row.id)
    audit.record(db, user.email, "email.sent" if row.status == "sent" else "email.send_failed", "sent_email", row.id,
                 recipients=len(to) + len(cc), error=row.error[:200])
    db.commit()
    from .mail import sent_out
    return sent_out(row)


class PreviewIn(BaseModel):
    template: TemplateIn
    honoree_id: int | None = None
    honoree_name: str = Field(default="", max_length=200)
    festival_name: str = Field(default="", max_length=100)
    recipients: list[str] = Field(default_factory=list, max_length=50)


@router.post("/preview")
def preview(body: PreviewIn, db: Session = Depends(get_db), user: Employee = Depends(manager)):
    """What a template being edited looks like, before it's saved. Nothing is stored."""
    t = OccasionTemplate(created_by=user.email)
    fixes = _apply(db, t, body.template)  # transient: never added to the session
    req = ComposeIn(honoree_id=body.honoree_id, honoree_name=body.honoree_name, festival_name=body.festival_name,
                    recipients=body.recipients)
    values = _values(db, user, req, t.occasion, None)
    brand = extras.get_brand(db)
    block = occasions.message_html(t.message, values, image_url=t.image_url, image_alt=t.image_alt,
                                   cta_text=t.cta_text, cta_url=t.cta_url, font=brand.font_family, color=brand.primary_color)
    sig = signature.build(db, user, body.recipients, "new", dry_run=True, source="simulator",
                          occasion_template_id=t.signature_template_id)
    return {"subject": occasions.fill(t.subject, values), "message": occasions.fill(t.message, values),
            "message_html": block, "signature_html": sig.html, "html": f"{block}<br>{sig.html}",
            "fixes": fixes, "warnings": sig.warnings, "values": values}


class UsedIn(BaseModel):
    template_id: int | None = None
    schedule_id: int | None = None
    run_id: int | None = None


@router.post("/used")
def mark_used(body: UsedIn, db: Session = Depends(get_db), user: Employee = Depends(current_user)):
    """The Outlook panel put an occasion message into an email (the person still decides to send it).
    Without a template (their own words or a prompt from their history) it's recorded against the prompt."""
    if body.template_id is None:
        run = _own_run(db, body.run_id, user) if body.run_id else None
        audit.record(db, user.email, "prompt.used", "prompt_run", run.id if run else "", occasion=run.occasion if run else "")
        db.commit()
        return {"ok": True}
    t = db.get(OccasionTemplate, body.template_id)
    if not usable(t, user):
        _404("Template not found")
    if body.schedule_id:
        s = db.get(OccasionSchedule, body.schedule_id)
        if s and s.sender_email == user.email and s.status == "scheduled":
            s.status, s.done_at = "used", utcnow()
    audit.record(db, user.email, "occasion.used", "occasion_template", t.id, schedule=body.schedule_id)
    db.commit()
    return {"ok": True}


# ---------------------------------------------------------------- people (for choosing who a message is about)

@router.get("/people")
def people(q: str = "", db: Session = Depends(get_db), _: Employee = Depends(current_user)):
    query = select(Employee).where(Employee.active).order_by(Employee.name).limit(20)
    if q.strip():
        like = f"%{q.strip().lower()}%"
        query = query.where(or_(func.lower(Employee.name).like(like), func.lower(Employee.email).like(like)))
    return [{"id": e.id, "name": e.name, "email": e.email, "job_title": e.job_title, "department": e.department}
            for e in db.scalars(query)]


# ---------------------------------------------------------------- dates

def _month_day(v: str) -> str:
    v = (v or "").strip()
    if not occasions.valid_md(v):
        raise ValueError("Use MM-DD, e.g. 03-14")
    return v


class PersonDatesIn(BaseModel):
    birthday: str = ""
    joined_on: date | None = None

    @field_validator("birthday")
    @classmethod
    def _md(cls, v: str) -> str:
        return _month_day(v)


class MyDatesIn(BaseModel):
    wedding_anniversary: str = ""
    wedding_shared: bool = False
    celebrate: bool = True

    @field_validator("wedding_anniversary")
    @classmethod
    def _md(cls, v: str) -> str:
        return _month_day(v)


def dates_out(e: Employee) -> dict:
    return {"id": e.id, "name": e.name, "email": e.email, "department": e.department, "job_title": e.job_title,
            "birthday": e.birthday, "joined_on": e.joined_on, "celebrate": e.celebrate,
            # HR sees the wedding anniversary only when the person shared it.
            "wedding_anniversary": e.wedding_anniversary if e.wedding_shared else ""}


@router.get("/dates")
def list_dates(db: Session = Depends(get_db), _: Employee = Depends(manager)):
    return [dates_out(e) for e in db.scalars(select(Employee).where(Employee.active).order_by(Employee.name))]


@router.put("/dates/{employee_id}")
def put_dates(employee_id: int, body: PersonDatesIn, db: Session = Depends(get_db), user: Employee = Depends(manager)):
    e = db.get(Employee, employee_id) or _404()
    changed = [f for f in ("birthday", "joined_on") if getattr(e, f) != getattr(body, f)]
    e.birthday, e.joined_on = body.birthday, body.joined_on
    if changed:  # which fields, never the dates themselves
        audit.record(db, user.email, "occasion.dates_changed", "employee", e.email, fields=changed)
    db.commit()
    return dates_out(e)


class ImportIn(BaseModel):
    csv: str = Field(max_length=500_000)


def _birthday(value: str) -> str:
    """MM-DD, YYYY-MM-DD or DD/MM/YYYY; only month and day are kept."""
    v = value.strip()
    if not v:
        return ""
    for fmt, out in (("%Y-%m-%d", "%m-%d"), ("%d/%m/%Y", "%m-%d"), ("%d-%m-%Y", "%m-%d")):
        try:
            return datetime.strptime(v, fmt).strftime(out)
        except ValueError:
            pass
    return _month_day(v)


def _joined(value: str) -> date | None:
    v = value.strip()
    if not v:
        return None
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(v, fmt).date()
        except ValueError:
            pass
    raise ValueError("use YYYY-MM-DD")


@router.post("/dates/import")
def import_dates(body: ImportIn, db: Session = Depends(get_db), user: Employee = Depends(manager)):
    """CSV with columns email, birthday, joined_on. Empty cells leave the stored value as it is."""
    reader = csv.DictReader(io.StringIO(body.csv.lstrip("﻿")))
    cols = {c.strip().lower() for c in reader.fieldnames or []}
    if "email" not in cols or not ({"birthday", "joined_on"} & cols):
        raise HTTPException(422, {"problems": ["The first line must name the columns: email, birthday, joined_on"]})
    people_by_email = {e.email.lower(): e for e in db.scalars(select(Employee))}
    updated, errors = 0, []
    for n, raw in enumerate(reader, start=2):
        row = {(k or "").strip().lower(): (v or "") for k, v in raw.items()}
        e = people_by_email.get(row.get("email", "").strip().lower())
        if e is None:
            errors.append(f"Line {n}: {row.get('email') or '(no email)'} isn't in SignGuard")
            continue
        try:
            bday = _birthday(row.get("birthday", ""))
            joined = _joined(row.get("joined_on", ""))
        except ValueError as exc:
            errors.append(f"Line {n}: {exc}")
            continue
        change = False
        if bday and bday != e.birthday:
            e.birthday, change = bday, True
        if joined and joined != e.joined_on:
            e.joined_on, change = joined, True
        updated += change
    audit.record(db, user.email, "occasion.dates_imported", "employee", "", updated=updated, errors=len(errors))
    db.commit()
    return {"updated": updated, "errors": errors[:50]}


@router.get("/me/dates")
def my_dates(user: Employee = Depends(current_user)):
    return {"birthday": user.birthday, "joined_on": user.joined_on, "wedding_anniversary": user.wedding_anniversary,
            "wedding_shared": user.wedding_shared, "celebrate": user.celebrate}


@router.put("/me/dates")
def put_my_dates(body: MyDatesIn, db: Session = Depends(get_db), user: Employee = Depends(current_user)):
    user.wedding_anniversary = body.wedding_anniversary
    user.wedding_shared = body.wedding_shared and bool(body.wedding_anniversary)
    user.celebrate = body.celebrate
    audit.record(db, user.email, "occasion.my_dates_changed", "employee", user.email,
                 shared=user.wedding_shared, celebrate=user.celebrate)
    db.commit()
    return my_dates(user)


# ---------------------------------------------------------------- festival and company days

class DayIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    occasion: str = "festival"
    day: date
    yearly: bool = False
    countries: str = Field(default="", max_length=500)
    template_id: int | None = None
    # The office is closed that day: automatic emails follow each rule's holiday setting.
    is_holiday: bool = False

    @field_validator("occasion")
    @classmethod
    def _occasion(cls, v: str) -> str:
        if v not in occasions.OCCASIONS:
            raise ValueError("Unknown occasion")
        return v


def day_out(d: OccasionDay) -> dict:
    return {"id": d.id, "name": d.name, "occasion": d.occasion, "day": d.day, "yearly": d.yearly,
            "countries": d.countries, "template_id": d.template_id, "is_holiday": d.is_holiday}


@router.get("/days")
def list_days(db: Session = Depends(get_db), _: Employee = Depends(manager)):
    return [day_out(d) for d in db.scalars(select(OccasionDay).order_by(OccasionDay.day))]


def _save_day(db: Session, d: OccasionDay, body: DayIn) -> None:
    if body.template_id and not db.get(OccasionTemplate, body.template_id):
        raise HTTPException(422, {"problems": ["That template doesn't exist"]})
    d.name, d.occasion, d.day, d.yearly, d.template_id = body.name.strip(), body.occasion, body.day, body.yearly, body.template_id
    d.countries = ",".join(sorted({c.strip() for c in body.countries.split(",") if c.strip()}))
    d.is_holiday = body.is_holiday


@router.post("/days")
def create_day(body: DayIn, db: Session = Depends(get_db), user: Employee = Depends(manager)):
    d = OccasionDay(created_by=user.email)
    _save_day(db, d, body)
    db.add(d)
    db.flush()
    audit.record(db, user.email, "occasion.day_created", "occasion_day", d.id, name=d.name, day=str(d.day))
    db.commit()
    return day_out(d)


@router.put("/days/{day_id}")
def update_day(day_id: int, body: DayIn, db: Session = Depends(get_db), user: Employee = Depends(manager)):
    d = db.get(OccasionDay, day_id) or _404()
    _save_day(db, d, body)
    audit.record(db, user.email, "occasion.day_changed", "occasion_day", d.id, name=d.name, day=str(d.day))
    db.commit()
    return day_out(d)


@router.delete("/days/{day_id}")
def delete_day(day_id: int, db: Session = Depends(get_db), user: Employee = Depends(manager)):
    d = db.get(OccasionDay, day_id) or _404()
    audit.record(db, user.email, "occasion.day_deleted", "occasion_day", d.id, name=d.name)
    db.delete(d)
    db.commit()
    return {"ok": True}


# ---------------------------------------------------------------- calendar

@router.get("/calendar")
def calendar(days: int = 30, db: Session = Depends(get_db), _: Employee = Depends(manager)):
    """What's coming up: people's birthdays and anniversaries (only those who take part) and the days HR
    entered, each with the approved templates for that occasion and anything already scheduled."""
    today = date.today()
    until = occasions.window(today, days)
    approved: dict[str, list[dict]] = {}
    for t in db.scalars(select(OccasionTemplate).where(OccasionTemplate.status == "approved").order_by(OccasionTemplate.name)):
        approved.setdefault(t.occasion, []).append({"id": t.id, "name": t.name})
    scheduled = db.scalars(select(OccasionSchedule).where(OccasionSchedule.day >= today, OccasionSchedule.day <= until)).all()
    items = []
    for e in db.scalars(select(Employee).where(Employee.active, Employee.celebrate)):
        for ev in occasions.person_events(e, today, until):
            items.append({
                "key": f"{ev['occasion']}:{e.id}:{ev['date']}", "date": ev["date"], "occasion": ev["occasion"],
                "label": occasions.OCCASIONS[ev["occasion"]], "years": ev.get("years"),
                "title": e.name, "employee": {"id": e.id, "name": e.name, "email": e.email,
                                              "job_title": e.job_title, "department": e.department,
                                              "manager_email": e.manager_email},
                "suggestions": approved.get(ev["occasion"], []),
                "schedules": [s.id for s in scheduled if s.honoree_id == e.id and s.day == ev["date"]],
            })
    for d in db.scalars(select(OccasionDay)):
        on = occasions.day_on(d, today, until)
        if on:
            sugg = approved.get(d.occasion, [])
            if d.template_id:
                sugg = [x for x in sugg if x["id"] == d.template_id] + [x for x in sugg if x["id"] != d.template_id]
            items.append({"key": f"day:{d.id}:{on}", "date": on, "occasion": d.occasion,
                          "label": occasions.OCCASIONS.get(d.occasion, d.occasion), "years": None, "title": d.name,
                          "day_id": d.id, "countries": d.countries, "employee": None, "suggestions": sugg,
                          "schedules": [s.id for s in scheduled if s.honoree_id is None and s.day == on
                                        and s.template_id in {x["id"] for x in sugg}]})
    items.sort(key=lambda x: (x["date"], x["title"]))
    return {"from": today, "until": until, "items": items}


# ---------------------------------------------------------------- scheduling

class ScheduleIn(BaseModel):
    template_id: int
    sender_emails: list[str] = Field(min_length=1, max_length=500)
    day: date
    honoree_id: int | None = None
    honoree_name: str = Field(default="", max_length=200)
    recipients: str = Field(default="", max_length=2000)
    note: str = Field(default="", max_length=500)


def schedule_out(db: Session, s: OccasionSchedule) -> dict:
    t = db.get(OccasionTemplate, s.template_id)
    h = db.get(Employee, s.honoree_id) if s.honoree_id else None
    return {"id": s.id, "template_id": s.template_id, "template_name": t.name if t else "",
            "occasion": t.occasion if t else "", "occasion_label": occasions.OCCASIONS.get(t.occasion, "") if t else "",
            "sender_email": s.sender_email, "day": s.day, "honoree_id": s.honoree_id,
            "honoree_name": h.name if h else s.honoree_name, "recipients": s.recipients, "note": s.note,
            "status": s.status, "created_by": s.created_by, "created_at": s.created_at, "done_at": s.done_at}


@router.post("/schedules")
def create_schedules(body: ScheduleIn, db: Session = Depends(get_db), user: Employee = Depends(manager)):
    t = db.get(OccasionTemplate, body.template_id)
    if t is None or t.status != "approved":
        raise HTTPException(422, {"problems": ["Choose an approved template"]})
    if body.day < date.today():
        raise HTTPException(422, {"problems": ["Choose today or a later day"]})
    if body.honoree_id and not db.get(Employee, body.honoree_id):
        raise HTTPException(422, {"problems": ["That person isn't in the directory"]})
    senders = sorted({x.strip().lower() for x in body.sender_emails if x.strip()})
    found = {e.email: e for e in db.scalars(select(Employee).where(Employee.email.in_(senders), Employee.active))}
    problems = [f"{x} isn't in SignGuard" for x in senders if x not in found]
    problems += [f"The template isn't shared with {found[x].name}" for x in senders if x in found and not can_use(t, found[x])]
    if problems:
        raise HTTPException(422, {"problems": problems})
    out = []
    for email in senders:
        s = OccasionSchedule(template_id=t.id, sender_email=email, day=body.day, honoree_id=body.honoree_id,
                             honoree_name=body.honoree_name.strip(), recipients=body.recipients.strip(),
                             note=body.note.strip(), status="scheduled", created_by=user.email)
        db.add(s)
        db.flush()
        out.append(s)
    audit.record(db, user.email, "occasion.scheduled", "occasion_template", t.id, senders=len(out), day=str(body.day))
    db.commit()
    return [schedule_out(db, s) for s in out]


@router.get("/schedules")
def list_schedules(status: str | None = None, db: Session = Depends(get_db), _: Employee = Depends(manager)):
    q = select(OccasionSchedule).order_by(OccasionSchedule.day.desc(), OccasionSchedule.id.desc()).limit(500)
    if status:
        q = q.where(OccasionSchedule.status == status)
    return [schedule_out(db, s) for s in db.scalars(q)]


@router.get("/mine")
def my_schedules(db: Session = Depends(get_db), user: Employee = Depends(current_user)):
    """Messages HR prepared for me: due today or overdue (up to a week), and the next two weeks."""
    today = date.today()
    rows = db.scalars(select(OccasionSchedule).where(
        OccasionSchedule.sender_email == user.email, OccasionSchedule.status == "scheduled",
        OccasionSchedule.day >= today - timedelta(days=7), OccasionSchedule.day <= today + timedelta(days=14),
    ).order_by(OccasionSchedule.day)).all()
    return [{**schedule_out(db, s), "due": s.day <= today} for s in rows]


class StatusIn(BaseModel):
    status: Literal["used", "dismissed"]


@router.post("/schedules/{schedule_id}/status")
def set_schedule_status(schedule_id: int, body: StatusIn, db: Session = Depends(get_db), user: Employee = Depends(current_user)):
    s = db.get(OccasionSchedule, schedule_id)
    if s is None or (s.sender_email != user.email and not is_manager(db, user)):
        _404()
    if s.status != "scheduled":
        raise HTTPException(409, f"Already {s.status}")
    s.status, s.done_at = body.status, utcnow()
    audit.record(db, user.email, f"occasion.schedule_{body.status}", "occasion_schedule", s.id)
    db.commit()
    return schedule_out(db, s)


@router.delete("/schedules/{schedule_id}")
def delete_schedule(schedule_id: int, db: Session = Depends(get_db), user: Employee = Depends(manager)):
    s = db.get(OccasionSchedule, schedule_id) or _404()
    if s.status != "scheduled":
        raise HTTPException(409, "Only a message that's still waiting can be removed")
    audit.record(db, user.email, "occasion.schedule_removed", "occasion_schedule", s.id)
    db.delete(s)
    db.commit()
    return {"ok": True}
