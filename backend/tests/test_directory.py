"""Directory sync: match by Entra object ID, skip guests, hold back mass deactivation."""
import pytest

from app import directory
from app.db import SessionLocal
from app.models import Employee
from conftest import ADMIN, SARA, as_user


def person(oid, email, name="Test Person", **extra):
    return {"entra_object_id": oid, "email": email, "name": name, "department": "QA", **extra}


@pytest.fixture
def directory_of(monkeypatch, client):
    """Replaces the sample directory with the given people for one test, then restores it."""
    sample = directory.load_sample()

    def use(people):
        monkeypatch.setattr(directory, "load_sample", lambda: sample + people)

    yield use
    monkeypatch.setattr(directory, "load_sample", lambda: sample)
    with SessionLocal() as db:
        directory.sync(db, actor="test", force=True)


def emp(db, oid):
    return db.query(Employee).filter_by(entra_object_id=oid).one()


def test_changed_email_updates_the_same_person(directory_of):
    directory_of([person("oid-ren", "old.name@contoso.com")])
    with SessionLocal() as db:
        directory.sync(db, actor="test")
        first_id = emp(db, "oid-ren").id
    directory_of([person("oid-ren", "new.name@contoso.com", job_title="Lead")])
    with SessionLocal() as db:
        result = directory.sync(db, actor="test")
        e = emp(db, "oid-ren")
        assert result["renamed"] == 1 and result["created"] == 0
        assert (e.id, e.email, e.job_title, e.active) == (first_id, "new.name@contoso.com", "Lead", True)
        assert db.query(Employee).filter_by(email="old.name@contoso.com").count() == 0


def test_address_reused_by_a_new_directory_object_is_a_new_person(directory_of):
    directory_of([person("oid-a", "shared.addr@contoso.com", name="First")])
    with SessionLocal() as db:
        directory.sync(db, actor="test")
    directory_of([person("oid-b", "shared.addr@contoso.com", name="Second")])
    with SessionLocal() as db:
        directory.sync(db, actor="test")
        assert emp(db, "oid-b").email == "shared.addr@contoso.com" and emp(db, "oid-b").active
        assert not emp(db, "oid-a").active and emp(db, "oid-a").email != "shared.addr@contoso.com"


def test_guests_are_skipped():
    assert directory.is_guest({"userType": "Guest", "userPrincipalName": "x"})
    assert directory.is_guest({"userPrincipalName": "bob_fabrikam.com#EXT#@contoso.onmicrosoft.com"})
    assert not directory.is_guest({"userType": "Member", "userPrincipalName": "a@contoso.com"})


def test_empty_directory_deactivates_nobody_even_with_force(monkeypatch, client):
    monkeypatch.setattr(directory, "load_sample", lambda: [])
    with SessionLocal() as db:
        active = db.query(Employee).filter_by(active=True).count()
    for url in ("/api/directory/sync", "/api/directory/sync?force=true"):
        r = client.post(url, headers=ADMIN, json={})
        assert r.status_code == 502 and "no people" in r.json()["detail"]
    with SessionLocal() as db:
        assert db.query(Employee).filter_by(active=True).count() == active


def test_failed_directory_read_deactivates_nobody(monkeypatch, client):
    def broken():
        raise RuntimeError("Graph returned 503")

    monkeypatch.setattr(directory, "load_sample", broken)
    with SessionLocal() as db:
        active = db.query(Employee).filter_by(active=True).count()
        with pytest.raises(RuntimeError):
            directory.sync(db, actor="test", force=True)
    with SessionLocal() as db:
        assert db.query(Employee).filter_by(active=True).count() == active


def test_large_deactivation_is_held_back_until_confirmed(directory_of, monkeypatch):
    many = [person(f"oid-bulk-{i}", f"bulk{i}@contoso.com") for i in range(12)]
    directory_of(many)
    with SessionLocal() as db:
        directory.sync(db, actor="test")
    directory_of(many[:2])  # 10 of ~20 active people would go
    with SessionLocal() as db:
        with pytest.raises(directory.SyncHeldBack):
            directory.sync(db, actor="test")
        assert emp(db, "oid-bulk-5").active  # nothing changed
        assert directory.sync(db, actor="test", force=True)["deactivated"] == 10
        db.expire_all()
        assert not emp(db, "oid-bulk-5").active


def test_rename_onto_the_address_of_someone_who_left(directory_of):
    directory_of([person("oid-left", "taken@contoso.com"), person("oid-mover", "mover@contoso.com")])
    with SessionLocal() as db:
        directory.sync(db, actor="test")
    directory_of([person("oid-mover", "taken@contoso.com")])  # oid-left has gone
    with SessionLocal() as db:
        result = directory.sync(db, actor="test")
        assert result["renamed"] == 1 and result["deactivated"] == 1
        assert emp(db, "oid-mover").email == "taken@contoso.com"
        assert not emp(db, "oid-left").active


def test_admin_fills_in_missing_details_and_sync_keeps_them(client, directory_of):
    directory_of([person("oid-local-1", "gap.person@contoso.com", job_title="Analyst", phone="+91 80 1000 0001")])
    with SessionLocal() as db:
        directory.sync(db, actor="test", force=True)
        eid = emp(db, "oid-local-1").id

    # Only admins edit, and a field the directory fills can't be overridden.
    assert client.put(f"/api/employees/{eid}/details", headers=SARA, json={"mobile": "+91 98000 00001"}).status_code == 403
    assert client.put(f"/api/employees/{eid}/details", headers=ADMIN, json={"phone": "+91 1"}).status_code == 409

    r = client.put(f"/api/employees/{eid}/details", headers=ADMIN, json={"mobile": " +91  98000 00001 "})
    assert r.status_code == 200, r.text
    assert r.json()["mobile"] == "+91 98000 00001" and r.json()["local_fields"] == ["mobile"]

    with SessionLocal() as db:
        directory.sync(db, actor="test", force=True)  # the directory still has no mobile
        assert emp(db, "oid-local-1").mobile == "+91 98000 00001"

    # Once the directory has its own value, it wins; the admin's value stays as a fallback.
    directory_of([person("oid-local-1", "gap.person@contoso.com", job_title="Analyst", phone="+91 80 1000 0001", mobile="+91 99999 99999")])
    with SessionLocal() as db:
        directory.sync(db, actor="test", force=True)
        e = emp(db, "oid-local-1")
        assert e.mobile == "+91 99999 99999" and e.local_mobile == "+91 98000 00001"
    out = next(p for p in client.get("/api/employees", headers=ADMIN).json() if p["id"] == eid)
    assert out["local_fields"] == []

    events = client.get("/api/audit", headers=ADMIN, params={"action": "employee.details_edited"}).json()
    assert any("gap.person@contoso.com" in str(ev) for ev in events)


def test_admin_can_clear_a_value_they_filled_in(client, directory_of):
    directory_of([person("oid-local-2", "gap.two@contoso.com")])
    with SessionLocal() as db:
        directory.sync(db, actor="test", force=True)
        eid = emp(db, "oid-local-2").id
    client.put(f"/api/employees/{eid}/details", headers=ADMIN, json={"job_title": "Intern"})
    r = client.put(f"/api/employees/{eid}/details", headers=ADMIN, json={"job_title": ""}).json()
    assert r["job_title"] == "" and r["local_fields"] == []


def _last_auto_sync(hours_ago):
    from datetime import timedelta
    from app.models import Setting, utcnow
    with SessionLocal() as db:
        row = db.get(Setting, "auto.last_directory_sync") or Setting(key="auto.last_directory_sync")
        row.value = (utcnow() - timedelta(hours=hours_ago)).isoformat()
        db.merge(row)
        db.commit()


def test_automatic_directory_sync_runs_when_due_and_records_failures(client, directory_of, monkeypatch):
    assert client.put("/api/automation/switches", headers=ADMIN, json={"key": "auto_directory_sync", "enabled": True}).status_code == 200
    try:
        directory_of([person("oid-auto-1", "auto.person@contoso.com", name="Auto Person")])
        _last_auto_sync(7)
        assert client.post("/api/automation/run", headers=ADMIN).json()["directory_synced"] == 1
        with SessionLocal() as db:
            assert emp(db, "oid-auto-1").active
        # Not due again for 6 hours.
        assert client.post("/api/automation/run", headers=ADMIN).json()["directory_synced"] == 0

        # A broken directory (nobody returned) is never applied; the failure is audited.
        active_before = sum(1 for p in client.get("/api/employees", headers=ADMIN).json())
        monkeypatch.setattr(directory, "load_sample", lambda: [])
        _last_auto_sync(7)
        assert client.post("/api/automation/run", headers=ADMIN).json()["directory_synced"] == 0
        assert sum(1 for p in client.get("/api/employees", headers=ADMIN).json()) == active_before
        events = client.get("/api/audit", headers=ADMIN, params={"action": "automation.directory_sync_failed"}).json()
        assert events and "no people" in str(events[0]["details"])
    finally:
        client.put("/api/automation/switches", headers=ADMIN, json={"key": "auto_directory_sync", "enabled": False})


def test_employee_self_service_details(client, directory_of):
    me = as_user("self.person@contoso.com")
    directory_of([person("oid-self-1", "self.person@contoso.com", name="Self Person", job_title="Analyst", phone="+91 80 1111 0000")])
    with SessionLocal() as db:
        directory.sync(db, actor="test", force=True)
    # Off by default: nothing is editable and edits are refused.
    d = client.get("/api/me/details", headers=me).json()
    assert d["editable"] == [] and "phone" in d["from_directory"]
    assert client.put("/api/me/details", headers=me, json={"mobile": "+91 98 0000 0001"}).status_code == 403
    # Only admins choose the fields; job title can't be opened.
    assert client.put("/api/settings/self-service", headers=SARA, json={"fields": ["mobile"]}).status_code == 403
    assert client.put("/api/settings/self-service", headers=ADMIN, json={"fields": ["job_title"]}).status_code == 422
    try:
        assert client.put("/api/settings/self-service", headers=ADMIN, json={"fields": ["phone", "mobile"]}).json()["fields"] == ["phone", "mobile"]
        r = client.put("/api/me/details", headers=me, json={"mobile": "+91 98 0000 0001"})
        assert r.status_code == 200 and r.json()["mobile"] == "+91 98 0000 0001" and r.json()["local_fields"] == ["mobile"]
        # The directory's phone stays locked; job title is never self-service.
        assert client.put("/api/me/details", headers=me, json={"phone": "1"}).status_code == 409
        assert client.put("/api/me/details", headers=me, json={"job_title": "CEO"}).status_code == 403
        with SessionLocal() as db:
            directory.sync(db, actor="test", force=True)
            assert emp(db, "oid-self-1").mobile == "+91 98 0000 0001"
        ev = client.get("/api/audit", headers=ADMIN, params={"action": "employee.details_edited"}).json()[0]
        assert ev["actor"] == "self.person@contoso.com" and ev["details"]["self_service"] is True
    finally:
        client.put("/api/settings/self-service", headers=ADMIN, json={"fields": []})


def test_photo_upload_for_a_person_survives_sync(client, directory_of):
    directory_of([person("oid-photo-1", "photo.person@contoso.com", name="Photo Person")])
    with SessionLocal() as db:
        directory.sync(db, actor="test", force=True)
        eid = emp(db, "oid-photo-1").id
    assert client.put(f"/api/employees/{eid}/details", headers=ADMIN, json={"photo_url": "javascript:alert(1)"}).status_code == 422
    url = "https://cdn.contoso.com/photo-person.png"
    r = client.put(f"/api/employees/{eid}/details", headers=ADMIN, json={"photo_url": url})
    assert r.status_code == 200, r.text
    assert r.json()["photo_url"] == url and r.json()["local_fields"] == ["photo_url"]
    with SessionLocal() as db:
        directory.sync(db, actor="test", force=True)  # the directory has no photo
        assert emp(db, "oid-photo-1").photo_url == url
    # The signature shows it.
    html = client.post("/api/templates/preview", headers=ADMIN, json={
        "html": "{{#photo_url}}<img src=\"{{photo_url}}\">{{/photo_url}}", "employee_email": "photo.person@contoso.com"}).json()["html"]
    assert url in html
    # People may upload their own once an admin allows it.
    me = as_user("photo.person@contoso.com")
    png = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
    assert client.put("/api/me/details", headers=me, json={"photo_url": url}).status_code == 403
    assert client.post("/api/me/photo", headers=me, json={"filename": "me.png", "data_base64": png}).status_code == 403
    client.put("/api/settings/self-service", headers=ADMIN, json={"fields": ["photo_url"]})
    try:
        assert client.put("/api/me/details", headers=me, json={"photo_url": ""}).json()["photo_url"] == ""
        r = client.post("/api/me/photo", headers=me, json={"filename": "me.png", "data_base64": png})
        assert r.status_code == 200, r.text
        assert "/img/" in r.json()["photo_url"] and r.json()["local_fields"] == ["photo_url"]
    finally:
        client.put("/api/settings/self-service", headers=ADMIN, json={"fields": []})


def test_directory_domains_count_as_internal(client, directory_of):
    from app import signature
    directory_of([person("oid-dom-1", "first.person@vknowtech.ai", name="First Person"),
                  person("oid-dom-2", "second.person@vknowtech.ai", name="Second Person")])
    with SessionLocal() as db:
        directory.sync(db, actor="test", force=True)
        domains = signature.internal_domains(db)
        assert "vknowtech.ai" in domains
        assert signature.recipient_type(["second.person@vknowtech.ai"], domains) == "internal"
        assert signature.recipient_type(["first.person@vknowtech.ai"], domains) == "internal"  # emailing yourself
        assert signature.recipient_type(["second.person@vknowtech.ai", "x@customer.example"], domains) == "external"
        assert signature.recipient_type([], domains) == "external"
    assert "vknowtech.ai" in client.get("/api/settings/internal-domains", headers=ADMIN).json()["domains"]


def test_aliases_subdomains_and_admin_domain_rules(client, directory_of):
    from app import signature
    # proxyAddresses as Graph returns them: the main address, aliases ("smtp:") and a non-mail entry.
    raw = {"mail": "alias.person@vknowtech.ai", "userPrincipalName": "alias.person@vknowtech.onmicrosoft.com",
           "proxyAddresses": ["SMTP:alias.person@vknowtech.ai", "smtp:ap@vknow.in", "X500:/o=Org/cn=ap"]}
    assert directory.aliases_of(raw, raw["mail"]) == "alias.person@vknowtech.onmicrosoft.com ap@vknow.in"
    directory_of([person("oid-alias", "alias.person@vknowtech.ai", aliases="ap@vknow.in alias.person@vknowtech.onmicrosoft.com")])
    with SessionLocal() as db:
        directory.sync(db, actor="test", force=True)
        rules = signature.recipient_rules(db)
        assert rules.check("ap@vknow.in") == (True, "a colleague's address")
        assert rules.check("someone.else@vknow.in")[0] is True  # alias domains are organisation domains
        assert rules.check("x@mail.vknowtech.ai")[0] is False   # subdomains only when switched on
        assert signature.recipient_type(["ap@vknow.in", "sara.khan@contoso.com"], rules) == "internal"
        assert signature.recipient_type(["ap@vknow.in", "x@customer.example"], rules) == "external"

    try:
        bad = client.put("/api/settings/recipients", headers=ADMIN, json={"extra": ["not a domain"]})
        assert bad.status_code == 422
        both = client.put("/api/settings/recipients", headers=ADMIN, json={"extra": ["a.com"], "excluded": ["a.com"]})
        assert both.status_code == 422
        assert client.put("/api/settings/recipients", headers=SARA, json={}).status_code == 403
        out = client.put("/api/settings/recipients", headers=ADMIN,
                         json={"extra": ["@Partner.example."], "excluded": ["vknow.in"], "subdomains": True})
        assert out.status_code == 200, out.text
        got = {d["domain"]: d["source"] for d in out.json()["domains"]}
        assert got["partner.example"] == "added in SignGuard" and "vknow.in" not in got
        assert got["vknowtech.ai"] == "from the directory"
        t = client.post("/api/policies/test", headers=ADMIN, json={"sender_email": "sara.khan@contoso.com",
                        "recipients": ["x@mail.vknowtech.ai", "ap@vknow.in", "y@vknow.in"]}).json()
        why = {c["email"]: (c["internal"], c["why"]) for c in t["recipient_checks"]}
        assert why["x@mail.vknowtech.ai"] == (True, "mail.vknowtech.ai is a subdomain of vknowtech.ai")
        assert why["ap@vknow.in"][0] is True  # a colleague's own alias wins over an excluded domain
        assert why["y@vknow.in"] == (False, "vknow.in is set to count as outside the organisation")
        assert t["recipient_type"] == "external"
        r = client.post("/api/addin/signature", headers=SARA, json={"recipients": ["partner@partner.example"]}).json()
        assert r["recipient_type"] == "internal" and r["recipient_checks"][0]["internal"] and r["build"]
    finally:
        client.put("/api/settings/recipients", headers=ADMIN, json={})


def test_more_person_details_in_signatures(client, directory_of):
    from app import designer
    directory_of([person("oid-det-1", "detail.person@contoso.com", name="Detail Person",
                         office_location="Tower B, Floor 4", city="Hyderabad", country="India")])
    with SessionLocal() as db:
        directory.sync(db, actor="test", force=True)
        e = emp(db, "oid-det-1")
        eid = e.id
        assert (e.office_location, e.city, e.country) == ("Tower B, Floor 4", "Hyderabad", "India")
    url = f"/api/employees/{eid}/details"
    # Office comes from the directory: change it there. Links must be https.
    assert client.put(url, headers=ADMIN, json={"city": "Pune"}).status_code == 409
    assert client.put(url, headers=ADMIN, json={"booking_url": "javascript:alert(1)"}).status_code == 422
    assert client.put(url, headers=SARA, json={"pronouns": "she/her"}).status_code == 403
    out = client.put(url, headers=ADMIN, json={"pronouns": "she/her", "credentials": "MBA, PMP",
                     "personal_linkedin": "https://www.linkedin.com/in/detail", "booking_url": "https://outlook.office.com/bookwithme/x"})
    assert out.status_code == 200, out.text
    assert out.json()["pronouns"] == "she/her" and out.json()["credentials"] == "MBA, PMP"

    design = designer.starter("corporate")
    for b in design["blocks"]:
        if b["type"] == "contact":
            b["props"]["fields"] = ["phone", "email", "office", "booking_url", "personal_linkedin"]
    html = client.post("/api/designer/compile", headers=ADMIN, json={"design": design}).json()["html"]
    shown = client.post("/api/templates/preview", headers=ADMIN, json={"html": html, "employee_email": "detail.person@contoso.com"}).json()["html"]
    assert "Detail Person, MBA, PMP" in shown and "(she/her)" in shown
    assert "Tower B, Floor 4, Hyderabad, India" in shown
    assert 'href="https://outlook.office.com/bookwithme/x"' in shown and "Book a meeting" in shown
    assert 'href="https://www.linkedin.com/in/detail"' in shown
    # Someone without these details: nothing extra, no empty labels.
    plain = client.post("/api/templates/preview", headers=ADMIN, json={"html": html, "employee_email": "sara.khan@contoso.com"}).json()["html"]
    assert "Book a meeting" not in plain and "()" not in plain and "LinkedIn profile" not in plain

    # Self-service: people fill in what an admin opened, and nothing else.
    me = as_user("detail.person@contoso.com")
    try:
        client.put("/api/settings/self-service", headers=ADMIN, json={"fields": ["pronouns"]})
        assert client.put("/api/me/details", headers=me, json={"pronouns": "they/them"}).json()["pronouns"] == "they/them"
        assert client.put("/api/me/details", headers=me, json={"credentials": "PhD"}).status_code == 403
    finally:
        client.put("/api/settings/self-service", headers=ADMIN, json={"fields": []})


def test_email_to_yourself_gets_the_full_signature_by_default(client):
    def send(recipients):
        r = client.post("/api/addin/signature", headers=SARA, json={"recipients": recipients})
        assert r.status_code == 200, r.text
        return r.json()
    me = send(["Sara.Khan@contoso.com"])
    assert me["recipient_type"] == "external" and me["template_name"] == "Full external"
    assert me["recipient_checks"][0]["why"] == "your own address" and "email to yourself" in me["reason"]
    # Yourself plus a colleague is an ordinary internal email.
    assert send(["sara.khan@contoso.com", "meera.iyer@contoso.com"])["template_name"] == "Short internal"
    try:
        assert client.put("/api/settings/recipients", headers=ADMIN, json={"self_as": "internal"}).json()["self_as"] == "internal"
        assert send(["sara.khan@contoso.com"])["template_name"] == "Short internal"
        assert client.put("/api/settings/recipients", headers=ADMIN, json={"self_as": "nobody"}).status_code == 422
    finally:
        client.put("/api/settings/recipients", headers=ADMIN, json={})


def test_people_can_switch_to_an_allowed_signature_in_outlook(client):
    templates = {t["name"]: t for t in client.get("/api/templates", headers=ADMIN).json()}
    full, short = templates["Full external"]["id"], templates["Short internal"]["id"]
    def send(**extra):
        r = client.post("/api/addin/signature", headers=SARA, json={"recipients": ["meera.iyer@contoso.com"], **extra})
        assert r.status_code == 200, r.text
        return r.json()
    assert send()["template_name"] == "Short internal" and send()["choices"] == []
    assert send(choice=full)["template_name"] == "Short internal"  # not offered: ignored
    assert client.put("/api/settings/outlook-choices", headers=SARA, json={"internal": [full]}).status_code == 403
    assert client.put("/api/settings/outlook-choices", headers=ADMIN, json={"internal": [999999]}).status_code == 422
    try:
        assert client.put("/api/settings/outlook-choices", headers=ADMIN, json={"internal": [short, full]}).status_code == 200
        r = send()
        assert [c["name"] for c in r["choices"]] == ["Short internal", "Full external"] and r["template_id"] == short
        picked = send(choice=full)
        assert picked["template_name"] == "Full external" and "chosen in Outlook" in picked["reason"]
        # Choices for colleagues don't apply to email going outside.
        out = client.post("/api/addin/signature", headers=SARA, json={"recipients": ["x@fabrikam.example"], "choice": short}).json()
        assert out["template_name"] == "Full external" and out["choices"] == []
    finally:
        client.put("/api/settings/outlook-choices", headers=ADMIN, json={})


def test_make_a_signature_everyones_signature_for_internal_or_external(client):
    templates = {t["name"]: t for t in client.get("/api/templates", headers=ADMIN).json()}
    full, short = templates["Full external"]["id"], templates["Short internal"]["id"]
    def sig(to):
        return client.post("/api/addin/signature", headers=SARA, json={"recipients": [to]}).json()["template_name"]
    assert sig("x@fabrikam.example") == "Full external"
    assert client.post("/api/policies/default", headers=SARA, json={"template_id": short, "recipient_type": "external"}).status_code == 403
    try:
        r = client.post("/api/policies/default", headers=ADMIN, json={"template_id": short, "recipient_type": "external"})
        assert r.status_code == 200 and r.json()["template_name"] == "Short internal"
        assert sig("x@fabrikam.example") == "Short internal"
        assert sig("meera.iyer@contoso.com") == "Short internal"  # internal rule untouched
    finally:
        client.post("/api/policies/default", headers=ADMIN, json={"template_id": full, "recipient_type": "external"})
    assert sig("x@fabrikam.example") == "Full external"


def test_icons_are_sharp_on_high_resolution_screens(client):
    import io
    from PIL import Image
    r = client.get("/icons/linkedin/0a66c2/20.png")
    assert r.status_code == 200 and Image.open(io.BytesIO(r.content)).size == (60, 60)
    g = client.get("/icons/glyph/phone/2878d0/16.png")
    assert g.status_code == 200 and Image.open(io.BytesIO(g.content)).size == (48, 48)


def test_outlook_gets_a_lock_to_check_the_signature_is_unchanged_at_send(client):
    """The signature is locked: the add-in compares the email at Send with this fingerprint."""
    from app import signature
    r = client.post("/api/addin/signature", headers=SARA, json={"recipients": ["x@fabrikam.example"]}).json()
    lock = r["lock"]
    assert lock["text"] == signature.lock_text(r["html"]) and len(lock["text"]) > 20
    assert lock["links"] and all(l.startswith(("http", "mailto:", "tel:")) for l in lock["links"])
    email = "<p>Hello,</p>" + r["html"]
    assert lock["text"] in signature.lock_text(email)
    assert lock["text"] not in signature.lock_text(email.replace(r["html"][-400:], ""))  # part of it deleted
