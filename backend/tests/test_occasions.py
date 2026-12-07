"""Occasion messages: managers, library and approval, wording, compose, the add-in, dates, calendar, scheduling."""
from datetime import date, timedelta

import pytest

from conftest import ADMIN, ARJUN, DAVID, LENA, PRIYA, SARA, as_user

KIRAN = as_user("kiran.patel@contoso.com")  # Marketing employee, made an occasion manager (HR) below
BASE = "/api/occasions"


@pytest.fixture()
def hr(client):
    """Kiran as an occasion manager for the test; the setting is put back afterwards."""
    before = client.get(f"{BASE}/settings", headers=ADMIN).json()["managers"]
    r = client.put(f"{BASE}/settings", headers=ADMIN, json={"managers": [*before, "Kiran.Patel@contoso.com"]})
    assert r.status_code == 200, r.text
    yield KIRAN
    client.put(f"{BASE}/settings", headers=ADMIN, json={"managers": before})


def _live_template(client, name="Short internal"):
    t = next(t for t in client.get("/api/templates", headers=ADMIN).json() if t["name"] == name)
    assert t["live_version"], f"{name} should be live in the sample data"
    return t


def _template(client, who, **fields):
    body = {"name": "Birthday test", "occasion": "birthday", "tone": "warm",
            "subject": "Happy birthday, {{honoree_first_name}}!",
            "message": "Hi {{honoree_first_name}},\n\nHappy birthday from {{company}}.\n\nWarm wishes,", **fields}
    r = client.post(f"{BASE}/templates", headers=who, json=body)
    assert r.status_code == 200, r.text
    return r.json()


def _approve(client, t, author):
    r = client.post(f"{BASE}/templates/{t['id']}/submit", headers=author)
    assert r.status_code == 200, r.text
    r = client.post(f"{BASE}/templates/{t['id']}/decide", headers=ADMIN, json={"decision": "approve"})
    assert r.status_code == 200, r.text
    return r.json()


def _drop(client, t):
    client.delete(f"{BASE}/templates/{t['id']}", headers=ADMIN)


def test_only_admins_choose_managers_and_only_managers_manage(client, hr):
    assert client.put(f"{BASE}/settings", headers=KIRAN, json={"managers": []}).status_code == 403
    r = client.put(f"{BASE}/settings", headers=ADMIN, json={"managers": ["nobody@contoso.com"]})
    assert r.status_code == 422
    assert client.get(f"{BASE}/catalogue", headers=KIRAN).json()["can_manage"] is True
    assert client.get(f"{BASE}/catalogue", headers=SARA).json()["can_manage"] is False
    assert client.post(f"{BASE}/templates", headers=SARA, json={"name": "x", "occasion": "birthday"}).status_code == 403
    for path in ("/dates", "/calendar", "/days", "/schedules"):
        assert client.get(BASE + path, headers=SARA).status_code == 403, path
        assert client.get(BASE + path, headers=KIRAN).status_code == 200, path


def test_template_is_tidied_and_validated(client, hr):
    r = client.post(f"{BASE}/templates", headers=KIRAN, json={
        "name": "Messy", "occasion": "birthday", "subject": "HAPPY BIRTHDAY {{name}}!!!",
        "message": "<b>Hi</b>  {{honoree_first_name}} ,\n\n\n\nGreat!!"})
    t = r.json()
    try:
        assert t["subject"] == "Happy birthday!" and t["message"] == "Hi {{honoree_first_name}},\n\nGreat!"
        assert "Removed unknown placeholders: name" in t["fixes"]
    finally:
        _drop(client, t)
    bad = {"name": "x", "occasion": "birthday"}
    assert client.post(f"{BASE}/templates", headers=KIRAN, json={**bad, "occasion": "party"}).status_code == 422
    assert client.post(f"{BASE}/templates", headers=KIRAN, json={**bad, "cta_url": "javascript:alert(1)"}).status_code == 422
    assert client.post(f"{BASE}/templates", headers=KIRAN, json={**bad, "image_url": "http://x.com/a.png"}).status_code == 422


def test_approval_workflow_and_who_sees_what(client, hr):
    t = _template(client, KIRAN, departments="Finance")
    try:
        # Drafts are invisible to employees and can't be used.
        assert all(x["id"] != t["id"] for x in client.get(f"{BASE}/templates", headers=PRIYA).json())
        assert client.post(f"{BASE}/used", headers=PRIYA, json={"template_id": t["id"]}).status_code == 404
        # Submit checks: a button needs text and link.
        upd = {k: t[k] for k in ("name", "occasion", "tone", "language", "subject", "message", "departments", "people")}
        client.put(f"{BASE}/templates/{t['id']}", headers=KIRAN, json={**upd, "cta_text": "See photos"})
        r = client.post(f"{BASE}/templates/{t['id']}/submit", headers=KIRAN)
        assert r.status_code == 422 and "button" in str(r.json())
        client.put(f"{BASE}/templates/{t['id']}", headers=KIRAN, json=upd)
        assert client.post(f"{BASE}/templates/{t['id']}/submit", headers=KIRAN).json()["status"] == "pending"
        assert client.put(f"{BASE}/templates/{t['id']}", headers=KIRAN, json=upd).status_code == 409
        # Only admins decide; a rejection needs a reason.
        assert client.post(f"{BASE}/templates/{t['id']}/decide", headers=KIRAN, json={"decision": "approve"}).status_code == 403
        assert client.post(f"{BASE}/templates/{t['id']}/decide", headers=ADMIN, json={"decision": "reject"}).status_code == 422
        assert client.post(f"{BASE}/templates/{t['id']}/decide", headers=ADMIN, json={"decision": "approve"}).json()["status"] == "approved"
        # Shared with Finance only.
        assert any(x["id"] == t["id"] for x in client.get(f"{BASE}/templates", headers=PRIYA).json())
        assert all(x["id"] != t["id"] for x in client.get(f"{BASE}/templates", headers=SARA).json())
        # Changing an approved template makes it a draft again.
        assert client.put(f"{BASE}/templates/{t['id']}", headers=KIRAN, json=upd).json()["status"] == "draft"
        assert all(x["id"] != t["id"] for x in client.get(f"{BASE}/templates", headers=PRIYA).json())
    finally:
        _drop(client, t)


def test_admin_cannot_approve_own_template_in_two_admin_mode(client):
    assert client.get("/api/settings/approval", headers=ADMIN).json()["mode"] == "two_admins"
    t = _template(client, ADMIN, name="Admin's own")
    try:
        client.post(f"{BASE}/templates/{t['id']}/submit", headers=ADMIN)
        r = client.post(f"{BASE}/templates/{t['id']}/decide", headers=ADMIN, json={"decision": "approve"})
        assert r.status_code == 403
    finally:
        _drop(client, t)


def test_duplicate_makes_a_draft(client, hr):
    t = _approve(client, _template(client, KIRAN), KIRAN)
    try:
        d = client.post(f"{BASE}/templates/{t['id']}/duplicate", headers=KIRAN).json()
        assert d["status"] == "draft" and d["name"] == "Birthday test (copy)" and d["message"] == t["message"]
        _drop(client, d)
    finally:
        _drop(client, t)


def test_generate_wording_without_ai_key(client):
    r = client.post(f"{BASE}/generate", headers=SARA, json={"occasion": "work_anniversary", "tone": "formal"}).json()
    assert r["engine"] == "built-in" and len(r["variants"]) == 3
    assert r["variants"][0]["message"].startswith("Dear {{honoree_first_name}},")
    assert "{{years}}" in r["variants"][0]["subject"]
    hindi = client.post(f"{BASE}/generate", headers=SARA, json={"occasion": "birthday", "language": "Hindi"}).json()
    assert "Hindi needs the AI service" in hindi["notice"]


def test_compose_fills_in_and_puts_message_above_signature(client, hr):
    sig = _live_template(client)
    t = _approve(client, _template(client, KIRAN, signature_template_id=sig["id"], image_url="https://cdn.contoso.com/cake.png",
                                   image_alt="Birthday cake", cta_text="Team photos", cta_url="https://intranet.contoso.com/photos"), KIRAN)
    try:
        david = next(p for p in client.get(f"{BASE}/people?q=david", headers=PRIYA).json())
        out = client.post(f"{BASE}/compose", headers=PRIYA, json={
            "template_id": t["id"], "honoree_id": david["id"], "recipients": ["david.chen@contoso.com"]}).json()
        assert out["subject"] == "Happy birthday, David!"
        assert out["message"].startswith("Hi David,") and "Contoso" in out["message"]
        assert out["signature_template"] == "Short internal"
        html = out["html"]
        assert html.index("<!--sg:occasion-->") < html.index("Priya Sharma")  # message first, signature below
        assert 'alt="Birthday cake"' in html and 'href="https://intranet.contoso.com/photos"' in html
        # The person's own edits are tidied and escaped, never treated as HTML.
        out = client.post(f"{BASE}/compose", headers=PRIYA, json={
            "template_id": t["id"], "honoree_name": "<b>Ana</b>", "message": "Hi {{honoree_first_name}}!!!"}).json()
        assert "<b>" not in out["message_html"] and "Hi &lt;b&gt;Ana&lt;/b&gt;!" in out["message_html"]
        # Shared with everyone (no departments or people): Sara can use it too.
        assert client.post(f"{BASE}/compose", headers=SARA, json={"template_id": t["id"]}).json()["usable"] is True
    finally:
        _drop(client, t)


def test_addin_uses_occasion_signature_only_when_allowed(client, hr):
    sig = _live_template(client)
    body = {"recipients": ["buyer@fabrikam.com"], "message_type": "new"}
    usual = client.post("/api/addin/signature", headers=PRIYA, json=body).json()
    assert usual["template_name"] != "Short internal"  # external email normally gets the full signature
    t = _template(client, KIRAN, signature_template_id=sig["id"], departments="Finance")
    try:
        # Not approved yet: ignored.
        r = client.post("/api/addin/signature", headers=PRIYA, json={**body, "occasion": t["id"]}).json()
        assert r["template_name"] == usual["template_name"]
        _approve(client, t, KIRAN)
        r = client.post("/api/addin/signature", headers=PRIYA, json={**body, "occasion": t["id"]}).json()
        assert r["template_name"] == "Short internal" and "occasion signature" in r["reason"]
        assert r["verification_code"]  # external email still gets its code
        assert r["lock"]["text"]  # and the signature is still locked at Send
        # Sara (Sales) isn't in the template's audience: her usual signature.
        sara = client.post("/api/addin/signature", headers=SARA, json={**body, "occasion": t["id"]}).json()
        assert "occasion signature" not in sara["reason"]
    finally:
        _drop(client, t)


def test_dates_hr_and_self_service_with_privacy(client, hr):
    priya = next(p for p in client.get(f"{BASE}/dates", headers=KIRAN).json() if p["email"] == "priya.sharma@contoso.com")
    try:
        assert client.put(f"{BASE}/dates/{priya['id']}", headers=KIRAN, json={"birthday": "13-40"}).status_code == 422
        r = client.put(f"{BASE}/dates/{priya['id']}", headers=KIRAN, json={"birthday": "02-29", "joined_on": "2020-01-15"})
        assert r.status_code == 200 and r.json()["birthday"] == "02-29"
        # The wedding anniversary is the person's own, and HR sees it only when shared.
        client.put(f"{BASE}/me/dates", headers=PRIYA, json={"wedding_anniversary": "11-30", "wedding_shared": False})
        row = next(p for p in client.get(f"{BASE}/dates", headers=KIRAN).json() if p["email"] == "priya.sharma@contoso.com")
        assert row["wedding_anniversary"] == ""
        client.put(f"{BASE}/me/dates", headers=PRIYA, json={"wedding_anniversary": "11-30", "wedding_shared": True})
        row = next(p for p in client.get(f"{BASE}/dates", headers=KIRAN).json() if p["email"] == "priya.sharma@contoso.com")
        assert row["wedding_anniversary"] == "11-30"
        # The audit log records which fields changed, never the dates.
        events = client.get("/api/audit?action=occasion.dates_changed", headers=ADMIN).json()
        assert events and "02-29" not in str(events[0])
    finally:
        client.put(f"{BASE}/dates/{priya['id']}", headers=KIRAN, json={"birthday": "", "joined_on": None})
        client.put(f"{BASE}/me/dates", headers=PRIYA, json={})


def test_csv_import(client, hr):
    csv = ("email,birthday,joined_on\n"
           "david.chen@contoso.com,1990-07-04,2019-03-01\n"
           "nobody@contoso.com,07-04,\n"
           "sara.khan@contoso.com,31/12/1988,bad-date\n")
    r = client.post(f"{BASE}/dates/import", headers=KIRAN, json={"csv": csv}).json()
    try:
        assert r["updated"] == 1 and len(r["errors"]) == 2
        david = next(p for p in client.get(f"{BASE}/dates", headers=KIRAN).json() if p["email"] == "david.chen@contoso.com")
        assert david["birthday"] == "07-04" and david["joined_on"] == "2019-03-01"  # birth year not kept
    finally:
        did = next(p["id"] for p in client.get(f"{BASE}/dates", headers=KIRAN).json() if p["email"] == "david.chen@contoso.com")
        client.put(f"{BASE}/dates/{did}", headers=KIRAN, json={"birthday": "", "joined_on": None})


def test_calendar_respects_opt_out_and_sharing(client, hr):
    soon = date.today() + timedelta(days=3)
    md = f"{soon:%m-%d}"
    people = {p["email"]: p["id"] for p in client.get(f"{BASE}/dates", headers=KIRAN).json()}
    client.put(f"{BASE}/dates/{people['david.chen@contoso.com']}", headers=KIRAN,
               json={"birthday": md, "joined_on": f"{soon.year - 4}-{soon:%m-%d}"})
    client.put(f"{BASE}/me/dates", headers=PRIYA, json={"wedding_anniversary": md, "wedding_shared": False})
    day = client.post(f"{BASE}/days", headers=KIRAN, json={"name": "Test festival", "day": str(soon), "occasion": "festival"}).json()
    try:
        items = client.get(f"{BASE}/calendar?days=7", headers=KIRAN).json()["items"]
        mine = [(i["occasion"], i["title"], i.get("years")) for i in items if i["date"] == str(soon)]
        assert ("birthday", "David Chen", None) in mine and ("work_anniversary", "David Chen", 4) in mine
        assert ("festival", "Test festival", None) in mine
        assert not any(o == "wedding_anniversary" for o, *_ in mine)  # not shared
        client.put(f"{BASE}/me/dates", headers=DAVID, json={"celebrate": False})
        items = client.get(f"{BASE}/calendar?days=7", headers=KIRAN).json()["items"]
        assert not any(i["title"] == "David Chen" for i in items)  # opted out
    finally:
        client.put(f"{BASE}/me/dates", headers=DAVID, json={"celebrate": True})
        client.put(f"{BASE}/me/dates", headers=PRIYA, json={})
        client.put(f"{BASE}/dates/{people['david.chen@contoso.com']}", headers=KIRAN, json={"birthday": "", "joined_on": None})
        client.delete(f"{BASE}/days/{day['id']}", headers=KIRAN)


def test_schedule_waits_in_senders_panel_and_never_sends(client, hr):
    t = _approve(client, _template(client, KIRAN, departments="Finance"), KIRAN)
    david = next(p for p in client.get(f"{BASE}/people?q=david", headers=PRIYA).json())
    today = str(date.today())
    try:
        r = client.post(f"{BASE}/schedules", headers=KIRAN, json={
            "template_id": t["id"], "sender_emails": ["priya.sharma@contoso.com", "sara.khan@contoso.com"],
            "day": today, "honoree_id": david["id"]})
        assert r.status_code == 422 and "isn't shared with Sara Khan" in str(r.json())
        assert client.post(f"{BASE}/schedules", headers=KIRAN, json={
            "template_id": t["id"], "sender_emails": ["priya.sharma@contoso.com"], "day": "2020-01-01"}).status_code == 422
        s = client.post(f"{BASE}/schedules", headers=KIRAN, json={
            "template_id": t["id"], "sender_emails": ["priya.sharma@contoso.com"], "day": today,
            "honoree_id": david["id"]}).json()[0]
        mine = client.get(f"{BASE}/mine", headers=PRIYA).json()
        assert [m["id"] for m in mine] == [s["id"]] and mine[0]["due"] and mine[0]["honoree_name"] == "David Chen"
        assert client.get(f"{BASE}/mine", headers=SARA).json() == []
        out = client.post(f"{BASE}/compose", headers=PRIYA, json={"schedule_id": s["id"]}).json()
        assert out["subject"] == "Happy birthday, David!"
        assert client.post(f"{BASE}/compose", headers=SARA, json={"schedule_id": s["id"]}).status_code == 404
        # Inserting it in Outlook marks it used; it's then gone from the panel.
        assert client.post(f"{BASE}/used", headers=PRIYA, json={"template_id": t["id"], "schedule_id": s["id"]}).json()["ok"]
        assert client.get(f"{BASE}/mine", headers=PRIYA).json() == []
        assert client.get(f"{BASE}/templates/{t['id']}", headers=KIRAN).json()["uses"] == 1
        assert client.delete(f"{BASE}/schedules/{s['id']}", headers=KIRAN).status_code == 409  # history is kept
    finally:
        pass  # the template keeps its history (a used schedule), as in real use


def test_auditor_and_dept_admin_are_not_managers_by_default(client):
    assert client.get(f"{BASE}/calendar", headers=LENA).status_code == 403
    assert client.get(f"{BASE}/calendar", headers=ARJUN).status_code == 403


def test_manager_tools_preview_signatures_and_images(client, hr):
    assert client.get(f"{BASE}/signatures", headers=SARA).status_code == 403
    sigs = client.get(f"{BASE}/signatures", headers=KIRAN).json()
    short = next(s for s in sigs if s["name"] == "Short internal")
    assert short["live"] is True
    body = {"template": {"name": "Unsaved", "occasion": "promotion", "subject": "Congratulations, {{honoree_first_name}}!",
                         "message": "Hi {{honoree_first_name}},\n\nWell done on becoming {{honoree_title}}.",
                         "signature_template_id": short["id"]},
            "honoree_name": "Ana Silva"}
    before = len(client.get(f"{BASE}/templates", headers=KIRAN).json())
    out = client.post(f"{BASE}/preview", headers=KIRAN, json=body).json()
    assert out["subject"] == "Congratulations, Ana!" and "Kiran Patel" in out["signature_html"]
    assert len(client.get(f"{BASE}/templates", headers=KIRAN).json()) == before  # nothing saved
    assert client.post(f"{BASE}/preview", headers=SARA, json=body).status_code == 403
    png = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
    assert client.post(f"{BASE}/images", headers=SARA, json={"filename": "a.png", "data_base64": png}).status_code == 403
    img = client.post(f"{BASE}/images", headers=KIRAN, json={"filename": "a.png", "data_base64": png}).json()
    assert "/img/" in img["url"]
    t = _template(client, KIRAN, name="With image", image_url=img["url"], image_alt="A dot")  # SignGuard's own image is accepted
    _drop(client, t)


def test_starter_library_adds_one_draft_per_occasion_once(client, hr):
    """The starter library: 12 drafts (one per occasion) with wording, 3 variations, a SignGuard banner;
    only managers may add it; running it again adds nothing; drafts aren't shared until approved."""
    import io
    from PIL import Image
    assert client.post(f"{BASE}/templates/starters", headers=SARA).status_code == 403
    r = client.post(f"{BASE}/templates/starters", headers=hr)
    assert r.status_code == 200, r.text
    added = r.json()["added"]
    try:
        cat = client.get(f"{BASE}/catalogue", headers=hr).json()
        # One per occasion that has a greeting banner; business purposes and custom prompts have no starter.
        occasions = [t["occasion"] for t in added]
        assert len(added) == 12 and len(set(occasions)) == 12 and set(occasions) <= set(cat["occasions"])
        assert not set(occasions) & {"meeting_follow_up", "business_introduction", "marketing", "professional", "custom"}
        for t in added:
            assert t["status"] == "draft" and t["subject"] and t["message"]
            assert t["occasion"] == "announcement" or "{{honoree_first_name}}" in t["message"] + t["subject"]
            assert len(t["variants"]) == 2 and "/greetings/" in t["image_url"] and t["image_alt"]
        again = client.post(f"{BASE}/templates/starters", headers=hr).json()
        assert again["added"] == [] and again["skipped"] == 12
        # Not shared with employees until approved.
        assert not [x for x in client.get(f"{BASE}/templates", headers=SARA).json() if x["id"] in {t["id"] for t in added}]
        # The banners are real PNGs at 2x, and unknown occasions or colours are refused.
        b = client.get("/" + added[0]["image_url"].split("/", 3)[3])
        assert b.status_code == 200 and Image.open(io.BytesIO(b.content)).size == (1200, 300)
        assert client.get("/greetings/birthday/zzzzzz.png").status_code == 404
        assert client.get("/greetings/party/1d72d2.png").status_code == 404
    finally:
        for t in added:
            client.delete(f"{BASE}/templates/{t['id']}", headers=hr)
