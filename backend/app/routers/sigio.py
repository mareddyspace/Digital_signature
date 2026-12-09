"""Signature import and export (sigio.py has the rules)."""
from __future__ import annotations

import base64
import binascii
import csv
import io
import json
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit, compliance, deployments, designer, extras, sigio, signature
from ..auth import ADMIN, ADMIN_OR_DEPT, current_user, require_role
from ..db import get_db
from ..models import Employee, Template, TemplateVersion
from .admin import READERS, PreviewIn, _404, _design, _render_preview, _save_design, latest_version, template_out

router = APIRouter(prefix="/api", tags=["import-export"])
Format = Literal["html", "htm", "txt", "json", "outlook"]


def _file(body: bytes | str, filename: str, media: str) -> Response:
    data = body.encode("utf-8") if isinstance(body, str) else body
    safe = sigio.safe_filename(filename.rsplit(".", 1)[0]) + "." + filename.rsplit(".", 1)[-1]
    return Response(data, media_type=media, headers={"Content-Disposition": f'attachment; filename="{safe}"',
                                                       "Cache-Control": "no-store"})


def _deliver(name: str, html: str, fmt: str, design=None, description: str = "") -> Response:
    if fmt == "html":
        return _file(sigio.page(html, name), f"{name}.html", "text/html; charset=utf-8")
    if fmt == "htm":
        return _file(sigio.outlook_htm(html, name), f"{name}.htm", "text/html; charset=utf-8")
    if fmt == "txt":
        return _file(sigio.plain_text(html), f"{name}.txt", "text/plain; charset=utf-8")
    if fmt == "outlook":
        return _file(sigio.outlook_zip([(name, html)]), f"{name}.zip", "application/zip")
    return _file(sigio.as_json(name, description, html, design), f"{name}.signguard.json", "application/json")


def _version(db: Session, t: Template, which: str) -> TemplateVersion:
    v = db.get(TemplateVersion, t.live_version_id) if which == "live" and t.live_version_id else latest_version(db, t.id)
    if v is None:
        raise HTTPException(404, "This signature has no version yet")
    return v


def _for_person(db: Session, html: str, person: Employee) -> str:
    return _render_preview(db, PreviewIn(html=html, employee_email=person.email, with_extras=True), person, None,
                           extras.get_brand(db))


@router.get("/templates/{template_id}/export")
def export_template(template_id: int, format: Format = "html", person: str = "", version: Literal["live", "latest"] = "live",
                    db: Session = Depends(get_db), user: Employee = Depends(require_role(*READERS))):
    """One signature as a file. With `person`, filled in with that person's details (as sent); without, the
    template itself with its {{placeholders}} (json keeps the designer layout for re-import)."""
    t = db.get(Template, template_id) or _404()
    v = _version(db, t, version)
    html = v.html
    if person and format != "json":
        e = db.scalar(select(Employee).where(Employee.email == person.lower())) or _404()
        html = _for_person(db, v.html, e)
    audit.record(db, user.email, "template.exported", "template", t.id, format=format, person=person or None, version=v.number)
    db.commit()
    return _deliver(t.name, html, format, _design(db, v.id), t.description or "")


@router.get("/templates-export.zip")
def export_templates(ids: str = Query("", max_length=2000), db: Session = Depends(get_db), user: Employee = Depends(require_role(*READERS))):
    """Several signatures at once (all when ids is empty): each as SignGuard JSON (re-importable, keeps the
    designer layout) and as an HTML file with its placeholders."""
    wanted = [int(x) for x in ids.split(",") if x.strip().isdigit()]
    q = select(Template).order_by(Template.name)
    if wanted:
        q = q.where(Template.id.in_(wanted))
    buf = io.BytesIO()
    import zipfile
    count = 0
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for t in db.scalars(q):
            v = db.get(TemplateVersion, t.live_version_id) if t.live_version_id else latest_version(db, t.id)
            if v is None:
                continue
            base = sigio.safe_filename(t.name)
            z.writestr(f"{base}.signguard.json", sigio.as_json(t.name, t.description or "", v.html, _design(db, v.id)))
            z.writestr(f"{base}.html", sigio.page(v.html, t.name))
            count += 1
    audit.record(db, user.email, "template.exported_bulk", "template", None, count=count)
    db.commit()
    return _file(buf.getvalue(), "SignGuard signatures.zip", "application/zip")


class PeopleExportIn(BaseModel):
    scope: Literal["all", "department", "people"] = "all"
    value: str = Field(default="", max_length=4000)
    recipient: Literal["internal", "external"] = "external"


@router.post("/signatures/export")
def export_people(body: PeopleExportIn, db: Session = Depends(get_db), user: Employee = Depends(require_role(*ADMIN))):
    """Each person's assigned signature, filled in, as Outlook signature files (<name>.htm and .txt) in one zip,
    with index.csv saying which signature each person got and why."""
    people = deployments.people_in_scope(db, body.scope, body.value)
    if not people:
        raise HTTPException(422, "Nobody matches that choice")
    to = [deployments.STATIC_RECIPIENT] if body.recipient == "external" else None
    entries, rows = [], []
    for e in people[:1000]:
        r = signature.build(db, e, to or [e.email], "new", static=True)
        rows.append([e.email, e.name, r.template_name or "", r.reason])
        if r.html:
            entries.append((f"{e.name} - {r.template_name or 'signature'}", r.html))
    import zipfile
    buf = io.BytesIO(sigio.outlook_zip(entries))
    with zipfile.ZipFile(buf, "a", zipfile.ZIP_DEFLATED) as z:
        out = io.StringIO()
        csv.writer(out).writerows([["email", "name", "signature", "why"], *rows])
        z.writestr("index.csv", out.getvalue())
    audit.record(db, user.email, "signature.exported_people", "employee", None, scope=body.scope, value=body.value,
                 people=len(rows), exported=len(entries))
    db.commit()
    return _file(buf.getvalue(), "SignGuard signatures by person.zip", "application/zip")


@router.get("/me/signature/export")
def export_mine(format: Format = "html", recipient: Literal["internal", "external"] = "internal",
                db: Session = Depends(get_db), user: Employee = Depends(current_user)):
    """Your own assigned signature as a file: to paste or install in Outlook, Gmail or another email app."""
    if format == "json":
        raise HTTPException(422, "Choose html, htm, txt or outlook")
    to = [deployments.STATIC_RECIPIENT] if recipient == "external" else [user.email]
    r = signature.build(db, user, to, "new", static=True)
    if not r.html:
        raise HTTPException(404, r.reason or "No signature is assigned to you yet")
    audit.record(db, user.email, "signature.exported_own", "employee", user.id, format=format, recipient=recipient)
    db.commit()
    return _deliver(r.template_name or "My signature", r.html, format)


# ---------------------------------------------------------------- import

class ImportPreviewIn(BaseModel):
    filename: str = Field(min_length=1, max_length=200)
    data_base64: str = Field(default="", max_length=3_000_000)
    text: str = Field(default="", max_length=400_000)  # pasted HTML
    # Whose details are in the signature: those values become placeholders so it works for everyone.
    person_email: str = Field(default="", max_length=320)


def _store_pictures(db: Session, pics: dict[str, bytes], actor: str) -> dict[str, str]:
    from .assets import UploadIn, public_url, store_image
    urls = {}
    for key, data in pics.items():
        try:
            a = store_image(db, UploadIn(filename=key[:200] if not key.startswith("data:") else "imported.png",
                                         data_base64=base64.b64encode(data).decode()), actor)
            db.flush()
            urls[key] = public_url(a)
        except HTTPException:
            continue  # too big or not an image: left out, and reported by the cleaner
    return urls


def _prepare(db: Session, body: ImportPreviewIn, actor: str) -> dict:
    if body.data_base64:
        try:
            raw = base64.b64decode(body.data_base64, validate=True)
        except (binascii.Error, ValueError):
            raise HTTPException(422, "The file couldn't be read")
    elif body.text.strip():
        raw = body.text.encode("utf-8")
    else:
        raise HTTPException(422, "Choose a file or paste the signature's HTML")
    if body.filename.lower().endswith(".json"):
        try:
            data = json.loads(raw.decode("utf-8"))
            assert isinstance(data, dict) and data.get("signguard") == 1 and isinstance(data.get("html"), str)
        except Exception:
            raise HTTPException(422, "This isn't a SignGuard export file")
        source, pics, name = data["html"], {}, str(data.get("name") or "Imported signature")[:200]
        design = data.get("design")
    else:
        try:
            source, pics, name = sigio.read_upload(body.filename, raw)
        except ValueError as exc:
            raise HTTPException(422, str(exc))
        design = None
    for key, data in sigio.data_images(source):
        pics[key] = data
    urls = _store_pictures(db, pics, actor)
    html, removed, warnings = sigio.clean(source, urls)
    if not html.strip():
        raise HTTPException(422, "Nothing usable was found in that file")
    swapped: list[str] = []
    if body.person_email:
        e = db.scalar(select(Employee).where(Employee.email == body.person_email.lower()))
        if e:
            html, swapped = sigio.personalise(html, {
                "name": e.name, "email": e.email, "job_title": e.job_title, "phone": e.phone, "mobile": e.mobile,
                "department": e.department})
    brand = extras.brand_dict(extras.get_brand(db))
    if design is not None:
        try:
            design = designer.normalize(design)
        except designer.DesignError:
            design = None
    from_export = design is not None
    if design is None:
        try:
            design = designer.normalize(designer.from_html(html, brand))
            # Keep the conversion only when it redraws every picture, link and piece of text.
            lost = sigio.lost_in_conversion(html, designer.compile_design(design))
            if lost:
                design = None
                warnings.append(f"Kept as HTML (not designer elements): converting would lose {lost}")
        except Exception:  # noqa: BLE001  conversion is best effort
            design = None
            warnings.append("Kept as HTML: it couldn't be turned into designer elements")
    # A SignGuard export keeps its own HTML (it already matches its layout); a converted file is redrawn.
    final = designer.compile_design(design) if design is not None and not from_export else html
    fp = sigio.fingerprint(final)
    dup = None
    for t in db.scalars(select(Template)):
        for v in db.scalars(select(TemplateVersion).where(TemplateVersion.template_id == t.id)):
            if fp in (sigio.fingerprint(v.html), sigio.fingerprint(sigio.clean(v.html)[0])):
                dup = {"id": t.id, "name": t.name}
                break
        if dup:
            break
    return {"name": name, "html": final, "design": design, "removed": removed, "warnings": warnings,
            "placeholders": swapped, "duplicate_of": dup, "pictures": len(urls),
            "compliance": compliance.check(final, brand)}


@router.post("/templates/import/preview")
def import_preview(body: ImportPreviewIn, db: Session = Depends(get_db), user: Employee = Depends(require_role(*ADMIN_OR_DEPT))):
    """Clean and convert a signature file and show it filled in for you, without saving a signature.
    (Pictures found in the file are stored, so the preview can show them.)"""
    out = _prepare(db, body, user.email)
    out["preview"] = _render_preview(db, PreviewIn(html=out["html"], employee_email=user.email, with_extras=False),
                                     user, None, extras.get_brand(db))
    db.commit()
    return out


class ImportIn(ImportPreviewIn):
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=500)


@router.post("/templates/import")
def import_save(body: ImportIn, db: Session = Depends(get_db), user: Employee = Depends(require_role(*ADMIN_OR_DEPT))):
    """Save an imported signature as a new draft (it goes through approval like any other)."""
    out = _prepare(db, body, user.email)
    if out["duplicate_of"]:
        raise HTTPException(409, f"This signature is already in SignGuard as \"{out['duplicate_of']['name']}\"")
    name = body.name.strip()
    if db.scalar(select(Template).where(Template.name == name)):
        raise HTTPException(409, "A template with this name already exists")
    if problems := [p for p in out["compliance"].get("issues", []) if p.get("severity") == "critical"]:
        raise HTTPException(422, problems[0].get("message", "This signature can't be used in email"))
    t = Template(name=name, description=body.description or f"Imported from {body.filename}", created_by=user.email)
    db.add(t)
    db.flush()
    v = TemplateVersion(template_id=t.id, number=1, html=out["html"], created_by=user.email)
    db.add(v)
    db.flush()
    _save_design(db, v.id, out["design"])
    audit.record(db, user.email, "template.imported", "template", t.id, name=name, file=body.filename,
                 removed=out["removed"], placeholders=out["placeholders"], designer=out["design"] is not None)
    db.commit()
    return template_out(db, t)
