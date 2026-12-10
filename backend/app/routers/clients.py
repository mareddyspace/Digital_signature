"""Clients and client assignments (client-specific signatures).

- Admins manage clients (name, email domains, logo, colour, website) and approve assignments.
- Admins and department admins (for their own department) request assignments: a person, a client, the project,
  the designation approved for that client, optional contact details, dates and the client-specific signature.
- Everyone sees their own assignments. Nothing here changes an employee's record.
Approval follows the approval setting: in two-admin mode nobody approves an assignment they requested.
"""
from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import audit, automation, clients, designer, extras
from ..auth import current_user, require_role
from ..db import get_db
from ..models import Client, ClientAssignment, Employee, Template, TemplateVersion, utcnow
from ..rendering import render
from ..signature import person_values

router = APIRouter(prefix="/api", tags=["clients"])
READERS = ("admin", "dept_admin", "auditor")


def _404(what: str = "Not found"):
    raise HTTPException(404, what)


# ---------------------------------------------------------------- clients

class ClientIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    domains: str = Field(min_length=1, max_length=1000)
    logo_url: str = Field(default="", max_length=500)
    color: str = Field(default="", max_length=9)
    website: str = Field(default="", max_length=300)
    active: bool = True

    @field_validator("domains")
    @classmethod
    def _domains(cls, v: str) -> str:
        d = clients.domain_list(v)
        if not d:
            raise ValueError("Give at least one email domain, e.g. acme.com")
        return ",".join(d)

    @field_validator("logo_url", "website")
    @classmethod
    def _https(cls, v: str) -> str:
        v = v.strip()
        if v and not (v.startswith("https://") or v.startswith("http://localhost")):
            raise ValueError("Use an https:// address")
        return v

    @field_validator("color")
    @classmethod
    def _color(cls, v: str) -> str:
        v = v.strip()
        if v and not designer.HEX.match(v):
            raise ValueError("Use a colour like #1f62c9")
        return v


def client_out(c: Client, counts: dict[int, int] | None = None) -> dict:
    return {"id": c.id, "name": c.name, "domains": c.domains.split(",") if c.domains else [], "logo_url": c.logo_url,
            "color": c.color, "website": c.website, "active": c.active, "created_by": c.created_by,
            "created_at": c.created_at, "assignments": (counts or {}).get(c.id, 0)}


@router.get("/clients")
def list_clients(db: Session = Depends(get_db), _: Employee = Depends(require_role(*READERS))):
    counts = dict(db.execute(select(ClientAssignment.client_id, func.count()).group_by(ClientAssignment.client_id)).all())
    return [client_out(c, counts) for c in db.scalars(select(Client).order_by(Client.name))]


@router.post("/clients")
def create_client(body: ClientIn, db: Session = Depends(get_db), user: Employee = Depends(require_role("admin"))):
    if db.scalar(select(Client).where(func.lower(Client.name) == body.name.strip().lower())):
        raise HTTPException(409, "A client with this name already exists")
    c = Client(**{**body.model_dump(), "name": body.name.strip()}, created_by=user.email)
    db.add(c)
    db.flush()
    audit.record(db, user.email, "client.created", "client", c.id, name=c.name, domains=c.domains)
    db.commit()
    return client_out(c)


@router.put("/clients/{client_id}")
def update_client(client_id: int, body: ClientIn, db: Session = Depends(get_db), user: Employee = Depends(require_role("admin"))):
    c = db.get(Client, client_id) or _404()
    clash = db.scalar(select(Client).where(func.lower(Client.name) == body.name.strip().lower(), Client.id != c.id))
    if clash:
        raise HTTPException(409, "A client with this name already exists")
    before = {k: getattr(c, k) for k in ("name", "domains", "logo_url", "color", "website", "active")}
    for k, v in {**body.model_dump(), "name": body.name.strip()}.items():
        setattr(c, k, v)
    changed = [k for k, v in before.items() if getattr(c, k) != v]
    audit.record(db, user.email, "client.changed", "client", c.id, fields=changed)
    db.commit()
    return client_out(c)


@router.delete("/clients/{client_id}")
def delete_client(client_id: int, db: Session = Depends(get_db), user: Employee = Depends(require_role("admin"))):
    c = db.get(Client, client_id) or _404()
    if db.scalar(select(func.count()).select_from(ClientAssignment).where(ClientAssignment.client_id == c.id)):
        raise HTTPException(409, "This client has assignments (kept for the audit trail). Switch it off instead.")
    audit.record(db, user.email, "client.deleted", "client", c.id, name=c.name)
    db.delete(c)
    db.commit()
    return {"ok": True}


# ---------------------------------------------------------------- assignments

class AssignmentIn(BaseModel):
    employee_id: int
    client_id: int
    template_id: int
    project: str = Field(default="", max_length=200)
    designation: str = Field(default="", max_length=200)
    email: str = Field(default="", max_length=320)
    phone: str = Field(default="", max_length=50)
    starts_on: date
    ends_on: date | None = None
    auto_use: bool = True
    note: str = Field(default="", max_length=500)

    @field_validator("email")
    @classmethod
    def _email(cls, v: str) -> str:
        v = v.strip().lower()
        if v and ("@" not in v or " " in v):
            raise ValueError("Not an email address")
        return v

    @model_validator(mode="after")
    def _dates(self):
        if self.ends_on and self.ends_on < self.starts_on:
            raise ValueError("The end date is before the start date")
        return self


def assignment_out(db: Session, a: ClientAssignment, today: date | None = None) -> dict:
    e, c, t = db.get(Employee, a.employee_id), db.get(Client, a.client_id), db.get(Template, a.template_id)
    today = today or date.today()
    state = a.status
    if a.status == "approved":
        state = "scheduled" if a.starts_on > today else "ended" if a.ends_on and a.ends_on < today else "active"
    return {
        "id": a.id, "employee_id": a.employee_id, "employee_name": e.name if e else "", "employee_email": e.email if e else "",
        "employee_title": e.job_title if e else "", "client_id": a.client_id, "client_name": c.name if c else "",
        "client_logo_url": c.logo_url if c else "", "client_domains": c.domains.split(",") if c and c.domains else [],
        "client_active": bool(c and c.active), "template_id": a.template_id, "template_name": t.name if t else "",
        "template_live": bool(t and t.live_version_id), "project": a.project, "designation": a.designation,
        "email": a.email, "phone": a.phone, "starts_on": a.starts_on, "ends_on": a.ends_on, "auto_use": a.auto_use,
        "status": a.status, "state": state, "note": a.note, "decision_note": a.decision_note,
        "created_by": a.created_by, "created_at": a.created_at, "decided_by": a.decided_by, "decided_at": a.decided_at,
    }


def _check(db: Session, body: AssignmentIn, user: Employee) -> tuple[Employee, Client, Template]:
    e = db.get(Employee, body.employee_id)
    c = db.get(Client, body.client_id)
    t = db.get(Template, body.template_id)
    problems = []
    if e is None or not e.active:
        problems.append("That person isn't an active SignGuard user")
    elif user.role == "dept_admin" and (e.department or "").lower() != (user.scope_department or user.department or "").lower():
        raise HTTPException(403, "Department admins request assignments only for people in their own department")
    if c is None:
        problems.append("That client doesn't exist")
    elif not c.active:
        problems.append(f"{c.name} is switched off")
    elif not c.logo_url:
        problems.append(f"Add {c.name}'s logo first (Clients page)")
    if t is None or t.kind != "client":
        problems.append("Choose a client-specific signature")
    if problems:
        raise HTTPException(422, {"problems": problems})
    return e, c, t


def _mine_or_reader(db: Session, a: ClientAssignment, user: Employee) -> None:
    if user.role in READERS:
        return
    if a.employee_id != user.id:
        _404()


@router.get("/client-assignments")
def list_assignments(status: str | None = None, client_id: int | None = None, db: Session = Depends(get_db),
                     _: Employee = Depends(require_role(*READERS))):
    q = select(ClientAssignment).order_by(ClientAssignment.id.desc())
    if status:
        q = q.where(ClientAssignment.status == status)
    if client_id:
        q = q.where(ClientAssignment.client_id == client_id)
    today = date.today()
    return [assignment_out(db, a, today) for a in db.scalars(q)]


@router.get("/me/client-assignments")
def my_assignments(db: Session = Depends(get_db), user: Employee = Depends(current_user)):
    """Your own client assignments, every status (your employee record is unchanged by them)."""
    today = date.today()
    rows = db.scalars(select(ClientAssignment).where(ClientAssignment.employee_id == user.id).order_by(ClientAssignment.id.desc()))
    return [assignment_out(db, a, today) for a in rows]


@router.post("/client-assignments")
def request_assignment(body: AssignmentIn, db: Session = Depends(get_db), user: Employee = Depends(require_role("admin", "dept_admin"))):
    e, c, t = _check(db, body, user)
    a = ClientAssignment(**body.model_dump(), status="pending", created_by=user.email)
    db.add(a)
    db.flush()
    audit.record(db, user.email, "client_assignment.requested", "client_assignment", a.id, employee=e.email,
                 client=c.name, project=a.project, designation=a.designation, starts_on=str(a.starts_on),
                 ends_on=str(a.ends_on) if a.ends_on else None)
    if automation.approval_mode(db) == "off":
        _decide(db, a, "approve", user.email, "approval switched off")
    db.commit()
    return assignment_out(db, a)


@router.put("/client-assignments/{assignment_id}")
def change_assignment(assignment_id: int, body: AssignmentIn, db: Session = Depends(get_db),
                      user: Employee = Depends(require_role("admin", "dept_admin"))):
    """Any change needs approval again (an approved assignment goes back to waiting)."""
    a = db.get(ClientAssignment, assignment_id) or _404()
    if a.status == "revoked":
        raise HTTPException(409, "This assignment was revoked. Request a new one.")
    _check(db, body, user)
    was = a.status
    for k, v in body.model_dump().items():
        setattr(a, k, v)
    a.status, a.created_by, a.decided_by, a.decided_at, a.decision_note = "pending", user.email, "", None, ""
    audit.record(db, user.email, "client_assignment.changed", "client_assignment", a.id, was=was)
    if automation.approval_mode(db) == "off":
        _decide(db, a, "approve", user.email, "approval switched off")
    db.commit()
    return assignment_out(db, a)


class DecisionIn(BaseModel):
    decision: Literal["approve", "reject"]
    note: str = Field(default="", max_length=500)


def _decide(db: Session, a: ClientAssignment, decision: str, actor: str, note: str) -> None:
    a.status = "approved" if decision == "approve" else "rejected"
    a.decided_by, a.decided_at, a.decision_note = actor, utcnow(), note
    audit.record(db, actor, f"client_assignment.{'approved' if decision == 'approve' else 'rejected'}",
                 "client_assignment", a.id, note=note)


@router.post("/client-assignments/{assignment_id}/decide")
def decide_assignment(assignment_id: int, body: DecisionIn, db: Session = Depends(get_db),
                      user: Employee = Depends(require_role("admin"))):
    a = db.get(ClientAssignment, assignment_id) or _404()
    if a.status != "pending":
        raise HTTPException(409, "Nothing is waiting for approval")
    if body.decision == "approve":
        if automation.approval_mode(db) == "two_admins" and a.created_by == user.email:
            raise HTTPException(403, "You requested this assignment, so another admin must approve it")
        t = db.get(Template, a.template_id)
        if not t or not t.live_version_id:
            raise HTTPException(422, {"problems": ["The client signature isn't live yet: approve the signature first"]})
    elif not body.note.strip():
        raise HTTPException(422, {"problems": ["Say why it's rejected"]})
    _decide(db, a, body.decision, user.email, body.note.strip())
    db.commit()
    return assignment_out(db, a)


@router.post("/client-assignments/{assignment_id}/revoke")
def revoke_assignment(assignment_id: int, db: Session = Depends(get_db), user: Employee = Depends(require_role("admin"))):
    """Stops it now. Kept for the audit trail."""
    a = db.get(ClientAssignment, assignment_id) or _404()
    if a.status == "revoked":
        raise HTTPException(409, "Already revoked")
    a.status, a.decided_by, a.decided_at = "revoked", user.email, utcnow()
    audit.record(db, user.email, "client_assignment.revoked", "client_assignment", a.id)
    db.commit()
    return assignment_out(db, a)


@router.post("/client-assignments/{assignment_id}/duplicate")
def duplicate_assignment(assignment_id: int, db: Session = Depends(get_db), user: Employee = Depends(require_role("admin", "dept_admin"))):
    """A new request with the same details (e.g. another person on the same project, or a renewal)."""
    src = db.get(ClientAssignment, assignment_id) or _404()
    body = AssignmentIn(**{k: getattr(src, k) for k in AssignmentIn.model_fields})
    _check(db, body, user)
    a = ClientAssignment(**body.model_dump(), status="pending", created_by=user.email)
    db.add(a)
    db.flush()
    audit.record(db, user.email, "client_assignment.duplicated", "client_assignment", a.id, source=src.id)
    db.commit()
    return assignment_out(db, a)


class PreviewIn(AssignmentIn):
    starts_on: date = Field(default_factory=date.today)


@router.post("/client-assignments/preview")
def preview_assignment(body: PreviewIn, db: Session = Depends(get_db), user: Employee = Depends(require_role(*READERS))):
    """What the client signature will look like for this person, before approval. Nothing is saved."""
    e, c, t = _check(db, body, user) if user.role != "auditor" else (db.get(Employee, body.employee_id), db.get(Client, body.client_id), db.get(Template, body.template_id))
    if not (e and c and t):
        _404()
    v = db.get(TemplateVersion, t.live_version_id) if t.live_version_id else db.scalar(
        select(TemplateVersion).where(TemplateVersion.template_id == t.id).order_by(TemplateVersion.number.desc()))
    if v is None:
        _404("The signature has no version yet")
    a = ClientAssignment(**body.model_dump())
    brand = extras.get_brand(db)
    values = {**extras.brand_values(brand), "name": e.name, "job_title": e.job_title, "department": e.department,
              "phone": e.phone, "mobile": e.mobile, "email": e.email, "photo_url": e.photo_url, **person_values(e),
              **clients.values(a, c)}
    return {"html": render(v.html, values), "live": bool(t.live_version_id), "employee_title": e.job_title,
            "shown_title": values["job_title"]}
