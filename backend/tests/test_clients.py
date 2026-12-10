"""Signature profiles and client-specific signatures: clients, assignments, approval, the leak rule, dates,
plain-text signatures, the Outlook list and defaults."""
from datetime import date, timedelta

import pytest

from app import designer
from conftest import ADMIN, ARJUN, LENA, PRIYA, SARA

BRAND = {"primary_color": "#3558d3"}


def _make_live(client, name, starter, kind):
    """Create a signature from a starter, submit it and approve it (one-admin mode, put back afterwards)."""
    d = designer.normalize(designer.starter(starter, BRAND))
    r = client.post("/api/templates", headers=ADMIN, json={"name": name, "html": designer.compile_design(d), "design": d, "kind": kind})
    assert r.status_code == 200, r.text
    t = r.json()
    before = client.get("/api/settings/approval", headers=ADMIN).json()["mode"]
    client.put("/api/settings/approval", headers=ADMIN, json={"mode": "one_admin"})
    try:
        r = client.post(f"/api/templates/{t['id']}/submit", headers=ADMIN)
        assert r.status_code == 200, r.text
        r = client.post(f"/api/templates/{t['id']}/decide", headers=ADMIN, json={"decision": "approve"})
        assert r.status_code == 200, r.text
    finally:
        client.put("/api/settings/approval", headers=ADMIN, json={"mode": before})
    return r.json()


@pytest.fixture(scope="module")
def setup(client):
    acme = client.post("/api/clients", headers=ADMIN, json={
        "name": "Acme Corp", "domains": "@Acme.com, acme.co.uk", "logo_url": "https://cdn.acme.com/logo.png",
        "color": "#d9480f", "website": "https://www.acme.com"}).json()
    globex = client.post("/api/clients", headers=ADMIN, json={
        "name": "Globex", "domains": "globex.com", "logo_url": "https://cdn.globex.com/logo.png"}).json()
    sig = _make_live(client, "Client signature (test)", "profile-client", "client")
    people = {p["email"]: p["id"] for p in client.get("/api/employees", headers=ADMIN).json()}
    return {"acme": acme, "globex": globex, "sig": sig, "people": people}


def _sig(client, who, recipients, **extra):
    r = client.post("/api/addin/signature", headers=who, json={"recipients": recipients, **extra})
    assert r.status_code == 200, r.text
    return r.json()


def _request(client, setup, who=ARJUN, **fields):
    body = {"employee_id": setup["people"]["priya.sharma@contoso.com"], "client_id": setup["acme"]["id"],
            "template_id": setup["sig"]["id"], "project": "Data Platform", "designation": "AI Data Engineer",
            "starts_on": str(date.today()), **fields}
    return client.post("/api/client-assignments", headers=who, json=body)


def test_clients_are_admin_only_and_cleaned(client, setup):
    assert setup["acme"]["domains"] == ["acme.com", "acme.co.uk"]
    assert client.post("/api/clients", headers=ARJUN, json={"name": "X", "domains": "x.com"}).status_code == 403
    assert client.get("/api/clients", headers=PRIYA).status_code == 403
    assert client.post("/api/clients", headers=ADMIN, json={"name": "acme corp", "domains": "a.com"}).status_code == 409
    assert client.post("/api/clients", headers=ADMIN, json={"name": "Y", "domains": "nonsense"}).status_code == 422
    assert client.post("/api/clients", headers=ADMIN, json={"name": "Z", "domains": "z.com", "logo_url": "http://evil.com/x.png"}).status_code == 422


def test_rules_never_hand_out_client_signatures(client, setup):
    r = client.post("/api/policies", headers=ADMIN, json={"name": "Bad", "template_id": setup["sig"]["id"], "recipient_type": "any"})
    assert r.status_code == 422 and "client assignment" in r.text
    r = client.post("/api/policies/assign", headers=ADMIN, json={"template_id": setup["sig"]["id"], "emails": ["sara.khan@contoso.com"], "recipient_type": "external"})
    assert r.status_code == 422


def test_assignment_flow_leak_rule_and_profile_unchanged(client, setup):
    usual = _sig(client, PRIYA, ["buyer@acme.com"])
    assert usual["kind"] != "client"
    # Department admins request only for their own department; employees can't request.
    assert _request(client, setup, who=PRIYA).status_code == 403
    sara = _request(client, setup, employee_id=setup["people"]["sara.khan@contoso.com"])
    assert sara.status_code == 403
    a = _request(client, setup).json()
    assert a["status"] == "pending"
    # Waiting for approval: not used.
    assert _sig(client, PRIYA, ["buyer@acme.com"])["kind"] != "client"
    assert client.post(f"/api/client-assignments/{a['id']}/decide", headers=ARJUN, json={"decision": "approve"}).status_code == 403
    assert client.post(f"/api/client-assignments/{a['id']}/decide", headers=ADMIN, json={"decision": "reject"}).status_code == 422
    a = client.post(f"/api/client-assignments/{a['id']}/decide", headers=ADMIN, json={"decision": "approve"}).json()
    assert a["status"] == "approved" and a["state"] == "active"
    try:
        # To the client: the client signature, with the client designation and logo, and the real employer named.
        s = _sig(client, PRIYA, ["buyer@acme.com"])
        assert s["kind"] == "client" and s["client"] == "Acme Corp" and "client signature for Acme Corp" in s["reason"]
        assert "AI Data Engineer" in s["html"] and "https://cdn.acme.com/logo.png" in s["html"] and "On assignment from" in s["html"]
        assert s["verification_code"]  # outside email: still gets its code
        # Subdomains and colleagues on the email are fine.
        assert _sig(client, PRIYA, ["a@eu.acme.com", "david.chen@contoso.com"])["kind"] == "client"
        # Anyone else outside on the email: never the client signature (no leak to Globex or anyone).
        mixed = _sig(client, PRIYA, ["buyer@acme.com", "boss@globex.com"])
        assert mixed["kind"] != "client" and "AI Data Engineer" not in mixed["html"]
        assert _sig(client, PRIYA, ["boss@globex.com"])["kind"] != "client"
        # Picked explicitly for the wrong recipients: refused with the reason.
        picked = _sig(client, PRIYA, ["boss@globex.com"], choice=setup["sig"]["id"])
        assert picked["kind"] != "client" and any("only for email to Acme Corp" in w for w in picked["warnings"])
        # Colleagues only: not the client signature.
        assert _sig(client, PRIYA, ["david.chen@contoso.com"])["kind"] != "client"
        # Someone without an assignment can't use it, even by picking it.
        sneaky = _sig(client, SARA, ["buyer@acme.com"], choice=setup["sig"]["id"])
        assert sneaky["kind"] != "client"
        # The employee record is unchanged.
        me = client.get("/api/me", headers=PRIYA).json()
        assert me["job_title"] != "AI Data Engineer"
        # The Outlook list shows it, and whether it fits this email.
        listed = client.post("/api/addin/signatures", headers=PRIYA, json={"recipients": ["boss@globex.com"]}).json()["signatures"]
        entry = next(x for x in listed if x["id"] == setup["sig"]["id"])
        assert entry["kind"] == "client" and entry["fits_this_email"] is False and "Acme Corp" in entry["why_not"]
        assert "AI Data Engineer" in entry["html"]  # drawn as for an email to the client
        # A default can be the client signature for its owner only.
        assert client.put("/api/addin/default", headers=PRIYA, json={"recipient_type": "external", "template_id": setup["sig"]["id"]}).status_code == 200
        assert client.put("/api/addin/default", headers=SARA, json={"recipient_type": "external", "template_id": setup["sig"]["id"]}).status_code == 422
        client.put("/api/addin/default", headers=PRIYA, json={"recipient_type": "external", "template_id": None})
        # Their own list.
        mine = client.get("/api/me/client-assignments", headers=PRIYA).json()
        assert [m["id"] for m in mine] == [a["id"]]
        assert client.get("/api/me/client-assignments", headers=SARA).json() == []
    finally:
        client.post(f"/api/client-assignments/{a['id']}/revoke", headers=ADMIN)
    # Revoked: stops at once.
    assert _sig(client, PRIYA, ["buyer@acme.com"])["kind"] != "client"
    events = [e["action"] for e in client.get("/api/audit?action=client_assignment", headers=ADMIN).json()]
    assert {"client_assignment.requested", "client_assignment.approved", "client_assignment.revoked"} <= set(events)


def test_dates_and_changes_need_approval_again(client, setup):
    old = _request(client, setup, starts_on="2020-01-01", ends_on="2020-12-31").json()
    later = _request(client, setup, starts_on=str(date.today() + timedelta(days=10))).json()
    for x in (old, later):
        client.post(f"/api/client-assignments/{x['id']}/decide", headers=ADMIN, json={"decision": "approve"})
    try:
        states = {x["id"]: x["state"] for x in client.get("/api/client-assignments", headers=ADMIN).json()}
        assert states[old["id"]] == "ended" and states[later["id"]] == "scheduled"
        assert _sig(client, PRIYA, ["buyer@acme.com"])["kind"] != "client"  # neither is current
        assert _request(client, setup, starts_on="2026-05-01", ends_on="2026-04-01").status_code == 422
        # Changing an approved assignment sends it back for approval.
        changed = client.put(f"/api/client-assignments/{later['id']}", headers=ARJUN, json={
            "employee_id": later["employee_id"], "client_id": later["client_id"], "template_id": later["template_id"],
            "designation": "Lead AI Data Engineer", "starts_on": str(date.today())}).json()
        assert changed["status"] == "pending"
        assert _sig(client, PRIYA, ["buyer@acme.com"])["kind"] != "client"
        dup = client.post(f"/api/client-assignments/{later['id']}/duplicate", headers=ARJUN).json()
        assert dup["status"] == "pending" and dup["designation"] == "Lead AI Data Engineer"
        client.post(f"/api/client-assignments/{dup['id']}/revoke", headers=ADMIN)
    finally:
        for x in (old, later):
            client.post(f"/api/client-assignments/{x['id']}/revoke", headers=ADMIN)


def test_preview_before_approval(client, setup):
    body = {"employee_id": setup["people"]["priya.sharma@contoso.com"], "client_id": setup["acme"]["id"],
            "template_id": setup["sig"]["id"], "designation": "AI Data Engineer", "project": "Data Platform"}
    r = client.post("/api/client-assignments/preview", headers=ADMIN, json=body).json()
    assert r["shown_title"] == "AI Data Engineer" and r["employee_title"] != "AI Data Engineer"
    assert "Acme Corp" in r["html"] and "Data Platform" in r["html"]
    assert client.post("/api/client-assignments/preview", headers=PRIYA, json=body).status_code == 403
    assert client.get("/api/client-assignments", headers=LENA).status_code == 200  # auditors can read


def test_profile_rules_on_submit(client):
    # A design with a logo and icons can't be submitted as plain text or basic.
    d = designer.normalize(designer.starter("profile-full", BRAND))
    for kind, word in (("plain", "plain-text"), ("basic", "social media")):
        t = client.post("/api/templates", headers=ADMIN, json={"name": f"Wrong {kind}", "html": designer.compile_design(d), "design": d, "kind": kind}).json()
        r = client.post(f"/api/templates/{t['id']}/submit", headers=ADMIN)
        assert r.status_code == 422 and word in r.text, r.text
    # Client details only in client signatures.
    c = designer.normalize(designer.starter("profile-client", BRAND))
    t = client.post("/api/templates", headers=ADMIN, json={"name": "Client as full", "html": designer.compile_design(c), "design": c, "kind": "full"}).json()
    r = client.post(f"/api/templates/{t['id']}/submit", headers=ADMIN)
    assert r.status_code == 422 and "client-specific" in r.text
    assert client.get("/api/templates", headers=ADMIN).json()[0]["kind"] in ("plain", "basic", "full", "client")


def test_plain_text_signature_is_text_and_not_locked(client):
    plain = _make_live(client, "Plain text (test)", "profile-plain", "plain")
    assert plain["kind"] == "plain" and "<img" not in plain["live_html"]
    r = client.post("/api/policies/assign", headers=ADMIN, json={"template_id": plain["id"], "emails": ["sara.khan@contoso.com"], "recipient_type": "external"})
    assert r.status_code == 200, r.text
    try:
        s = _sig(client, SARA, ["x@fabrikam.com"])
        assert s["kind"] == "plain" and "<img" not in s["html"] and s["lock"] == {}  # stays editable text
        assert "Sara Khan" in s["html"]
    finally:
        client.post("/api/policies/assign", headers=ADMIN, json={"template_id": None, "emails": ["sara.khan@contoso.com"], "recipient_type": "external"})


def test_profile_starters_are_in_the_gallery(client):
    items = {i["id"]: i for i in client.get("/api/designer/starters", headers=ADMIN).json()}
    assert {items[k]["kind"] for k in ("profile-plain", "profile-basic", "profile-full", "profile-client")} == {"plain", "basic", "full", "client"}
    assert items["exec-classic"]["kind"] == "full"


def test_profile_can_be_changed_but_not_into_trouble(client, setup):
    t = client.get("/api/templates", headers=ADMIN).json()
    used = {p["template_id"] for p in client.get("/api/policies", headers=ADMIN).json()}
    ruled = next(x for x in t if x["id"] in used)
    r = client.put(f"/api/templates/{ruled['id']}/profile", headers=ADMIN, json={"kind": "client"})
    assert r.status_code == 422 and "Rules use this signature" in r.text
    assert client.put(f"/api/templates/{ruled['id']}/profile", headers=PRIYA, json={"kind": "basic"}).status_code == 403
    r = client.put(f"/api/templates/{ruled['id']}/profile", headers=ADMIN, json={"kind": "basic"})
    assert r.status_code == 200 and r.json()["kind"] == "basic" and r.json()["kind_label"] == "Basic corporate"
    client.put(f"/api/templates/{ruled['id']}/profile", headers=ADMIN, json={"kind": ruled["kind"]})
    # The client signature has assignments, so it stays client-specific.
    _request(client, setup)
    r = client.put(f"/api/templates/{setup['sig']['id']}/profile", headers=ADMIN, json={"kind": "full"})
    assert r.status_code == 422 and "must stay client-specific" in r.text


def test_four_profile_signatures_are_ready_in_signatures(client):
    """Added once at startup as drafts (never approved or assigned), one per profile."""
    t = {x["name"]: x for x in client.get("/api/templates", headers=ADMIN).json()}
    for name, kind in (("Plain Text", "plain"), ("Basic Corporate", "basic"), ("Full Professional", "full"), ("Client-Specific", "client")):
        assert name in t, name
        assert t[name]["kind"] == kind and t[name]["latest"]["status"] == "draft" and t[name]["live_version"] is None
    assert "<img" not in t["Plain Text"]["latest"]["html"]
    from app.db import SessionLocal
    from app.seed import seed_profiles
    with SessionLocal() as db:
        assert seed_profiles(db) == []  # never twice


def test_public_signature_pictures_can_be_read_by_any_page(client):
    r = client.get("/icons/o/linkedin/colour/circle/eef4ff/40.png", headers={"Origin": "https://demo.example"})
    assert r.status_code == 200 and r.headers.get("access-control-allow-origin") == "*"
    api = client.get("/api/templates", headers={**ADMIN, "Origin": "https://evil.example"})
    assert api.headers.get("access-control-allow-origin") is None  # the API itself stays closed to other sites
