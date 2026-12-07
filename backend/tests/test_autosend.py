"""Automatic emails: rules approved once, then sent on their own; never twice; meeting reminders from calendars.
Microsoft (mail and calendars) is replaced by fakes: nothing leaves the test."""
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from app import mailer
from app.config import settings
from conftest import ADMIN, SARA

OCC = "/api/occasions"
AUTO = "/api/autosend"


@pytest.fixture()
def graph(monkeypatch):
    sent, calendar = [], {"status": 200, "events": []}
    monkeypatch.setattr(mailer, "status", lambda: {"configured": True, "missing": [], "permission": "Mail.Send", "help": ""})
    monkeypatch.setattr(mailer, "get_token", lambda: "fake-token")
    monkeypatch.setattr(mailer, "transport", lambda url, token, payload: (sent.append({"url": url, **payload["message"]}),
                                                                           httpx.Response(202))[1])

    def get(url, token):
        if "meera" not in url:
            return httpx.Response(200, json={"value": []})
        return httpx.Response(calendar["status"], json={"value": calendar["events"]})
    monkeypatch.setattr(mailer, "graph_get", get)
    return sent, calendar


@pytest.fixture()
def one_admin(client):
    client.put("/api/settings/approval", headers=ADMIN, json={"mode": "one_admin"})
    yield
    client.put("/api/settings/approval", headers=ADMIN, json={"mode": "two_admins"})


def _template(client, occasion, subject, message):
    t = client.post(f"{OCC}/templates", headers=ADMIN, json={"name": f"Auto {occasion}", "occasion": occasion, "subject": subject, "message": message}).json()
    client.post(f"{OCC}/templates/{t['id']}/submit", headers=ADMIN)
    r = client.post(f"{OCC}/templates/{t['id']}/decide", headers=ADMIN, json={"decision": "approve"})
    assert r.status_code == 200, r.text
    return t


def _approved_rule(client, **body):
    r = client.post(f"{AUTO}/rules", headers=ADMIN, json=body)
    assert r.status_code == 200, r.text
    rule = r.json()
    assert client.put(f"{AUTO}/rules/{rule['id']}/enabled", headers=ADMIN, json={"enabled": True}).status_code == 409  # not approved yet
    client.post(f"{AUTO}/rules/{rule['id']}/submit", headers=ADMIN)
    assert client.post(f"{AUTO}/rules/{rule['id']}/decide", headers=ADMIN, json={"decision": "approve"}).json()["status"] == "approved"
    return client.put(f"{AUTO}/rules/{rule['id']}/enabled", headers=ADMIN, json={"enabled": True}).json()


def test_birthday_emails_go_out_on_the_day_once(client, graph, one_admin):
    sent, _ = graph
    t = _template(client, "birthday", "Happy birthday, {{honoree_first_name}}!", "Hi {{honoree_first_name}},\n\nHappy birthday from {{company}}.\n\nWarm wishes,")
    priya = next(p for p in client.get(f"{OCC}/people?q=priya", headers=ADMIN).json())
    today = (datetime.now(timezone.utc) + timedelta(minutes=330)).strftime("%m-%d")
    client.put(f"{OCC}/dates/{priya['id']}", headers=ADMIN, json={"birthday": today})
    try:
        rule = _approved_rule(client, name="Birthdays", kind="birthday", template_id=t["id"], sender_email="Meera.Iyer@contoso.com",
                              send_time="00:00", utc_offset_minutes=330)
        assert any(u["email"] == priya["email"] for u in client.get(f"{AUTO}/rules/{rule['id']}/upcoming", headers=ADMIN).json())
        out = client.post(f"{AUTO}/run", headers=ADMIN).json()
        mine = [m for m in sent if m["toRecipients"] == [{"emailAddress": {"address": priya["email"]}}]]
        assert out["sent"] >= 1 and len(mine) == 1
        assert mine[0]["subject"] == "Happy birthday, Priya!" and "meera.iyer@contoso.com" in mine[0]["url"]
        assert "Hi Priya," in mine[0]["body"]["content"]
        # Never twice.
        client.post(f"{AUTO}/run", headers=ADMIN)
        assert len([m for m in sent if m["toRecipients"] == [{"emailAddress": {"address": priya["email"]}}]]) == 1
        listed = client.get(f"{AUTO}/rules", headers=ADMIN).json()["rules"]
        assert any(x["id"] == rule["id"] and x["recent"] and x["recent"][0]["status"] == "sent" for x in listed)
        # Changing an approved rule makes it a draft and switches it off.
        body = {k: rule[k] for k in ("name", "kind", "template_id", "sender_email", "send_time", "utc_offset_minutes", "hours_before", "external_only", "departments")}
        edited = client.put(f"{AUTO}/rules/{rule['id']}", headers=ADMIN, json={**body, "send_time": "08:00"}).json()
        assert edited["status"] == "draft" and edited["enabled"] is False
        # A rule that has sent emails is kept for the record.
        assert client.delete(f"{AUTO}/rules/{rule['id']}", headers=ADMIN).status_code == 409
    finally:
        client.put(f"{OCC}/dates/{priya['id']}", headers=ADMIN, json={"birthday": "", "joined_on": None})


def test_rules_are_checked_and_only_managers_write_them(client):
    t = client.get(f"{OCC}/templates", headers=ADMIN).json()
    assert client.post(f"{AUTO}/rules", headers=SARA, json={"name": "x", "kind": "birthday", "template_id": 1}).status_code == 403
    bad = client.post(f"{AUTO}/rules", headers=ADMIN, json={"name": "x", "kind": "birthday", "template_id": 999999, "sender_email": "nobody@contoso.com"})
    assert bad.status_code == 422 and "birthday template" in bad.text and "isn't in SignGuard" in bad.text
    assert client.post(f"{AUTO}/rules", headers=ADMIN, json={"name": "x", "kind": "birthday", "template_id": 1, "send_time": "25:00"}).status_code == 422
    assert isinstance(t, list)


def test_meeting_reminders_go_to_outside_attendees_from_the_organiser(client, graph, one_admin):
    sent, calendar = graph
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
    rule = _approved_rule(client, name="Meeting reminders", kind="meeting_reminder", template_id=t["id"], hours_before=24, external_only=True)
    client.post(f"{AUTO}/run", headers=ADMIN)
    (m,) = [x for x in sent if x["subject"] == "Reminder: Proposal review"]
    assert m["toRecipients"] == [{"emailAddress": {"address": "alex@fabrikam.example"}}]  # outside attendee only
    assert "/users/meera.iyer@contoso.com/" in m["url"] and "Hi Alex," in m["body"]["content"] and "teams.microsoft.com" in m["body"]["content"]
    client.post(f"{AUTO}/run", headers=ADMIN)
    assert len([x for x in sent if x["subject"] == "Reminder: Proposal review"]) == 1
    # No calendar permission: said plainly on the rule.
    calendar["status"] = 403
    client.post(f"{AUTO}/run", headers=ADMIN)
    r = next(x for x in client.get(f"{AUTO}/rules", headers=ADMIN).json()["rules"] if x["id"] == rule["id"])
    assert "Calendars.Read" in r["last_error"]
    client.put(f"{AUTO}/rules/{rule['id']}/enabled", headers=ADMIN, json={"enabled": False})


def test_wake_up_call_needs_the_secret(client, monkeypatch):
    assert client.post(f"{AUTO}/tick").status_code == 404
    from dataclasses import replace
    from app.routers import autosend as routes
    monkeypatch.setattr(routes, "settings", replace(settings, autosend_tick_secret="s3cret"))
    assert client.post(f"{AUTO}/tick", headers={"X-SignGuard-Tick": "wrong"}).status_code == 404
    r = client.post(f"{AUTO}/tick", headers={"X-SignGuard-Tick": "s3cret"})
    assert r.status_code == 200 and set(r.json()) == {"sent", "failed", "rules"}
