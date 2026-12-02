"""Feedback from email recipients (public pages) and the report for admins."""
import html
from datetime import timedelta

from urllib.parse import parse_qs

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import feedback
from ..auth import CAN_READ_AUDIT, require_role
from ..config import settings
from ..db import get_db
from ..models import Employee, FeedbackResponse, utcnow
from .. import extras

router = APIRouter(tags=["feedback"])


def _page(title: str, body: str) -> HTMLResponse:
    return HTMLResponse(
        "<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
        f"<title>{html.escape(title)}</title><meta name=\"robots\" content=\"noindex\"></head>"
        "<body style=\"margin:0;background:#f4f6f9;font:15px/1.5 Arial,sans-serif;color:#1f2933\">"
        "<main style=\"max-width:440px;margin:48px auto;background:#fff;border-radius:10px;padding:28px 28px 24px;"
        f"box-shadow:0 1px 3px rgba(0,0,0,.08)\">{body}</main></body></html>",
        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer"},
    )


def _who(db: Session, token: str) -> Employee | None:
    email = feedback.sender_of(token)
    return db.scalar(select(Employee).where(Employee.email == email)) if email else None


@router.get("/f/{token}/{rating}", response_class=HTMLResponse)
def feedback_page(token: str, rating: str, db: Session = Depends(get_db)):
    """Opening a link only asks; scanners that open links never record an answer."""
    person = _who(db, token)
    if person is None or rating not in feedback.RATINGS:
        return _page("Link not valid", "<h1 style=\"font-size:20px\">This feedback link isn't valid</h1>")
    company = html.escape(extras.get_brand(db).company_name or settings.company_name)
    choices = "".join(
        f'<label style="display:inline-block;margin:0 14px 8px 0"><input type="radio" name="rating" value="{k}"'
        f'{" checked" if k == rating else ""}> {v}</label>' for k, v in feedback.RATINGS.items())
    return _page("Your feedback", (
        f'<h1 style="font-size:20px;margin:0 0 6px">How was your experience with {html.escape(person.name)}?</h1>'
        f'<p style="color:#5b6b7c;margin:0 0 18px">{company}</p>'
        f'<form method="post" action="/f/{html.escape(token)}">{choices}'
        '<label style="display:block;margin:10px 0 4px">Anything to add? (optional)</label>'
        '<textarea name="comment" maxlength="500" rows="3" style="width:100%;box-sizing:border-box;font:inherit;padding:8px;border:1px solid #c9d2dc;border-radius:6px"></textarea>'
        '<button type="submit" style="margin-top:14px;padding:9px 18px;border:0;border-radius:6px;background:#2878d0;color:#fff;font:600 15px Arial,sans-serif;cursor:pointer">Send feedback</button>'
        "</form>"))


@router.post("/f/{token}", response_class=HTMLResponse)
async def feedback_send(token: str, request: Request, db: Session = Depends(get_db)):
    # A plain HTML form post, read directly (no form-parsing package needed).
    form = parse_qs((await request.body())[:4000].decode("utf-8", "replace"))
    rating = (form.get("rating") or [""])[0]
    comment = (form.get("comment") or [""])[0]
    person = _who(db, token)
    if person is None or rating not in feedback.RATINGS:
        return _page("Link not valid", "<h1 style=\"font-size:20px\">This feedback link isn't valid</h1>")
    source = feedback.source_hash(request.client.host if request.client else "")
    # The same person answering again within 10 minutes replaces nothing and adds nothing.
    recent = db.scalar(select(FeedbackResponse).where(
        FeedbackResponse.sender_email == person.email, FeedbackResponse.source_hash == source,
        FeedbackResponse.created_at >= utcnow() - timedelta(minutes=10)))
    if recent is None:
        db.add(FeedbackResponse(sender_email=person.email, department=person.department or "", rating=rating,
                                comment=" ".join(comment.split())[:500], source_hash=source))
        db.commit()
    return _page("Thank you", f'<h1 style="font-size:20px;margin:0 0 6px">Thank you</h1><p style="margin:0">Your feedback for {html.escape(person.name)} has been sent.</p>')


@router.get("/api/feedback")
def feedback_report(days: int = 30, db: Session = Depends(get_db), _: Employee = Depends(require_role(*CAN_READ_AUDIT, "dept_admin"))):
    since = utcnow() - timedelta(days=max(1, min(days, 365)))
    rows = db.scalars(select(FeedbackResponse).where(FeedbackResponse.created_at >= since)
                      .order_by(FeedbackResponse.created_at.desc())).all()
    names = {e.email: e.name for e in db.scalars(select(Employee).where(Employee.email.in_({r.sender_email for r in rows})))}
    by_rating = {k: 0 for k in feedback.RATINGS}
    people: dict[str, dict] = {}
    for r in rows:
        by_rating[r.rating] = by_rating.get(r.rating, 0) + 1
        p = people.setdefault(r.sender_email, {"email": r.sender_email, "name": names.get(r.sender_email, r.sender_email),
                                               "great": 0, "ok": 0, "poor": 0, "total": 0})
        p[r.rating] = p.get(r.rating, 0) + 1
        p["total"] += 1
    return {
        "days": days, "total": len(rows), "by_rating": by_rating,
        "people": sorted(people.values(), key=lambda x: -x["total"]),
        "comments": [{"sender": names.get(r.sender_email, r.sender_email), "rating": r.rating, "comment": r.comment,
                      "created_at": r.created_at} for r in rows if r.comment][:50],
    }
