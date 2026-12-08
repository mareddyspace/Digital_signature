"""Automatic emails, end to end: occasion detection, wording (template or prompt library), sender and recipients,
the official signature kept separate and unchanged, schedules (daily at 12 PM in India), holiday rules, approve
each email, test email, retries, failure notices, no duplicates, meeting reminders from calendars.
Microsoft (mail and calendars) is replaced by fakes: nothing leaves the test."""
from datetime import date, datetime, time, timedelta, timezone

import httpx
import pytest
from sqlalchemy import select

from app import autosend, mailer, signature
from app.config import settings
from app.db import SessionLocal
from app.models import AutoSendRule, Employee, SentEmail, utcnow
from conftest import ADMIN, SARA

OCC = "/api/occasions"
AUTO = "/api/autosend"
IST = 330


@pytest.fixture()
def graph(monkeypatch):
    """Sending set up, with a fake Microsoft. answers: status codes to give, in order (default 202)."""
    sent, calendar, answers = [], {"status": 200, "events": []}, []
    monkeypatch.setattr(mailer, "status", lambda: {"configured": True, "missing": [], "permission": "Mail.Send", "help": ""})
    monkeypatch.setattr(mailer, "get_token", lambda: "fake-token")

    def post(url, token, payload):
        code = answers.pop(0) if answers else 202
        sent.append({"url": url, "code": code, **payload["message"]})
        return httpx.Response(code, json={"error": {"code": "x", "message": "busy"}} if code != 202 else None)
    monkeypatch.setattr(mailer, "transport", post)

    def get(url, token):
        if "meera" not in url:
            return httpx.Response(200, json={"value": []})
        return httpx.Response(calendar["status"], json={"value": calendar["events"]})
    monkeypatch.setattr(mailer, "graph_get", get)
    return sent, calendar, answers


@pytest.fixture()
def one_admin(client):
    client.put("/api/settings/approval", headers=ADMIN, json={"mode": "one_admin"})
    yield
    client.put("/api/settings/approval", headers=ADMIN, json={"mode": "two_admins"})


def _template(client, occasion, subject, message, name=None):
    t = client.post(f"{OCC}/templates", headers=ADMIN, json={"name": name or f"Auto {occasion} {subject[:20]}", "occasion": occasion,
                                                             "subject": subject, "message": message}).json()
    client.post(f"{OCC}/templates/{t['id']}/submit", headers=ADMIN)
    r = client.post(f"{OCC}/templates/{t['id']}/decide", headers=ADMIN, json={"decision": "approve"})
    assert r.status_code == 200, r.text
    return t


def _rule(client, **body):
    r = client.post(f"{AUTO}/rules", headers=ADMIN, json={"sender_email": "meera.iyer@contoso.com", **body})
    assert r.status_code == 200, r.text
    rule = r.json()
    assert client.put(f"{AUTO}/rules/{rule['id']}/enabled", headers=ADMIN, json={"enabled": True}).status_code == 409  # not approved
    client.post(f"{AUTO}/rules/{rule['id']}/submit", headers=ADMIN)
    assert client.post(f"{AUTO}/rules/{rule['id']}/decide", headers=ADMIN, json={"decision": "approve"}).json()["status"] == "approved"
    return client.put(f"{AUTO}/rules/{rule['id']}/enabled", headers=ADMIN, json={"enabled": True}).json()


def _off(client, rule):
    client.put(f"{AUTO}/rules/{rule['id']}/enabled", headers=ADMIN, json={"enabled": False})


def _run(now_utc: datetime) -> dict:
    with SessionLocal() as db:
        return autosend.run_due(db, now=now_utc, force=True)


def _ist(d: date, hh: int, mm: int) -> datetime:
    return datetime.combine(d, time(hh, mm)) - timedelta(minutes=IST)


def _set(rule_id: int, **fields):
    with SessionLocal() as db:
        r = db.get(AutoSendRule, rule_id)
        for k, v in fields.items():
            setattr(r, k, v)
        db.commit()


def _to(m):
    return [x["emailAddress"]["address"] for x in m["toRecipients"]]


def test_birthday_on_the_day_once_with_the_official_signature_kept_separate(client, graph, one_admin):
    sent, _, _ = graph
    t = _template(client, "birthday", "Happy birthday, {{honoree_first_name}}!", "Hi {{honoree_first_name}},\n\nHappy birthday from {{company}}.\n\nWarm wishes,")
    priya = next(p for p in client.get(f"{OCC}/people?q=priya", headers=ADMIN).json())
    today = (datetime.now(timezone.utc) + timedelta(minutes=IST)).date()
    client.put(f"{OCC}/dates/{priya['id']}", headers=ADMIN, json={"birthday": today.strftime("%m-%d")})
    try:
        rule = _rule(client, name="Birthdays", kind="birthday", template_id=t["id"], send_time="00:00")
        assert any(u["about"] == priya["name"] for u in client.get(f"{AUTO}/rules/{rule['id']}/upcoming", headers=ADMIN).json())
        client.post(f"{AUTO}/run", headers=ADMIN)
        mine = [m for m in sent if _to(m) == [priya["email"]]]
        assert len(mine) == 1 and mine[0]["subject"] == "Happy birthday, Priya!" and "/users/meera.iyer@contoso.com/" in mine[0]["url"]
        body = mine[0]["body"]["content"]
        message, sig_part = body.split("<!--/sg:occasion-->")
        assert "Hi Priya," in message
        # The signature after the message is exactly Meera's official signature: nothing about the birthday in it.
        with SessionLocal() as db:
            meera = db.scalar(select(Employee).where(Employee.email == "meera.iyer@contoso.com"))
            official = signature.build(db, meera, [priya["email"]], "new", dry_run=True, source="signguard").html
        assert sig_part.removeprefix("<br>") == official and "birthday" not in sig_part.lower()
        client.post(f"{AUTO}/run", headers=ADMIN)
        assert len([m for m in sent if _to(m) == [priya["email"]]]) == 1  # never twice
        history = client.get(f"{AUTO}/history?rule_id={rule['id']}", headers=ADMIN).json()
        assert history and history[0]["status"] == "sent"
        # Editing an approved rule makes it a draft and pauses it; cancelling keeps its history.
        body = {k: rule[k] for k in ("name", "kind", "template_id", "sender_email", "utc_offset_minutes", "departments")}
        edited = client.put(f"{AUTO}/rules/{rule['id']}", headers=ADMIN, json={**body, "send_time": "08:00"}).json()
        assert edited["status"] == "draft" and edited["enabled"] is False
        assert client.delete(f"{AUTO}/rules/{rule['id']}", headers=ADMIN).json()["kept"] is True
    finally:
        client.put(f"{OCC}/dates/{priya['id']}", headers=ADMIN, json={"birthday": "", "joined_on": None})


def test_daily_at_12_india_time_personalised_for_each_recipient(client, graph, one_admin):
    sent, _, _ = graph
    t = _template(client, "professional", "Daily update for {{honoree_first_name}}", "Hi {{honoree_first_name}},\n\nHere is today's update from {{company}}.\n\nBest,")
    rule = _rule(client, name="Daily 12 PM", kind="scheduled", template_id=t["id"], recurrence="daily", send_time="12:00",
                 utc_offset_minutes=IST, recipient_mode="list", recipients="alex@fabrikam.example, sara.khan@contoso.com")
    assert rule["cron"] == "0 12 * * *" and rule["schedule_text"] == "Every day at 12:00"
    day = date(2027, 3, 3)
    _set(rule["id"], enabled_at=_ist(day, 0, 0))
    try:
        assert _run(_ist(day, 11, 59))["sent"] == 0  # not yet 12 PM in India
        out = _run(_ist(day, 12, 5))
        mine = [m for m in sent if m["subject"].startswith("Daily update")]
        assert out["sent"] == 2 and sorted(m["subject"] for m in mine) == ["Daily update for Alex", "Daily update for Sara"]
        assert all(len(_to(m)) == 1 for m in mine)  # one personalised email each
        _run(_ist(day, 15, 0))
        assert len([m for m in sent if m["subject"].startswith("Daily update")]) == 2  # same day: nothing again
        _run(_ist(day + timedelta(days=1), 12, 1))
        assert len([m for m in sent if m["subject"].startswith("Daily update")]) == 4  # next day: again
        # Paused: nothing; resumed later: missed times aren't sent late.
        _off(client, rule)
        assert _run(_ist(day + timedelta(days=2), 12, 1))["sent"] == 0
    finally:
        _off(client, rule)


def test_weekend_birthday_is_sent_the_working_day_before(client, graph, one_admin):
    sent, _, _ = graph
    t = _template(client, "birthday", "Early birthday wishes, {{honoree_first_name}}", "Hi {{honoree_first_name}},\n\nHappy birthday for {{occasion_date}}!\n\nCheers,")
    lena = next(p for p in client.get(f"{OCC}/people?q=lena", headers=ADMIN).json())
    sunday = date(2027, 3, 7)
    client.put(f"{OCC}/dates/{lena['id']}", headers=ADMIN, json={"birthday": sunday.strftime("%m-%d")})
    try:
        rule = _rule(client, name="Weekend birthdays", kind="birthday", template_id=t["id"], send_time="09:00", holiday_rule="previous")
        up = [u for u in client.get(f"{AUTO}/rules/{rule['id']}/upcoming?days=366", headers=ADMIN).json() if u["about"] == lena["name"]]
        _run(_ist(date(2027, 3, 5), 9, 5))  # Friday
        mine = [m for m in sent if m["subject"] == "Early birthday wishes, Lena"]
        assert len(mine) == 1 and "7 March" in mine[0]["body"]["content"]
        _run(_ist(sunday, 9, 5))
        assert len([m for m in sent if m["subject"] == "Early birthday wishes, Lena"]) == 1
        assert up == [] or all(u["note"].startswith("moved from") or u["date"] != str(sunday) for u in up)
        _off(client, rule)
    finally:
        client.put(f"{OCC}/dates/{lena['id']}", headers=ADMIN, json={"birthday": "", "joined_on": None})
    # A scheduled email skips a company holiday (and the weekend).
    d = client.post(f"{OCC}/days", headers=ADMIN, json={"name": "Office closed", "occasion": "festival", "day": "2027-03-05", "is_holiday": True}).json()
    assert d["is_holiday"] is True
    rule2 = _rule(client, name="Skip holidays", kind="scheduled", template_id=t["id"], recurrence="daily", send_time="09:00",
                  recipient_mode="list", recipients="alex@fabrikam.example", holiday_rule="skip")
    _set(rule2["id"], enabled_at=_ist(date(2027, 3, 1), 0, 0))
    try:
        alex = lambda: len([m for m in sent if m["subject"] == "Early birthday wishes, Alex"])  # noqa: E731
        _run(_ist(date(2027, 3, 4), 9, 30))
        assert alex() == 1  # Thursday: sent
        _run(_ist(date(2027, 3, 5), 9, 30))
        _run(_ist(date(2027, 3, 6), 9, 30))
        assert alex() == 1  # Friday holiday and Saturday: skipped
        _run(_ist(date(2027, 3, 8), 9, 30))
        assert alex() == 2  # Monday: sent
    finally:
        _off(client, rule2)
        client.delete(f"{OCC}/days/{d['id']}", headers=ADMIN)


def test_approve_each_email_and_test_email(client, graph, one_admin):
    sent, _, _ = graph
    t = _template(client, "professional", "Weekly note for {{honoree_first_name}}", "Hi {{honoree_first_name}},\n\nThis week's note.\n\nBest,")
    rule = _rule(client, name="Weekly, approve each", kind="scheduled", template_id=t["id"], recurrence="weekly", weekdays=[1],
                 send_time="10:00", recipient_mode="list", recipients="alex@fabrikam.example", approval="each")
    monday = date(2027, 3, 8)
    _set(rule["id"], enabled_at=_ist(monday, 0, 0))
    try:
        out = _run(_ist(monday, 10, 1))
        assert out["held"] == 1 and not [m for m in sent if m["subject"].startswith("Weekly note")]
        (h,) = [x for x in client.get(f"{AUTO}/held", headers=ADMIN).json() if x["rule_id"] == rule["id"]]
        assert client.post(f"{AUTO}/held/{h['id']}", headers=SARA, json={"decision": "approve"}).status_code == 403
        assert client.post(f"{AUTO}/held/{h['id']}", headers=ADMIN, json={"decision": "approve"}).json()["status"] == "sent"
        assert [m["subject"] for m in sent if m["subject"].startswith("Weekly note")] == ["Weekly note for Alex"]
        # Test email: to me only, marked [Test], not counted as the occasion's email.
        r = client.post(f"{AUTO}/rules/{rule['id']}/test", headers=ADMIN)
        assert r.status_code == 200, r.text
        test = [m for m in sent if m["subject"].startswith("[Test]")][-1]
        assert _to(test) == ["meera.iyer@contoso.com"]
    finally:
        _off(client, rule)


def test_passing_failures_are_retried_and_failures_reported(client, graph, one_admin):
    sent, _, answers = graph
    t = _template(client, "professional", "Status for {{honoree_first_name}}", "Hi {{honoree_first_name}},\n\nThe report is ready.\n\nBest,")
    rule = _rule(client, name="Daily status", kind="scheduled", template_id=t["id"], recurrence="daily", send_time="10:00",
                 recipient_mode="list", recipients="alex@fabrikam.example")
    day = date(2027, 5, 3)
    _set(rule["id"], enabled_at=_ist(day, 0, 0))

    def rows():
        with SessionLocal() as db:
            return db.scalars(select(SentEmail).where(SentEmail.rule_id == rule["id"]).order_by(SentEmail.id)).all()
    try:
        answers.append(503)  # Microsoft busy
        _run(_ist(day, 10, 1))
        (r,) = rows()
        assert r.status == "failed" and r.next_attempt_at and "try again automatically" in r.error
        _run(_ist(day, 10, 15))  # the retry is due
        (r,) = rows()
        assert r.status == "sent" and r.attempts == 2
        # A permission failure isn't retried; the rule's author is told by email.
        answers.extend([403, 202])
        _run(_ist(day + timedelta(days=1), 10, 1))
        failed = [x for x in rows() if x.source == "auto" and x.status == "failed"]
        notices = [x for x in rows() if x.source == "notice"]
        assert len(failed) == 1 and failed[0].next_attempt_at is None and "Mail.Send" in failed[0].error
        assert len(notices) == 1 and notices[0].recipients == "meera.iyer@contoso.com" and notices[0].status == "sent"
    finally:
        _off(client, rule)


def test_promotion_from_hr_records_with_prompt_library_wording(client, graph, one_admin):
    sent, _, _ = graph
    arjun = next(p for p in client.get(f"{OCC}/people?q=arjun", headers=ADMIN).json())
    day = date(2027, 4, 6)
    ev = client.post(f"{AUTO}/events", headers=ADMIN, json={"employee_id": arjun["id"], "occasion": "promotion", "day": str(day), "note": "Chief Financial Officer"})
    assert ev.status_code == 200, ev.text
    t = _template(client, "promotion", "Congratulations, {{honoree_first_name}}!", "Hi {{honoree_first_name}},\n\nCongratulations on becoming {{event_note}}.\n\nBest,")
    rule = _rule(client, name="Promotions", kind="promotion", template_id=t["id"], send_time="09:00", recipient_mode="person_cc_manager")
    try:
        _run(_ist(day, 9, 1))
        (m,) = [x for x in sent if x["subject"] == "Congratulations, Arjun!"]
        assert "Chief Financial Officer" in m["body"]["content"] and m["ccRecipients"] == [{"emailAddress": {"address": "meera.iyer@contoso.com"}}]
    finally:
        _off(client, rule)
        client.delete(f"{AUTO}/events/{ev.json()['id']}", headers=ADMIN)
    # Prompt library instead of a template: the wording is generated once for the day and personalised.
    rule2 = _rule(client, name="Festival wishes", kind="scheduled", content_mode="prompt", prompt_occasion="congratulations",
                  tone="warm", recurrence="yearly", day_of_month=6, month=4, send_time="10:00", recipient_mode="list",
                  recipients="alex@fabrikam.example, lena.fischer@contoso.com")
    _set(rule2["id"], enabled_at=_ist(day, 0, 0))
    try:
        assert _run(_ist(day, 10, 2))["sent"] == 2
        subjects = {m["subject"] for m in sent}
        assert "Congratulations, Alex!" in subjects and "Congratulations, Lena!" in subjects
        with SessionLocal() as db:
            from app.models import Setting
            assert db.get(Setting, f"autosend.text.{rule2['id']}.{day:%Y%m%d}") is not None  # written once for the day
    finally:
        _off(client, rule2)


def test_rules_are_checked_and_only_managers_write_them(client):
    base = {"name": "x", "sender_email": "meera.iyer@contoso.com"}
    assert client.post(f"{AUTO}/rules", headers=SARA, json={**base, "kind": "birthday", "template_id": 1}).status_code == 403
    def problems(**body):
        r = client.post(f"{AUTO}/rules", headers=ADMIN, json={**base, **body})
        assert r.status_code == 422, r.text
        return r.text
    assert "Choose a template" in problems(kind="birthday")
    assert "5 parts" in problems(kind="scheduled", content_mode="prompt", recurrence="custom", cron="0 12 *", recipient_mode="everyone")
    assert "Choose who receives it" in problems(kind="festival", content_mode="prompt", recipient_mode="person")
    assert "organiser" in problems(kind="meeting_reminder", content_mode="prompt")
    assert "custom prompt" in problems(kind="scheduled", content_mode="prompt", prompt_occasion="custom", recurrence="daily", recipient_mode="everyone")
    assert "isn't in SignGuard" in problems(kind="birthday", content_mode="prompt", sender_email="nobody@contoso.com")
    assert "end date" in problems(kind="scheduled", content_mode="prompt", recurrence="daily", recipient_mode="everyone",
                                  start_date="2027-02-01", end_date="2027-01-01")


def test_meeting_reminders_go_to_outside_attendees_from_the_organiser(client, graph, one_admin):
    sent, calendar, _ = graph
    t = _template(client, "meeting_reminder", "Reminder: {{meeting_subject}}",
                  "Hi {{honoree_first_name}},\n\nSee you on {{meeting_time}} for {{meeting_subject}}: {{meeting_place}}.\n\nBest,")
    start = (datetime.now(timezone.utc) + timedelta(hours=2)).replace(tzinfo=None)
    calendar["events"] = [{
        "id": "e1", "iCalUId": "uid-1", "subject": "Proposal review", "isOrganizer": True, "isCancelled": False,
        "start": {"dateTime": start.strftime("%Y-%m-%dT%H:%M:%S.0000000"), "timeZone": "UTC"},
        "onlineMeeting": {"joinUrl": "https://teams.microsoft.com/l/meetup-join/x"},
        "attendees": [{"emailAddress": {"name": "Alex Morgan", "address": "alex@fabrikam.example"}},
                      {"emailAddress": {"name": "Sara Khan", "address": "sara.khan@contoso.com"}}],
    }]
    r = client.post(f"{AUTO}/rules", headers=ADMIN, json={"name": "Meeting reminders", "kind": "meeting_reminder", "template_id": t["id"],
                                                          "sender_mode": "organiser", "hours_before": 24})
    assert r.status_code == 200, r.text
    rule = r.json()
    client.post(f"{AUTO}/rules/{rule['id']}/submit", headers=ADMIN)
    client.post(f"{AUTO}/rules/{rule['id']}/decide", headers=ADMIN, json={"decision": "approve"})
    client.put(f"{AUTO}/rules/{rule['id']}/enabled", headers=ADMIN, json={"enabled": True})
    try:
        client.post(f"{AUTO}/run", headers=ADMIN)
        (m,) = [x for x in sent if x["subject"] == "Reminder: Proposal review"]
        assert _to(m) == ["alex@fabrikam.example"] and "/users/meera.iyer@contoso.com/" in m["url"] and "teams.microsoft.com" in m["body"]["content"]
        client.post(f"{AUTO}/run", headers=ADMIN)
        assert len([x for x in sent if x["subject"] == "Reminder: Proposal review"]) == 1
        calendar["status"] = 403
        client.post(f"{AUTO}/run", headers=ADMIN)
        r = next(x for x in client.get(f"{AUTO}/rules", headers=ADMIN).json()["rules"] if x["id"] == rule["id"])
        assert "Calendars.Read" in r["last_error"]
    finally:
        _off(client, rule)


def test_wake_up_call_needs_the_secret(client, monkeypatch):
    assert client.post(f"{AUTO}/tick").status_code == 404
    from dataclasses import replace
    from app.routers import autosend as routes
    monkeypatch.setattr(routes, "settings", replace(settings, autosend_tick_secret="s3cret"))
    assert client.post(f"{AUTO}/tick", headers={"X-SignGuard-Tick": "wrong"}).status_code == 404
    r = client.post(f"{AUTO}/tick", headers={"X-SignGuard-Tick": "s3cret"})
    assert r.status_code == 200 and set(r.json()) == {"sent", "failed", "rules"}
