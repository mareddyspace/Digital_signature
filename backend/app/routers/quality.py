"""Signature quality intelligence: specific fixes, design recommendations learned from approved signatures,
version comparison, and the brand-compliance and health report.

Everything here reads; nothing changes a signature. Fixes come back as a corrected design for the editor to
show as an unsaved change, and recommendations are suggestions the person may pick.
"""
import csv
import io
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import compliance, designer, extras, integrity, quality, recommend
from ..auth import require_role
from ..db import get_db
from ..models import Employee, SignatureEvent, SignaturePolicy, Template, TemplateVersion, utcnow
from .admin import PreviewIn, _design, preview_template

router = APIRouter(prefix="/api", tags=["quality"])
READERS = ("admin", "dept_admin", "auditor")


def _compile(design: dict) -> str:
    try:
        return designer.compile_design(design)
    except designer.DesignError as exc:
        raise HTTPException(422, str(exc)) from exc


def _score(design: dict, brand: dict) -> dict:
    r = compliance.check(_compile(design), brand)
    return {"score": r["score"], "grade": r["grade"], "issues": len(r["issues"])}


# ---------------------------------------------------------------- fixes

class FixIn(BaseModel):
    design: dict
    # Apply only these fixes (ids from a previous answer); all when absent.
    only: list[str] | None = Field(default=None, max_length=500)


@router.post("/quality/fixes")
def fixes(body: FixIn, db: Session = Depends(get_db), _: Employee = Depends(require_role(*READERS))):
    """Specific corrections for a design, and the design with them applied (not saved: the editor shows it
    as an unsaved change). Scores before and after come from the same brand checks as Submit."""
    brand = extras.brand_dict(extras.get_brand(db))
    try:
        design = designer.normalize(body.design)
        found = quality.suggest_fixes(design, brand)
        after = designer.normalize(quality.apply_fixes(design, found, set(body.only) if body.only is not None else None))
    except designer.DesignError as exc:
        raise HTTPException(422, str(exc)) from exc
    return {"fixes": found, "design": after, "before": _score(design, brand), "after": _score(after, brand)}


# ---------------------------------------------------------------- recommendations

def _live(db: Session) -> list[tuple[Template, TemplateVersion, dict | None]]:
    out = []
    for t in db.scalars(select(Template).where(Template.live_version_id.is_not(None)).order_by(Template.name)):
        v = db.get(TemplateVersion, t.live_version_id)
        if v:
            out.append((t, v, _design(db, v.id)))
    return out


@router.get("/recommendations")
def recommendations(department: str = "", audience: str = "", limit: int = 6,
                    db: Session = Depends(get_db), user: Employee = Depends(require_role(*READERS))):
    """Gallery designs ranked by how closely they match the signatures the company has approved (those the
    rules use count more; those for this department and kind of email most), and by the brand checks."""
    from .platform import _starters
    brand = extras.brand_dict(extras.get_brand(db))
    policies = db.scalars(select(SignaturePolicy).where(SignaturePolicy.enabled)).all()
    approved = []
    for t, _v, design in _live(db):
        if not design:
            continue
        weight = 1.0
        for p in (x for x in policies if x.template_id == t.id):
            weight += 1
            depts = {d.strip().lower() for d in p.departments.split(",") if d.strip()}
            if department and (not depts or department.lower() in depts):
                weight += 2
            if audience in ("internal", "external") and p.recipient_type in (audience, "any"):
                weight += 1
        approved.append({"name": t.name, "design": design, "weight": weight})
    gallery = [s for s in _starters(db) if s["id"] != "free-blank"]
    for g in gallery:
        try:
            g["html"] = designer.compile_design(g["design"])
        except designer.DesignError:
            g["html"] = ""
    result = recommend.recommend(gallery, approved, brand, limit=max(1, min(limit, 12)))
    for item in result["items"]:
        html = next(g["html"] for g in gallery if g["id"] == item["id"])
        try:
            item["preview"] = preview_template(PreviewIn(html=html, employee_email=user.email, with_extras=False), db, user)["html"]
        except HTTPException:
            item["preview"] = html
    return result


# ---------------------------------------------------------------- version comparison

@router.get("/templates/{template_id}/compare")
def compare(template_id: int, a: int, b: int, db: Session = Depends(get_db), user: Employee = Depends(require_role(*READERS))):
    """Two versions of a signature side by side, and what changed from a to b."""
    va, vb = db.get(TemplateVersion, a), db.get(TemplateVersion, b)
    if not va or not vb or va.template_id != template_id or vb.template_id != template_id:
        raise HTTPException(404, "Version not found")
    brand = extras.brand_dict(extras.get_brand(db))
    da, db_ = _design(db, va.id), _design(db, vb.id)
    if da and db_:
        changes = quality.diff_designs(da, db_)
    else:
        changes = [] if va.html == vb.html else [{"kind": "changed", "text": "The HTML changed (one of these versions wasn't made in the designer)"}]

    def side(v: TemplateVersion) -> dict:
        r = compliance.check(v.html, brand)
        try:
            preview = preview_template(PreviewIn(html=v.html, employee_email=user.email, with_extras=False), db, user)["html"]
        except HTTPException:
            preview = v.html
        return {"id": v.id, "number": v.number, "status": v.status, "created_by": v.created_by, "created_at": v.created_at,
                "decided_by": v.decided_by, "score": r["score"], "grade": r["grade"], "preview": preview}
    return {"a": side(va), "b": side(vb), "changes": changes or [{"kind": "same", "text": "No differences"}]}


# ---------------------------------------------------------------- compliance and health report

def report_rows(db: Session) -> dict:
    brand = extras.brand_dict(extras.get_brand(db))
    since = utcnow() - timedelta(days=30)
    used = dict(db.execute(select(SignatureEvent.template_name, func.count())
                           .where(SignatureEvent.created_at >= since, SignatureEvent.source == "outlook")
                           .group_by(SignatureEvent.template_name)).all())
    policies = db.scalars(select(SignaturePolicy).where(SignaturePolicy.enabled)).all()
    rows = []
    for t in db.scalars(select(Template).order_by(Template.name)):
        v = db.get(TemplateVersion, t.live_version_id) if t.live_version_id else None
        latest = db.scalar(select(TemplateVersion).where(TemplateVersion.template_id == t.id).order_by(TemplateVersion.number.desc()))
        r = compliance.check((v or latest).html, brand) if (v or latest) else {"score": 0, "grade": "F", "issues": [], "blocking": True}
        sev = {k: sum(1 for i in r["issues"] if i["severity"] == k) for k in ("critical", "error", "warning")}
        sealed = integrity.version_intact(db, v) if v else None
        rules = sum(1 for p in policies if p.template_id == t.id)
        problems = []
        if not v:
            problems.append("not live")
        if sealed is False:
            problems.append("integrity seal broken")
        if sev["critical"]:
            problems.append(f"{sev['critical']} critical issue(s)")
        if v and not rules:
            problems.append("no rule uses it")
        if v and brand.get("min_compliance_score") and r["score"] < int(brand["min_compliance_score"]):
            problems.append(f"score below the required {brand['min_compliance_score']}")
        health = "broken" if (sealed is False or sev["critical"]) else "attention" if problems else "healthy"
        rows.append({
            "template_id": t.id, "name": t.name, "live_version": v.number if v else None,
            "latest_version": latest.number if latest else None, "latest_status": latest.status if latest else None,
            "score": r["score"], "grade": r["grade"], **sev,
            "top_issue": r["issues"][0]["message"] if r["issues"] else "", "fix": r["issues"][0].get("fix", "") if r["issues"] else "",
            "sealed": sealed, "rules": rules, "sends_30d": used.get(t.name, 0), "health": health, "problems": problems,
        })
    live = [x for x in rows if x["live_version"]]
    return {
        "generated_at": utcnow(), "brand": {"company": brand.get("company_name"), "min_score": brand.get("min_compliance_score")},
        "summary": {
            "signatures": len(rows), "live": len(live),
            "average_score": round(sum(x["score"] for x in live) / len(live)) if live else None,
            "healthy": sum(x["health"] == "healthy" for x in rows), "attention": sum(x["health"] == "attention" for x in rows),
            "broken": sum(x["health"] == "broken" for x in rows),
            "sends_30d": sum(used.values()),
        },
        "rows": rows,
    }


@router.get("/compliance/report")
def compliance_report(db: Session = Depends(get_db), _: Employee = Depends(require_role(*READERS))):
    return report_rows(db)


@router.get("/compliance/report.csv")
def compliance_report_csv(db: Session = Depends(get_db), _: Employee = Depends(require_role(*READERS))):
    data = report_rows(db)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Signature", "Health", "Problems", "Live version", "Score", "Grade", "Critical", "Errors", "Warnings",
                "Top issue", "How to fix", "Seal", "Rules using it", "Outlook sends (30 days)"])
    for r in data["rows"]:
        w.writerow([r["name"], r["health"], "; ".join(r["problems"]), r["live_version"] or "", r["score"], r["grade"],
                    r["critical"], r["error"], r["warning"], r["top_issue"], r["fix"],
                    {True: "intact", False: "BROKEN", None: "not sealed"}[r["sealed"]], r["rules"], r["sends_30d"]])
    name = f"signguard-compliance-{data['generated_at']:%Y-%m-%d}.csv"
    return Response(buf.getvalue(), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="{name}"'})


# ---------------------------------------------------------------- live check (livecheck.py)

class LiveCheckIn(BaseModel):
    template_id: int
    employee_email: str = Field(min_length=3, max_length=320)
    version: str = Field(default="latest", pattern="^(live|latest)$")
    check_links: bool = True


@router.post("/quality/live")
def live_check(body: LiveCheckIn, db: Session = Depends(get_db), user: Employee = Depends(require_role(*READERS))):
    """The signature as this person sends it, with every picture opened and every link requested."""
    from .. import livecheck
    from ..models import Asset
    from .admin import _render_preview, latest_version
    t = db.get(Template, body.template_id)
    if t is None:
        raise HTTPException(404, "Not found")
    v = db.get(TemplateVersion, t.live_version_id) if body.version == "live" and t.live_version_id else latest_version(db, t.id)
    if v is None:
        raise HTTPException(404, "This signature has no version yet")
    e = db.scalar(select(Employee).where(Employee.email == body.employee_email.lower()))
    if e is None:
        raise HTTPException(404, "Not found")
    brand = extras.get_brand(db)
    rendered = _render_preview(db, PreviewIn(html=v.html, employee_email=e.email, with_extras=True), e, None, brand)

    def own_image(asset_id: str) -> bytes | None:
        a = db.get(Asset, asset_id)
        return a.data if a else None
    report = livecheck.check(rendered, {"name": e.name, "job_title": e.job_title, "phone": e.phone, "mobile": e.mobile, "email": e.email},
                             own_image=own_image, fetch=FETCH or livecheck.default_fetch, check_links=body.check_links,
                             brand_domain=livecheck.domain_of(brand.website or ""))
    return {**report, "template": t.name, "version": v.number, "person": e.email}


FETCH = None  # tests put a fake fetcher here
