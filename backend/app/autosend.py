"""Automatic emails: SignGuard sends them on its own once an admin has approved the rule.

Kinds of rule:
- People's dates: birthday, work anniversary, wedding anniversary (only when the person chose to share it).
- People's moments HR records (PersonEvent): promotion, onboarding (also each person's first day from the
  directory), achievement, farewell, custom.
- Festivals and company days (the occasion calendar).
- Scheduled emails: daily, weekdays, weekly, monthly, yearly or custom (cron, in the rule's local time).
- Meeting reminders: read from Outlook calendars (Microsoft Graph, Calendars.Read), sent from the organiser.

What every email is: the wording (an approved template, or text the prompt library generates once per rule and
day, with {{placeholders}} filled in for each person) in the email body, then the sender's own official
signature exactly as approved. Occasion text never goes inside the signature: the signature is built by the
same code as for any email and added after the message unchanged.

Safety: nothing incomplete is sent (it's recorded as failed with the reason); a key per rule and occasion is
committed before sending, so nothing is ever sent twice; passing Microsoft failures are retried automatically;
in "approve each" mode every email waits for an admin; failures are emailed to the rule's author once a day.
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import audit, mailer, occasions, schedule, signature
from .models import (AutoSend, AutoSendRule, Employee, OccasionDay, OccasionTemplate, PersonEvent, SentEmail, Setting,
                     Template, utcnow)

log = logging.getLogger("signguard.autosend")
KINDS = {
    "birthday": "Birthday", "work_anniversary": "Work anniversary", "wedding_anniversary": "Wedding anniversary",
    "festival": "Festival or company day", "promotion": "Promotion", "onboarding": "Onboarding (first day)",
    "achievement": "Achievement", "farewell": "Farewell", "custom_event": "Custom occasion",
    "meeting_reminder": "Meeting reminder", "scheduled": "Scheduled email",
}
DATE_KINDS = {"birthday", "work_anniversary", "wedding_anniversary"}
EVENT_KINDS = {"promotion", "onboarding", "achievement", "farewell", "custom_event"}
PERSON_KINDS = DATE_KINDS | EVENT_KINDS
# The prompt-library purpose each kind writes for (custom events and scheduled emails use the rule's own).
KIND_PURPOSE = {"birthday": "birthday", "work_anniversary": "work_anniversary", "wedding_anniversary": "wedding_anniversary",
                "festival": "festival", "promotion": "promotion", "onboarding": "onboarding", "achievement": "achievement",
                "farewell": "farewell", "custom_event": "congratulations", "meeting_reminder": "meeting_reminder",
                "scheduled": "professional"}
MEETING_SCAN_EVERY = timedelta(minutes=15)
MAX_ATTENDEES = 25
MAX_ORGANISERS = 300
MAX_PER_RUN = 500
LOOK_BACK = 7  # days: an occasion moved to a later working day is still found


@dataclass
class Occurrence:
    key: str
    when: date                      # the day it's sent (after the holiday rule)
    at: time                        # local time of day
    original: date                  # the day of the occasion itself
    about: Employee | None = None   # the person it's about (birthdays...), if any
    values: dict[str, str] = field(default_factory=dict)
    note: str = ""                  # e.g. "moved from Sunday 14 Dec (weekend)"


# ---------------------------------------------------------------- calendars and holidays

def local_now(rule: AutoSendRule, now: datetime) -> datetime:
    return now + timedelta(minutes=rule.utc_offset_minutes)


def to_utc(rule: AutoSendRule, d: date, t: time) -> datetime:
    return datetime.combine(d, t) - timedelta(minutes=rule.utc_offset_minutes)


def holidays(db: Session, years: set[int]) -> dict[date, str]:
    out = {}
    for d in db.scalars(select(OccasionDay).where(OccasionDay.is_holiday)):
        for y in years if d.yearly else {d.day.year}:
            try:
                out[d.day.replace(year=y)] = d.name
            except ValueError:  # 29 Feb in a normal year
                pass
    return out


def _weekend(rule: AutoSendRule) -> set[int]:
    return {int(x) for x in (rule.weekend_days or "").split(",") if x.strip().isdigit()}


def why_closed(rule: AutoSendRule, d: date, closed: dict[date, str]) -> str:
    if d in closed:
        return closed[d]
    return "weekend" if d.weekday() in _weekend(rule) else ""


def shift(rule: AutoSendRule, d: date, closed: dict[date, str]) -> tuple[date | None, str]:
    """The day to send an occasion that falls on d, by the rule's holiday setting, and a note if it moved."""
    reason = why_closed(rule, d, closed)
    if not reason or rule.holiday_rule == "send":
        return d, ""
    if rule.holiday_rule == "skip":
        return None, f"skipped: {d:%a} {d.day} {d:%b} is a {reason}" if reason == "weekend" else f"skipped: {reason}"
    step = 1 if rule.holiday_rule == "next" else -1
    x = d
    for _ in range(14):
        x += timedelta(days=step)
        if not why_closed(rule, x, closed):
            return x, f"moved from {d:%a} {d.day} {d:%b} ({reason})"
    return d, ""


# ---------------------------------------------------------------- who and what is due

def _depts(rule: AutoSendRule) -> set[str]:
    return {d.strip().lower() for d in rule.departments.split(",") if d.strip()}


def _in_scope(rule: AutoSendRule, e: Employee) -> bool:
    d = _depts(rule)
    return e.active and (not d or (e.department or "").lower() in d)


def _person_values(e: Employee, d: date, years: Any = None, note: str = "") -> dict[str, str]:
    return {"honoree_name": e.name, "honoree_first_name": occasions.first_name(e.name), "honoree_title": e.job_title or "",
            "honoree_department": e.department or "", "occasion_date": occasions.date_label(d),
            "years": str(years or ""), "event_note": note}


def _send_time(rule: AutoSendRule) -> time:
    hh, mm = (int(x) for x in (rule.send_time or "09:00").split(":"))
    return time(hh, mm)


def occurrences(db: Session, rule: AutoSendRule, start: date, end: date) -> list[Occurrence]:
    """Every occasion of this rule whose sending day falls between start and end (local dates)."""
    closed = holidays(db, {start.year, end.year, start.year - 1})
    lo, hi = start - timedelta(days=LOOK_BACK), end + timedelta(days=LOOK_BACK)
    raw: list[tuple[str, date, time, Employee | None, dict[str, str]]] = []
    at = _send_time(rule)
    if rule.kind in DATE_KINDS:
        for e in db.scalars(select(Employee).where(Employee.active)):
            if _in_scope(rule, e):
                for ev in occasions.person_events(e, lo, hi):
                    if ev["occasion"] == rule.kind:
                        raw.append((f"{rule.kind}:{e.id}:{ev['date']:%Y}", ev["date"], at, e, _person_values(e, ev["date"], ev.get("years"))))
    elif rule.kind in EVENT_KINDS:
        q = select(PersonEvent).where(PersonEvent.occasion == rule.kind, PersonEvent.day >= lo, PersonEvent.day <= hi)
        for pe in db.scalars(q):
            e = db.get(Employee, pe.employee_id)
            if e and _in_scope(rule, e):
                raw.append((f"event:{pe.id}", pe.day, at, e, _person_values(e, pe.day, note=pe.note)))
        if rule.kind == "onboarding":  # everyone's first day, straight from the directory
            for e in db.scalars(select(Employee).where(Employee.active, Employee.joined_on >= lo, Employee.joined_on <= hi)):
                if _in_scope(rule, e):
                    raw.append((f"onboarding:{e.id}:{e.joined_on:%Y%m%d}", e.joined_on, at, e, _person_values(e, e.joined_on)))
    elif rule.kind == "festival":
        for d in db.scalars(select(OccasionDay)):
            on = occasions.day_on(d, lo, hi)
            if on:
                raw.append((f"day:{d.id}:{on:%Y%m%d}", on, at, None,
                            {"festival_name": d.name, "occasion_date": occasions.date_label(on)}))
    elif rule.kind == "scheduled" and rule.cron:
        x = lo
        while x <= hi:
            if (not rule.start_date or x >= rule.start_date) and (not rule.end_date or x <= rule.end_date):
                for t in schedule.times_on(rule.cron, x):
                    raw.append((f"sched:{x:%Y%m%d}T{t:%H%M}", x, t, None, {"occasion_date": occasions.date_label(x)}))
            x += timedelta(days=1)
    out = []
    for key, original, t, about, values in raw:
        when, note = shift(rule, original, closed)
        if when and start <= when <= end:
            out.append(Occurrence(key, when, t, original, about, values, note))
    return sorted(out, key=lambda o: (o.when, o.at, o.key))


def due(db: Session, rule: AutoSendRule, now: datetime) -> list[Occurrence]:
    """Occasions to send now: their day is today (local), their time has passed, not sent yet. A scheduled time
    from before the rule was switched on is never sent late."""
    today = local_now(rule, now).date()
    sent = set(db.scalars(select(AutoSend.key).where(AutoSend.rule_id == rule.id)))
    out = []
    for o in occurrences(db, rule, today, today):
        at_utc = to_utc(rule, o.when, o.at)
        if o.key in sent or at_utc > now:
            continue
        if rule.kind == "scheduled" and rule.enabled_at and at_utc < rule.enabled_at:
            continue
        out.append(o)
    return out


# ---------------------------------------------------------------- recipients, sender, wording

def _employee(db: Session, email: str) -> Employee | None:
    return db.scalar(select(Employee).where(Employee.email == (email or "").strip().lower(), Employee.active)) if email else None


def _list(text: str) -> list[str]:
    return list(dict.fromkeys(x.strip().lower() for x in (text or "").replace(";", ",").replace("\n", ",").split(",") if x.strip()))


def deliveries(db: Session, rule: AutoSendRule, o: Occurrence) -> list[tuple[list[str], list[str], dict[str, str]]]:
    """(to, cc, values) for each email this occasion sends. Broadcasts are sent one personalised email each."""
    cc_extra = _list(rule.cc)
    if o.about is not None:
        p = o.about
        if rule.recipient_mode == "person":
            return [([p.email], cc_extra, o.values)]
        if rule.recipient_mode == "person_cc_manager":
            mgr = _employee(db, p.manager_email)
            return [([p.email], list(dict.fromkeys(([mgr.email] if mgr else []) + cc_extra)), o.values)]
        if rule.recipient_mode == "team":
            to = [e.email for e in db.scalars(select(Employee).where(Employee.active, Employee.department == p.department))
                  if e.id != p.id][:MAX_PER_RUN]
            return [(to, cc_extra, o.values)] if to else []
        if rule.recipient_mode == "everyone":
            to = [e.email for e in db.scalars(select(Employee).where(Employee.active)) if e.id != p.id][:MAX_PER_RUN]
            return [(to, cc_extra, o.values)] if to else []
        return [(_list(rule.recipients)[:MAX_PER_RUN], cc_extra, o.values)] if _list(rule.recipients) else []
    # Not about one person (festivals, scheduled emails): one personalised email per recipient.
    if rule.recipient_mode == "list":
        people = [(_employee(db, a), a) for a in _list(rule.recipients)]
    else:
        q = select(Employee).where(Employee.active).order_by(Employee.name)
        people = [(e, e.email) for e in db.scalars(q) if rule.recipient_mode == "everyone" or _in_scope(rule, e)]
    out = []
    for e, addr in people[:MAX_PER_RUN]:
        name = e.name if e else addr.split("@")[0].replace(".", " ").title()
        vals = {**o.values, "honoree_name": name, "honoree_first_name": occasions.first_name(name),
                "honoree_title": e.job_title if e else "", "honoree_department": e.department if e else ""}
        out.append(([addr], cc_extra, vals))
    return out


def sender_for(db: Session, rule: AutoSendRule, about: Employee | None) -> Employee | None:
    if rule.sender_mode == "manager" and about is not None:
        mgr = _employee(db, about.manager_email)
        if mgr:
            return mgr
    return _employee(db, rule.sender_email)


@dataclass
class Wording:
    subject: str
    message: str
    image_url: str = ""
    image_alt: str = ""
    cta_text: str = ""
    cta_url: str = ""
    signature_template_id: int | None = None
    template_id: int | None = None
    engine: str = "template"


def wording(db: Session, rule: AutoSendRule, today: date) -> tuple[Wording | None, str]:
    """What the email says, with {{placeholders}}. Prompt-library text is generated once per rule and day and
    kept, so every person that day gets the same approved-style wording, personalised by placeholders."""
    if rule.content_mode == "template":
        t = db.get(OccasionTemplate, rule.template_id) if rule.template_id else None
        if t is None or t.status != "approved":
            return None, "Its template isn't approved any more, so nothing is sent."
        return Wording(t.subject, t.message, t.image_url, t.image_alt, t.cta_text, t.cta_url, t.signature_template_id, t.id), ""
    key = f"autosend.text.{rule.id}.{today:%Y%m%d}"
    row = db.get(Setting, key)
    if row and row.value:
        data = json.loads(row.value)
    else:
        purpose = rule.prompt_occasion or KIND_PURPOSE.get(rule.kind, "professional")
        got = occasions.generate(purpose, rule.tone, rule.language, 1, "", rule.prompt_text if purpose == "custom" else "")
        v = got["variants"][0]
        data = {"subject": rule.subject_hint or v["subject"], "message": v["message"], "engine": got["engine"]}
        db.add(Setting(key=key, value=json.dumps(data), updated_by="system", updated_at=utcnow()))
        db.commit()
    return Wording(data["subject"], data["message"], engine=data.get("engine", "built-in")), ""


def compose(db: Session, rule: AutoSendRule, w: Wording, sender: Employee, to: list[str], cc: list[str],
            values: dict[str, str], dry_run: bool = False) -> tuple[str, str, list[str], str, str]:
    """(subject, full html, problems, signature name, verification code). The message block comes first; the
    sender's signature is added after it exactly as signature.build makes it, with nothing occasion-related inside."""
    from . import extras
    from .routers.occasions import ComposeIn, _values
    base = _values(db, sender, ComposeIn(honoree_name=values.get("honoree_name", ""), recipients=to), KIND_PURPOSE.get(rule.kind, "professional"), None)
    base.update({k: v for k, v in values.items() if v})
    subject, message, _ = occasions.tidy(w.subject, w.message)
    problems = occasions.blocking(subject, message, base)
    brand = extras.get_brand(db)
    block = occasions.message_html(message, base, image_url=w.image_url, image_alt=w.image_alt, cta_text=w.cta_text,
                                   cta_url=w.cta_url, font=brand.font_family, color=brand.primary_color)
    sig_id = rule.signature_template_id or w.signature_template_id
    sig = signature.build(db, sender, to + cc, "new", None, dry_run=dry_run, source="signguard", occasion_template_id=sig_id)
    if not sig.html:
        problems.append("No signature applies to this sender")
    return occasions.fill(subject, base)[:300], f"{block}<br>{sig.html}", problems, sig.template_name or "", sig.verification_code or ""


# ---------------------------------------------------------------- sending

def _claim(db: Session, rule: AutoSendRule, key: str) -> AutoSend | None:
    """Reserve this send (committed before anything goes out); None if it was already sent."""
    key = key[:300]
    if db.scalar(select(AutoSend.id).where(AutoSend.rule_id == rule.id, AutoSend.key == key)):
        return None
    row = AutoSend(rule_id=rule.id, key=key)
    db.add(row)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return None
    return row


def _record(db: Session, rule: AutoSendRule, w: Wording, sender: Employee, to: list[str], cc: list[str],
            values: dict[str, str], claim: AutoSend | None, source: str = "auto", subject_prefix: str = "") -> SentEmail:
    subject, html, problems, sig_name, code = compose(db, rule, w, sender, to, cc, values)
    row = SentEmail(sender_email=sender.email, recipients=",".join(to), cc=",".join(cc), subject=(subject_prefix + subject)[:300],
                    source=source, template_id=w.template_id, signature_name=sig_name, verification_code=code, rule_id=rule.id)
    db.add(row)
    db.flush()
    if claim is not None:
        claim.sent_email_id = row.id
    if problems:
        row.status, row.error = "failed", "Not sent, the message is incomplete: " + "; ".join(problems)
    elif rule.approval == "each" and source == "auto":
        row.status, row.body_html = "held", html
        audit.record(db, "system", "email.held_for_approval", "sent_email", row.id, rule=rule.id)
    else:
        row.body_html = html
        mailer.deliver(row, sender.entra_object_id)
        audit.record(db, "system", "email.sent" if row.status == "sent" else "email.send_failed", "sent_email", row.id,
                     rule=rule.id, recipients=len(to) + len(cc), error=row.error[:200])
    return row


def _count(done: dict[str, int], row: SentEmail) -> None:
    done["sent" if row.status == "sent" else "held" if row.status == "held" else "failed"] += 1
    if row.status == "failed" and not row.next_attempt_at:
        done["final"] += 1  # won't fix itself: worth telling the author


def run_rule(db: Session, rule: AutoSendRule, now: datetime) -> dict[str, int]:
    done = {"sent": 0, "failed": 0, "held": 0, "final": 0}
    occs = due(db, rule, now)
    if not occs:
        return done
    w, problem = wording(db, rule, local_now(rule, now).date())
    if w is None:
        rule.last_error = problem
        return done
    sent_count = 0
    for o in occs:
        sender = sender_for(db, rule, o.about)
        if sender is None:
            rule.last_error = f"The sender {rule.sender_email or '(none)'} isn't in SignGuard's directory."
            return done
        claim = _claim(db, rule, o.key)
        if claim is None:
            continue
        for to, cc, values in deliveries(db, rule, o):
            if sent_count >= MAX_PER_RUN:
                break
            row = _record(db, rule, w, sender, to, cc, values, claim)
            _count(done, row)
            sent_count += 1
            claim = None  # one key per occasion; further emails of a broadcast link through the rule
            db.commit()
    return done


# ---------------------------------------------------------------- meeting reminders

def _when(iso: str) -> datetime:
    return datetime.fromisoformat(iso.rstrip("Z")[:26])


def _meeting_time(start_utc: datetime, offset: int) -> str:
    local = start_utc + timedelta(minutes=offset)
    return f"{local:%a} {local.day} {local:%b}, {local:%I:%M %p}".replace(", 0", ", ")


def run_meetings(db: Session, rule: AutoSendRule, now: datetime) -> dict[str, int]:
    """Meetings starting within the next hours_before hours, organised by people in scope."""
    done = {"sent": 0, "failed": 0, "held": 0, "final": 0}
    if not mailer.status()["configured"]:
        rule.last_error = mailer.status()["help"]
        return done
    w, problem = wording(db, rule, local_now(rule, now).date())
    if w is None:
        rule.last_error = problem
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
            continue
        for ev in resp.json().get("value", []):
            if ev.get("isCancelled") or not ev.get("isOrganizer"):
                continue
            start = _when((ev.get("start") or {}).get("dateTime", ""))
            if not (now <= start <= end):
                continue
            place = ((ev.get("onlineMeeting") or {}).get("joinUrl") or ev.get("onlineMeetingUrl")
                     or (ev.get("location") or {}).get("displayName") or "")
            for a in [x.get("emailAddress") or {} for x in ev.get("attendees") or []][:MAX_ATTENDEES]:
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
                row = _record(db, rule, w, org, [addr], _list(rule.cc), values, claim)
                _count(done, row)
                db.commit()
    return done


# ---------------------------------------------------------------- retries and failure notices

def retry_due(db: Session, now: datetime, gave_up: dict[int, int] | None = None) -> int:
    """Automatic second, third and fourth tries for passing failures (Microsoft busy, network). gave_up collects,
    per rule, emails that failed their last try."""
    n = 0
    for row in db.scalars(select(SentEmail).where(SentEmail.status == "failed", SentEmail.next_attempt_at.is_not(None),
                                                  SentEmail.next_attempt_at <= now)).all():
        if not row.body_html:
            row.next_attempt_at = None
            continue
        sender = db.scalar(select(Employee).where(Employee.email == row.sender_email))
        mailer.deliver(row, sender.entra_object_id if sender else None)
        audit.record(db, "system", "email.sent" if row.status == "sent" else "email.send_failed", "sent_email", row.id,
                     attempt=row.attempts, automatic_retry=True, error=row.error[:200])
        if gave_up is not None and row.status == "failed" and not row.next_attempt_at and row.rule_id:
            gave_up[row.rule_id] = gave_up.get(row.rule_id, 0) + 1
        db.commit()
        n += 1
    return n


def notify_failures(db: Session, rule: AutoSendRule, failed: int, now: datetime) -> None:
    """Tell the rule's author (by email, from their own mailbox) once a day when emails failed. The rule also
    shows the error in SignGuard, which works even when email itself is what's broken."""
    if not failed:
        return
    key = f"autosend.notified.{rule.id}.{local_now(rule, now):%Y%m%d}"
    if db.get(Setting, key):
        return
    db.add(Setting(key=key, value="1", updated_by="system", updated_at=now))
    author = _employee(db, rule.created_by)
    if author is None:
        db.commit()
        return
    from html import escape
    body = (f"<p>SignGuard couldn't send {failed} automatic email(s) for the rule <b>{escape(rule.name)}</b> today.</p>"
            f"<p>{escape(rule.last_error or 'Open Occasions → Automatic in SignGuard to see each email and its reason.')}</p>"
            "<p>Failed emails that can be retried are retried automatically; you can also try them again from SignGuard.</p>")
    row = SentEmail(sender_email=author.email, recipients=author.email, subject=f"SignGuard: {failed} automatic email(s) failed",
                    body_html=body, source="notice", rule_id=rule.id)
    db.add(row)
    db.flush()
    mailer.deliver(row, author.entra_object_id)
    db.commit()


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
    """Send everything due for every approved, switched-on rule, and retry passing failures. Safe to call often."""
    now = now or utcnow()
    gave_up: dict[int, int] = {}
    summary: dict[str, Any] = {"rules": 0, "sent": 0, "failed": 0, "held": 0, "retried": retry_due(db, now, gave_up), "errors": []}
    rules = db.scalars(select(AutoSendRule).where(AutoSendRule.enabled, AutoSendRule.status == "approved")).all()
    scan_meetings = any(r.kind == "meeting_reminder" for r in rules) and _meetings_due(db, now, force)
    for rule in rules:
        if rule.kind == "meeting_reminder" and not scan_meetings:
            continue
        if rule.end_date and local_now(rule, now).date() > rule.end_date:
            continue
        summary["rules"] += 1
        rule.last_error = ""
        try:
            done = run_meetings(db, rule, now) if rule.kind == "meeting_reminder" else run_rule(db, rule, now)
        except Exception as exc:  # noqa: BLE001  one rule's failure never stops the others
            log.exception("Automatic emails failed for rule %s", rule.id)
            db.rollback()
            done, rule.last_error = {"sent": 0, "failed": 0, "held": 0, "final": 0}, f"Stopped: {str(exc)[:300]}"
        rule.last_run_at = now
        for k in ("sent", "failed", "held"):
            summary[k] += done[k]
        if rule.last_error:
            summary["errors"].append({"rule": rule.name, "error": rule.last_error})
        db.commit()
        try:
            # Only failures that won't fix themselves; ones being retried are reported if their last try fails.
            notify_failures(db, rule, done["final"] + gave_up.get(rule.id, 0), now)
        except Exception:  # noqa: BLE001
            log.exception("Failure notice for rule %s failed", rule.id)
            db.rollback()
    return summary


def upcoming(db: Session, rule: AutoSendRule, days: int = 30) -> list[dict[str, Any]]:
    """What this rule will send in the next days (nothing is sent). Meetings come from live calendars, so none."""
    if rule.kind == "meeting_reminder":
        return []
    today = local_now(rule, utcnow()).date()
    sent = set(db.scalars(select(AutoSend.key).where(AutoSend.rule_id == rule.id)))
    out = []
    for o in occurrences(db, rule, today, today + timedelta(days=days))[:200]:
        emails = deliveries(db, rule, o)
        out.append({"date": o.when, "time": o.at.strftime("%H:%M"), "original_date": o.original, "note": o.note,
                    "about": o.about.name if o.about else (o.values.get("festival_name") or ""),
                    "emails": len(emails), "to": ", ".join(emails[0][0][:3]) + ("…" if emails and len(emails[0][0]) > 3 else "") if emails else "",
                    "already_sent": o.key in sent})
    return out


def sample(db: Session, rule: AutoSendRule, me: Employee) -> tuple[Occurrence, list[str]]:
    """A realistic occasion for a test email: the next upcoming one, or one about the person testing."""
    today = local_now(rule, utcnow()).date()
    nxt = occurrences(db, rule, today, today + timedelta(days=366))
    if nxt:
        o = nxt[0]
        emails = deliveries(db, rule, o)
        return o, emails[0][0] if emails else [me.email]
    values = _person_values(me, today, 1, "Your achievement")
    values.update({"festival_name": "a company celebration", "meeting_subject": "Project review",
                   "meeting_time": _meeting_time(datetime.combine(today, time(15, 0)), 0), "meeting_place": "Microsoft Teams"})
    return Occurrence("test", today, _send_time(rule), today, me, values), [me.email]


def signature_is_official(db: Session, template_id: int | None) -> bool:
    t = db.get(Template, template_id) if template_id else None
    return bool(t and t.live_version_id)
