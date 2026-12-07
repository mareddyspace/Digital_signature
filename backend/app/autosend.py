"""Automatic emails: SignGuard sends them on its own once an admin has approved the rule.

- Birthdays and work anniversaries: on the day, at the rule's local time (or later that day if the server was
  asleep), from the rule's company mailbox to the person celebrating.
- Meeting reminders: SignGuard reads the calendars of the people in scope (Microsoft Graph, Calendars.Read)
  and, the set number of hours before each meeting they organise, emails each attendee (outside the company
  only, or everyone) from the organiser's own mailbox, with the organiser's signature.

Each email is the approved template's wording, filled in and checked like any other (nothing incomplete is
sent), then the sender's signature. A key per rule and occasion is stored before sending, so an email is
never sent twice; failures are recorded with Microsoft's reason and can be retried from the sent list.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import audit, mailer, occasions, signature
from .models import AutoSend, AutoSendRule, Employee, OccasionTemplate, SentEmail, Setting, utcnow

log = logging.getLogger("signguard.autosend")
KINDS = {"birthday": "Birthday", "work_anniversary": "Work anniversary", "meeting_reminder": "Meeting reminder"}
MEETING_SCAN_EVERY = timedelta(minutes=15)
MAX_ATTENDEES = 25
MAX_ORGANISERS = 300


def _depts(rule: AutoSendRule) -> set[str]:
    return {d.strip().lower() for d in rule.departments.split(",") if d.strip()}


def _in_scope(rule: AutoSendRule, e: Employee) -> bool:
    d = _depts(rule)
    return e.active and (not d or (e.department or "").lower() in d)


def local_now(rule: AutoSendRule, now: datetime) -> datetime:
    return now + timedelta(minutes=rule.utc_offset_minutes)


def _claim(db: Session, rule: AutoSendRule, key: str) -> AutoSend | None:
    """Reserve this send; None if it was already sent (or is being sent by another server)."""
    key = key[:300]
    if db.scalar(select(AutoSend.id).where(AutoSend.rule_id == rule.id, AutoSend.key == key)):
        return None
    row = AutoSend(rule_id=rule.id, key=key)
    db.add(row)
    try:
        db.commit()  # the reservation is stored before anything is sent
    except IntegrityError:
        db.rollback()
        return None
    return row


def _send(db: Session, rule: AutoSendRule, t: OccasionTemplate, sender: Employee, to: list[str],
          values: dict[str, str], claim: AutoSend) -> SentEmail:
    """Fill in, check, add the sender's signature, send. Incomplete messages are recorded as failed, not sent."""
    from .routers.occasions import ComposeIn, _values
    base = _values(db, sender, ComposeIn(honoree_name=values.get("honoree_name", ""), recipients=to), t.occasion, None)
    base.update({k: v for k, v in values.items() if v})
    subject, message, _fixes = occasions.tidy(t.subject, t.message)
    blocking = occasions.blocking(subject, message, base)
    row = SentEmail(sender_email=sender.email, recipients=",".join(to), subject=occasions.fill(subject, base)[:300] or t.name,
                    source="auto", template_id=t.id)
    db.add(row)
    db.flush()
    claim.sent_email_id = row.id
    if blocking:
        row.status, row.error, row.attempts = "failed", "Not sent, the message is incomplete: " + "; ".join(blocking), 0
        return row
    from . import extras
    brand = extras.get_brand(db)
    block = occasions.message_html(message, base, image_url=t.image_url, image_alt=t.image_alt, cta_text=t.cta_text,
                                   cta_url=t.cta_url, font=brand.font_family, color=brand.primary_color)
    sig = signature.build(db, sender, to, "new", None, dry_run=False, source="signguard", occasion_template_id=t.signature_template_id)
    row.body_html, row.signature_name, row.verification_code = f"{block}<br>{sig.html}", sig.template_name or "", sig.verification_code or ""
    mailer.deliver(row, sender.entra_object_id)
    audit.record(db, "system", "email.sent" if row.status == "sent" else "email.send_failed", "sent_email", row.id,
                 rule=rule.id, recipients=len(to), error=row.error[:200])
    return row


# ---------------------------------------------------------------- birthdays and work anniversaries

def due_celebrations(db: Session, rule: AutoSendRule, now: datetime) -> list[tuple[Employee, dict[str, Any], str]]:
    """(person, their event, key) due today in the rule's local time and not yet sent."""
    local = local_now(rule, now)
    hh, mm = (int(x) for x in rule.send_time.split(":"))
    if (local.hour, local.minute) < (hh, mm):
        return []
    today = local.date()
    sent = set(db.scalars(select(AutoSend.key).where(AutoSend.rule_id == rule.id)))
    out = []
    for e in db.scalars(select(Employee).where(Employee.active)):
        if not _in_scope(rule, e):
            continue
        for ev in occasions.person_events(e, today, today):
            if ev["occasion"] == rule.kind:
                key = f"{rule.kind}:{e.id}:{today.year}"
                if key not in sent:
                    out.append((e, ev, key))
    return out


def run_celebrations(db: Session, rule: AutoSendRule, t: OccasionTemplate, now: datetime) -> dict[str, int]:
    done = {"sent": 0, "failed": 0}
    sender = db.scalar(select(Employee).where(Employee.email == rule.sender_email.lower()))
    if sender is None:
        rule.last_error = f"The sender {rule.sender_email} isn't in SignGuard's directory."
        return done
    for person, ev, key in due_celebrations(db, rule, now):
        claim = _claim(db, rule, key)
        if claim is None:
            continue
        values = {"honoree_name": person.name, "honoree_first_name": occasions.first_name(person.name),
                  "honoree_title": person.job_title or "", "honoree_department": person.department or "",
                  "occasion_date": occasions.date_label(ev["date"]), "years": str(ev.get("years") or "")}
        row = _send(db, rule, t, sender, [person.email], values, claim)
        done["sent" if row.status == "sent" else "failed"] += 1
        db.commit()
    return done


# ---------------------------------------------------------------- meeting reminders

def _when(iso: str) -> datetime:
    return datetime.fromisoformat(iso.rstrip("Z")[:26])


def _meeting_time(start_utc: datetime, offset: int) -> str:
    local = start_utc + timedelta(minutes=offset)
    return f"{local:%a} {local.day} {local:%b}, {local:%I:%M %p}".replace(" 0", " ")


def run_meetings(db: Session, rule: AutoSendRule, t: OccasionTemplate, now: datetime) -> dict[str, int]:
    """Meetings starting within the next hours_before hours, organised by people in scope."""
    done = {"sent": 0, "failed": 0}
    if not mailer.status()["configured"]:
        rule.last_error = mailer.status()["help"]
        return done
    rules = signature.recipient_rules(db)
    end = now + timedelta(hours=rule.hours_before)
    token = mailer.get_token()
    organisers = [e for e in db.scalars(select(Employee).where(Employee.active).order_by(Employee.id)) if _in_scope(rule, e)][:MAX_ORGANISERS]
    for org in organisers:
        url = (f"{mailer.GRAPH}/users/{org.entra_object_id or org.email}/calendarView?startDateTime={now:%Y-%m-%dT%H:%M:%S}Z"
               f"&endDateTime={end:%Y-%m-%dT%H:%M:%S}Z&$top=50"
               "&$select=id,iCalUId,subject,start,location,attendees,isCancelled,isOrganizer,onlineMeeting,onlineMeetingUrl")
        resp = mailer.graph_get(url, token)
        if resp.status_code == 403:
            rule.last_error = ("Microsoft refused to share calendars: SignGuard's app registration needs the Microsoft Graph "
                               "application permission Calendars.Read, with admin consent.")
            return done
        if resp.status_code != 200:
            continue  # no mailbox (unlicensed account) or a passing error: the next scan tries again
        for ev in resp.json().get("value", []):
            if ev.get("isCancelled") or not ev.get("isOrganizer"):
                continue
            start = _when((ev.get("start") or {}).get("dateTime", ""))
            if not (now <= start <= end):
                continue
            place = ((ev.get("onlineMeeting") or {}).get("joinUrl") or ev.get("onlineMeetingUrl")
                     or (ev.get("location") or {}).get("displayName") or "")
            attendees = [a.get("emailAddress") or {} for a in ev.get("attendees") or []][:MAX_ATTENDEES]
            for a in attendees:
                addr = (a.get("address") or "").strip().lower()
                if not addr or addr == org.email.lower() or (rule.external_only and rules.check(addr)[0]):
                    continue
                claim = _claim(db, rule, f"meeting:{ev.get('iCalUId') or ev.get('id')}:{start:%Y%m%d%H%M}:{addr}")
                if claim is None:
                    continue
                name = a.get("name") or addr.split("@")[0]
                values = {"honoree_name": name, "honoree_first_name": occasions.first_name(name),
                          "meeting_subject": ev.get("subject") or "our meeting", "meeting_time": _meeting_time(start, rule.utc_offset_minutes),
                          "meeting_place": place, "occasion_date": occasions.date_label(start.date())}
                row = _send(db, rule, t, org, [addr], values, claim)
                done["sent" if row.status == "sent" else "failed"] += 1
                db.commit()
    return done


# ---------------------------------------------------------------- the scheduler

def _meetings_due(db: Session, now: datetime, force: bool) -> bool:
    row = db.get(Setting, "autosend.last_meeting_scan")
    last = datetime.fromisoformat(row.value) if row and row.value else None
    if not force and last and now - last < MEETING_SCAN_EVERY:
        return False
    row = row or Setting(key="autosend.last_meeting_scan")
    row.value, row.updated_by, row.updated_at = now.isoformat(), "system", now
    db.add(row)
    db.commit()
    return True


def run_due(db: Session, now: datetime | None = None, force: bool = False) -> dict[str, Any]:
    """Send everything that's due for every approved, switched-on rule. Safe to call as often as you like."""
    now = now or utcnow()
    summary: dict[str, Any] = {"rules": 0, "sent": 0, "failed": 0, "errors": []}
    rules = db.scalars(select(AutoSendRule).where(AutoSendRule.enabled, AutoSendRule.status == "approved")).all()
    scan_meetings = any(r.kind == "meeting_reminder" for r in rules) and _meetings_due(db, now, force)
    for rule in rules:
        t = db.get(OccasionTemplate, rule.template_id)
        if t is None or t.status != "approved":
            rule.last_error = "Its template isn't approved any more, so nothing is sent."
            db.commit()
            continue
        if rule.kind == "meeting_reminder" and not scan_meetings:
            continue
        summary["rules"] += 1
        rule.last_error = ""
        try:
            done = run_meetings(db, rule, t, now) if rule.kind == "meeting_reminder" else run_celebrations(db, rule, t, now)
        except Exception as exc:  # noqa: BLE001  one rule's failure never stops the others
            log.exception("Automatic emails failed for rule %s", rule.id)
            db.rollback()
            done, rule.last_error = {"sent": 0, "failed": 0}, f"Stopped: {str(exc)[:300]}"
        rule.last_run_at = now
        summary["sent"] += done["sent"]
        summary["failed"] += done["failed"]
        if rule.last_error:
            summary["errors"].append({"rule": rule.name, "error": rule.last_error})
        db.commit()
    return summary


def upcoming(db: Session, rule: AutoSendRule, days: int = 30) -> list[dict[str, Any]]:
    """Who gets a birthday or anniversary email in the next days (nothing is sent). Meetings: none listed,
    since they come from live calendars at send time."""
    if rule.kind == "meeting_reminder":
        return []
    today = local_now(rule, utcnow()).date()
    sent = set(db.scalars(select(AutoSend.key).where(AutoSend.rule_id == rule.id)))
    out = []
    for e in db.scalars(select(Employee).where(Employee.active).order_by(Employee.name)):
        if _in_scope(rule, e):
            for ev in occasions.person_events(e, today, today + timedelta(days=days)):
                if ev["occasion"] == rule.kind:
                    out.append({"name": e.name, "email": e.email, "date": ev["date"], "years": ev.get("years"),
                                "already_sent": f"{rule.kind}:{e.id}:{ev['date'].year}" in sent})
    return sorted(out, key=lambda x: x["date"])

