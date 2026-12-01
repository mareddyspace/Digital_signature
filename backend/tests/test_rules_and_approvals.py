"""Rule conditions (people, exceptions, recipient domains, schedule) and the approval setting."""
from datetime import datetime, timedelta, timezone

from conftest import ADMIN, ARJUN, SARA


def sig(client, who, recipients):
    return client.post("/api/policies/test", headers=ADMIN, json={"sender_email": who, "recipients": recipients}).json()


def _template_id(client, name):
    return next(t["id"] for t in client.get("/api/templates", headers=ADMIN).json() if t["name"] == name)


def _top_rule(client, **fields):
    body = {"name": fields.pop("name", "Test rule"), "priority": 1, "template_id": _template_id(client, "Short internal"),
            "recipient_type": "any", "message_type": "any", **fields}
    r = client.post("/api/policies", headers=ADMIN, json=body)
    assert r.status_code == 200, r.text
    return r.json()


def _drop(client, rule):
    assert client.delete(f"/api/policies/{rule['id']}", headers=ADMIN).status_code == 200


def test_rule_for_specific_people_and_exceptions(client):
    rule = _top_rule(client, people="Sara.Khan@contoso.com, sara.khan@contoso.com")
    try:
        assert rule["people"] == "sara.khan@contoso.com"  # cleaned and de-duplicated
        assert sig(client, "sara.khan@contoso.com", ["x@fabrikam.com"])["policy_name"] == "Test rule"
        assert sig(client, "david.chen@contoso.com", ["x@fabrikam.com"])["policy_name"] != "Test rule"
        upd = {**rule, "people": "", "exclude_people": "sara.khan@contoso.com"}
        client.put(f"/api/policies/{rule['id']}", headers=ADMIN, json=upd)
        assert sig(client, "sara.khan@contoso.com", ["x@fabrikam.com"])["policy_name"] != "Test rule"
        assert sig(client, "david.chen@contoso.com", ["x@fabrikam.com"])["policy_name"] == "Test rule"
    finally:
        _drop(client, rule)


def test_rule_for_recipient_domains_includes_subdomains(client):
    rule = _top_rule(client, recipient_domains="@Fabrikam.com")
    try:
        assert rule["recipient_domains"] == "fabrikam.com"
        assert sig(client, "sara.khan@contoso.com", ["a@fabrikam.com"])["policy_name"] == "Test rule"
        assert sig(client, "sara.khan@contoso.com", ["a@eu.fabrikam.com"])["policy_name"] == "Test rule"
        assert sig(client, "sara.khan@contoso.com", ["a@notfabrikam.com"])["policy_name"] != "Test rule"
    finally:
        _drop(client, rule)


def test_scheduled_rule_only_applies_inside_its_dates(client):
    now = datetime.now(timezone.utc)
    future = _top_rule(client, name="Future", starts_at=(now + timedelta(days=1)).isoformat())
    past = _top_rule(client, name="Past", ends_at=(now - timedelta(days=1)).isoformat())
    live = _top_rule(client, name="Now", starts_at=(now - timedelta(hours=1)).isoformat(), ends_at=(now + timedelta(hours=1)).isoformat())
    try:
        assert sig(client, "sara.khan@contoso.com", ["x@fabrikam.com"])["policy_name"] == "Now"
    finally:
        for r in (future, past, live):
            _drop(client, r)


def test_bad_rule_input_is_refused(client):
    tid = _template_id(client, "Short internal")
    base = {"name": "Bad", "template_id": tid}
    assert client.post("/api/policies", headers=ADMIN, json={**base, "people": "not-an-email"}).status_code == 422
    assert client.post("/api/policies", headers=ADMIN, json={**base, "recipient_domains": "nodot"}).status_code == 422
    assert client.post("/api/policies", headers=ADMIN, json={**base, "starts_at": "2026-12-02T00:00:00Z", "ends_at": "2026-12-01T00:00:00Z"}).status_code == 422


def _new_draft(client, who, name):
    t = client.post("/api/templates", headers=who, json={"name": name, "html": "<table><tr><td>{{name}}</td></tr></table>"}).json()
    assert client.post(f"/api/templates/{t['id']}/submit", headers=who).json()["latest"]["status"] == "pending"
    return t


def test_approval_setting(client):
    assert client.get("/api/settings/approval", headers=ADMIN).json()["mode"] == "two_admins"
    # Only admins change it.
    assert client.put("/api/settings/approval", headers=SARA, json={"mode": "off"}).status_code == 403
    assert client.put("/api/settings/approval", headers=ADMIN, json={"mode": "everyone"}).status_code == 422
    try:
        assert client.put("/api/settings/approval", headers=ADMIN, json={"mode": "one_admin"}).json()["mode"] == "one_admin"
        t = _new_draft(client, ADMIN, "Approval one-admin test")
        r = client.post(f"/api/templates/{t['id']}/decide", headers=ADMIN, json={"decision": "approve"})
        assert r.status_code == 200 and r.json()["live_version"] == 1

        client.put("/api/settings/approval", headers=ADMIN, json={"mode": "off"})
        t2 = client.post("/api/templates", headers=ARJUN, json={"name": "Approval off test", "html": "<table><tr><td>{{name}}</td></tr></table>"}).json()
        live = client.post(f"/api/templates/{t2['id']}/submit", headers=ARJUN).json()
        assert live["live_version"] == 1 and live["integrity"] is True  # still sealed
    finally:
        client.put("/api/settings/approval", headers=ADMIN, json={"mode": "two_admins"})
    t3 = _new_draft(client, ADMIN, "Approval two-admin test")
    assert client.post(f"/api/templates/{t3['id']}/decide", headers=ADMIN, json={"decision": "approve"}).status_code == 403
    events = client.get("/api/audit", headers=ADMIN, params={"action": "approval.mode_changed"}).json()
    text = str(events)
    assert "approval.mode_changed" in text


def test_approval_setting_reports_admin_count(client):
    # The UI warns when "two_admins" is a dead end (fewer than two active admins).
    admins = client.get("/api/settings/approval", headers=ADMIN).json()["admins"]
    assert isinstance(admins, int) and admins >= 1


def test_author_can_withdraw_a_pending_change(client):
    t = client.post("/api/templates", headers=ARJUN, json={"name": "Withdraw test", "html": "<table><tr><td>{{name}}</td></tr></table>"}).json()
    assert client.post(f"/api/templates/{t['id']}/withdraw", headers=ARJUN).status_code == 409  # still a draft
    client.post(f"/api/templates/{t['id']}/submit", headers=ARJUN)
    assert client.post(f"/api/templates/{t['id']}/withdraw", headers=SARA).status_code == 403  # employee
    back = client.post(f"/api/templates/{t['id']}/withdraw", headers=ARJUN).json()
    assert back["latest"]["status"] == "draft" and back["live_version"] is None
    assert client.post(f"/api/templates/{t['id']}/decide", headers=ADMIN, json={"decision": "approve"}).status_code == 409
    assert "template.withdrawn" in str(client.get("/api/audit", headers=ADMIN, params={"action": "template.withdrawn"}).json())


def test_rejection_reason_shows_in_version_history(client):
    t = client.post("/api/templates", headers=ARJUN, json={"name": "Reject reason test", "html": "<table><tr><td>{{name}}</td></tr></table>"}).json()
    client.post(f"/api/templates/{t['id']}/submit", headers=ARJUN)
    client.post(f"/api/templates/{t['id']}/decide", headers=ADMIN, json={"decision": "reject", "note": "Logo is missing"})
    v = client.get(f"/api/templates/{t['id']}/versions", headers=ARJUN).json()[0]
    assert v["status"] == "rejected" and v["note"] == "Logo is missing"


def test_assign_signature_to_people(client):
    full, short = _template_id(client, "Full external"), _template_id(client, "Finance external")
    # Employees and unknown people are refused.
    assert client.post("/api/policies/assign", headers=SARA, json={"emails": ["sara.khan@contoso.com"], "template_id": short}).status_code == 403
    assert client.post("/api/policies/assign", headers=ADMIN, json={"emails": ["nobody@contoso.com"], "template_id": short}).status_code == 422
    try:
        r = client.post("/api/policies/assign", headers=ADMIN, json={"emails": ["Sara.Khan@contoso.com"], "template_id": short, "recipient_type": "external"})
        assert r.status_code == 200, r.text
        rule = r.json()["rule"]
        assert rule["assignment"] and rule["people"] == "sara.khan@contoso.com" and r.json()["live"] is True
        top = min(p["priority"] for p in client.get("/api/policies", headers=ADMIN).json())
        assert rule["priority"] == top  # above the department rules
        assert sig(client, "sara.khan@contoso.com", ["x@fabrikam.com"])["policy_name"] == rule["name"]
        assert sig(client, "sara.khan@contoso.com", ["meera.iyer@contoso.com"])["policy_name"] != rule["name"]  # internal unaffected

        # A new assignment moves her: the old rule is left with nobody, so it is removed.
        r2 = client.post("/api/policies/assign", headers=ADMIN, json={"emails": ["sara.khan@contoso.com"], "template_id": full, "recipient_type": "external"}).json()
        assert r2["removed_from"] == [rule["name"]]
        names = [p["name"] for p in client.get("/api/policies", headers=ADMIN).json()]
        assert rule["name"] not in names and r2["rule"]["name"] in names
        assert sig(client, "sara.khan@contoso.com", ["x@fabrikam.com"])["template_name"] == "Full external"

        # Unassigning hands her back to the ordinary rules.
        r3 = client.post("/api/policies/assign", headers=ADMIN, json={"emails": ["sara.khan@contoso.com"], "template_id": None, "recipient_type": "external"}).json()
        assert r3["rule"] is None and r3["removed_from"] == [r2["rule"]["name"]]
        assert not any(p["assignment"] for p in client.get("/api/policies", headers=ADMIN).json())
        assert "policy.assigned" in str(client.get("/api/audit", headers=ADMIN, params={"action": "policy.assigned"}).json())
    finally:
        for p in client.get("/api/policies", headers=ADMIN).json():
            if p["assignment"]:
                _drop(client, p)
