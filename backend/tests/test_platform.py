"""Brand kit, designer, AI, compliance, banners, disclaimers, integrity, automation,
assignments, deployments and analytics."""
import pytest
from conftest import ADMIN, ARJUN, LENA, SARA, as_user

from app import compliance, designer, integrity

KIRAN = as_user("kiran.patel@contoso.com")


def sig(client, headers, recipients, **extra):
    r = client.post("/api/addin/signature", json={"recipients": recipients, **extra}, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def test_brand_kit_roundtrip_and_validation(client):
    brand = client.get("/api/brand", headers=ADMIN).json()
    assert brand["primary_color"].startswith("#") and brand["fonts"]
    body = {k: brand[k] for k in brand if k not in ("fonts", "updated_by", "updated_at")}
    bad = client.put("/api/brand", headers=ADMIN, json={**body, "website": "javascript:alert(1)"})
    assert bad.status_code == 422
    assert client.put("/api/brand", headers=SARA, json=body).status_code == 403
    ok = client.put("/api/brand", headers=ADMIN, json={**body, "logo_url": "https://cdn.contoso.com/logo.png"})
    assert ok.status_code == 200 and ok.json()["logo_url"].endswith("logo.png")


def test_designer_template_lifecycle(client):
    design = designer.starter("corporate")
    compiled = client.post("/api/designer/compile", headers=ARJUN, json={"design": design}).json()
    assert "{{name}}" in compiled["html"] and compiled["compliance"]["score"] > 0
    created = client.post("/api/templates", headers=ARJUN, json={"name": "Designer test", "html": compiled["html"], "design": design})
    assert created.status_code == 200, created.text
    t = created.json()
    assert t["latest"]["design"]["blocks"][0]["type"] == "logo"
    assert client.post(f"/api/templates/{t['id']}/submit", headers=ARJUN).status_code == 200
    live = client.post(f"/api/templates/{t['id']}/decide", headers=ADMIN, json={"decision": "approve"}).json()
    assert live["live_version"] == 1 and live["integrity"] is True
    seals = {s["name"]: s["status"] for s in client.get("/api/integrity/templates", headers=ADMIN).json()}
    assert seals["Designer test"] == "sealed"


def test_designer_rejects_unsafe_input():
    html = designer.compile_design({"blocks": [
        {"type": "button", "props": {"url": "javascript:alert(1)", "label": "x"}},
        {"type": "text", "props": {"text": "<script>alert(1)</script>"}},
        {"type": "name"},
    ]})
    assert "javascript:" not in html and "<script>" not in html and "&lt;script&gt;" in html
    try:
        designer.compile_design({"blocks": [{"type": "iframe"}]})
        raise AssertionError("unknown block accepted")
    except designer.DesignError:
        pass


def test_banner_and_disclaimer_added_by_audience(client):
    campaigns = client.get("/api/campaigns", headers=ADMIN).json()
    webinar = next(c for c in campaigns if c["name"] == "Q4 product webinar")
    before = webinar["impressions"]
    s = sig(client, SARA, ["buyer@fabrikam.com"])  # Sales, external
    assert s["campaign"] == "Q4 product webinar" and "Join our live product webinar" in s["html"]
    assert s["disclaimers"] == ["External confidentiality"] and "confidential" in s["html"]
    inside = sig(client, SARA, ["rahul.verma@contoso.com"])
    assert inside["campaign"] is None and inside["disclaimers"] == []
    after = next(c for c in client.get("/api/campaigns", headers=ADMIN).json() if c["id"] == webinar["id"])
    assert after["impressions"] == before + 1

    click = client.get(f"/r/c/{webinar['id']}", follow_redirects=False)
    assert click.status_code == 302 and click.headers["location"] == webinar["link_url"]
    assert client.get("/r/c/99999", follow_redirects=False).status_code == 404


def test_campaign_crud_validates(client):
    bad = client.post("/api/campaigns", headers=ADMIN, json={"name": "x", "link_url": "javascript:alert(1)"})
    assert bad.status_code == 422
    c = client.post("/api/campaigns", headers=ADMIN, json={
        "name": "Ended promo", "headline": "Old", "link_url": "https://example.com",
        "starts_at": "2020-01-01T00:00:00Z", "ends_at": "2020-02-01T00:00:00Z"}).json()
    assert c["state"] == "ended"
    ran = client.post("/api/automation/run", headers=ADMIN).json()
    assert ran["campaigns_ended"] >= 1
    assert client.delete(f"/api/campaigns/{c['id']}", headers=ADMIN).json()["ok"]


def test_disclaimer_crud(client):
    d = client.post("/api/disclaimers", headers=ADMIN, json={
        "name": "Finance regulatory", "text": "Contoso Finance Ltd is regulated.", "departments": "Finance"}).json()
    s = sig(client, as_user("david.chen@contoso.com"), ["vendor@northwind.com"])
    assert "Finance regulatory" in s["disclaimers"] and "is regulated" in s["html"]
    assert client.delete(f"/api/disclaimers/{d['id']}", headers=ADMIN).json()["ok"]


def test_signature_seal_detects_altered_details(client):
    s = sig(client, SARA, ["ceo@fabrikam.com"])
    code = s["verification_code"]
    ok = client.post("/api/verify/signature", json={"code": code, "signature": "Hi there\n" + s["html"]}).json()
    assert ok["result"] == "intact" and "text" not in ok
    forged = s["html"].replace("+91 80 4000 3002", "+44 20 7946 0000")
    bad = client.post("/api/verify/signature", json={"code": code, "signature": forged}).json()
    assert bad["result"] == "altered" and any("+44" in a["received"] for a in bad["altered"])
    assert client.post("/api/verify/signature", json={"code": "SG-AAAA-BBBB", "signature": "x"}).json()["result"] == "unknown_code"


def test_tampered_template_is_not_used(client):
    from app.db import SessionLocal
    from app.models import Template, TemplateVersion

    with SessionLocal() as db:
        t = db.query(Template).filter_by(name="Modern brand").one()
        v = db.get(TemplateVersion, t.live_version_id)
        original = v.html
        v.html = original.replace("{{name}}", "{{name}} - call +1 555 0100 for payments")
        db.commit()
    try:
        s = sig(client, KIRAN, ["client@fabrikam.com"])  # Marketing -> Modern brand normally
        assert s["template_name"] != "Modern brand" and any("integrity" in w for w in s["warnings"])
        status = {x["name"]: x["status"] for x in client.get("/api/integrity/templates", headers=ADMIN).json()}
        assert status["Modern brand"] == "tampered"
        found = client.get("/api/automation", headers=ADMIN).json()["insights"]
        assert found[0]["severity"] == "critical"
    finally:
        with SessionLocal() as db:
            t = db.query(Template).filter_by(name="Modern brand").one()
            db.get(TemplateVersion, t.live_version_id).html = original
            db.commit()
    assert sig(client, KIRAN, ["client@fabrikam.com"])["template_name"] == "Modern brand"


def test_ai_generation_rules_engine(client):
    r = client.post("/api/ai/signature", headers=ADMIN, json={"prompt": "modern two-column with photo, LinkedIn and a book a demo button"})
    assert r.status_code == 200
    body = r.json()
    assert body["engine"] == "rules" and len(body["variants"]) == 3
    first = body["variants"][0]
    # "Two-column" is a row with two columns (logo and photo left, details right).
    assert [len(r["columns"]) for r in first["design"]["settings"]["rows"]][0] == 2
    assert "{{verification_code}}" in first["html"] and first["compliance"]["score"] >= 80
    assert client.post("/api/ai/signature", headers=SARA, json={"prompt": "anything"}).status_code == 403


def test_compliance_rules():
    brand = {"primary_color": "#2878d0", "secondary_color": "#11263f", "font_family": "Arial, Helvetica, sans-serif", "require_logo": True}
    good = compliance.check(designer.compile_design(designer.starter("corporate", brand)), brand)
    assert good["score"] >= 90 and not good["blocking"]
    bad = compliance.check('<table><tr><td style="color:#ff00ff"><a href="javascript:x">{{name}}</a></td></tr></table>', brand)
    assert bad["blocking"] and bad["score"] < 50
    rules = {i["rule"] for i in bad["issues"]}
    assert {"email_safety", "required_fields", "logo", "brand_colors"} <= rules


def test_enforced_compliance_blocks_submission(client):
    brand = client.get("/api/brand", headers=ADMIN).json()
    body = {k: brand[k] for k in brand if k not in ("fonts", "updated_by", "updated_at")}
    client.put("/api/brand", headers=ADMIN, json={**body, "enforce_compliance": True, "min_compliance_score": 95})
    try:
        t = client.post("/api/templates", headers=ARJUN, json={"name": "Off brand", "html": '<table><tr><td style="color:#ff00ff">{{name}}</td></tr></table>'}).json()
        r = client.post(f"/api/templates/{t['id']}/submit", headers=ARJUN)
        assert r.status_code == 422 and "compliance" in r.text
    finally:
        client.put("/api/brand", headers=ADMIN, json=body)


def test_enforced_compliance_blocks_any_error_even_with_a_high_score(client):
    """With enforcement on, a check error blocks submitting whatever the score; with it off, nothing changes."""
    brand = client.get("/api/brand", headers=ADMIN).json()
    body = {k: brand[k] for k in brand if k not in ("fonts", "updated_by", "updated_at")}
    no_email = '<table><tr><td style="font-family:Arial">{{name}}</td></tr></table>'  # "Missing {{email}}" is an error
    try:
        client.put("/api/brand", headers=ADMIN, json={**body, "enforce_compliance": True, "min_compliance_score": 0})
        t = client.post("/api/templates", headers=ARJUN, json={"name": "No email enforced", "html": no_email}).json()
        r = client.post(f"/api/templates/{t['id']}/submit", headers=ARJUN)
        assert r.status_code == 422 and "Missing required field" in r.text
        client.put("/api/brand", headers=ADMIN, json={**body, "enforce_compliance": False})
        t2 = client.post("/api/templates", headers=ARJUN, json={"name": "No email not enforced", "html": no_email}).json()
        assert client.post(f"/api/templates/{t2['id']}/submit", headers=ARJUN).status_code == 200
    finally:
        client.put("/api/brand", headers=ADMIN, json=body)


def test_assignments_matrix(client):
    m = client.get("/api/assignments", headers=ADMIN).json()
    rows = {r["department"]: r["cells"] for r in m["rows"]}
    assert rows["Finance"]["external_new"]["template"] == "Finance external"
    assert rows["Sales"]["internal_new"]["template"] == "Short internal"
    assert rows["Sales"]["external_new"]["banner"] == "Q4 product webinar"
    assert rows["Marketing"]["external_new"]["template"] == "Modern brand"


def test_automation_finds_and_fixes_shadowed_policy(client):
    templates = client.get("/api/templates", headers=ADMIN).json()
    tid = next(t["id"] for t in templates if t["name"] == "Full external")
    p = client.post("/api/policies", headers=ADMIN, json={
        "name": "Sales outside (late)", "priority": 95, "departments": "Sales",
        "recipient_type": "external", "message_type": "new", "template_id": tid}).json()
    found = client.get("/api/automation", headers=ADMIN).json()["insights"]
    shadow = next(f for f in found if "Sales outside (late)" in f["title"])
    assert shadow["action"]["type"] == "disable_policy"
    assert client.post("/api/automation/apply", headers=ADMIN, json={"action": shadow["action"]}).json()["ok"]
    assert not next(x for x in client.get("/api/policies", headers=ADMIN).json() if x["id"] == p["id"])["enabled"]

    made = client.post("/api/automation/apply", headers=ADMIN, json={"action": {"type": "create_department_policy", "department": "Legal"}})
    assert made.status_code == 200 and "Legal to outside" in made.json()["message"]
    assert client.post("/api/automation/apply", headers=SARA, json={"action": {}}).status_code == 403
    sw = client.put("/api/automation/switches", headers=ADMIN, json={"key": "auto_department_policies", "enabled": True}).json()
    assert next(s for s in sw if s["key"] == "auto_department_policies")["enabled"]
    assert client.put("/api/automation/switches", headers=ADMIN, json={"key": "block_tampered_templates", "enabled": False}).status_code == 422


def test_deployments(client):
    # Google Workspace isn't connected in tests: no pretend run, a clear refusal instead.
    g = client.post("/api/deployments", headers=ADMIN, json={"target": "google_workspace", "scope": "department", "scope_value": "Sales"})
    assert g.status_code == 409 and "Google Workspace isn't connected" in g.text

    m = client.post("/api/deployments", headers=ADMIN, json={"target": "microsoft_365"}).json()
    # Microsoft 365 only produces an export for PowerShell; it never reports signatures as applied.
    m_done = client.get(f"/api/deployments/{m['id']}", headers=ADMIN).json()
    assert m_done["status"] == "exported" and m_done["mode"] == "script"
    assert all(i["status"] == "exported" and "Nothing has changed in Outlook" in i["message"] for i in m_done["items"])
    export = client.get(f"/api/deployments/{m['id']}/export", headers=ADMIN).json()
    assert len(export) == 8 and all("SG-XXXX" not in e["html"] for e in export)
    assert client.post("/api/deployments", headers=SARA, json={"target": "microsoft_365"}).status_code == 403
    status = client.get("/api/integrations", headers=ADMIN).json()
    assert status["google_workspace"]["connected"] is False and status["google_workspace"]["last_deployment"] is None


def test_analytics_and_trust_center(client):
    a = client.get("/api/analytics?days=7", headers=ADMIN).json()
    assert a["totals"]["signatures"] > 0 and len(a["series"]) == 7
    assert a["totals"]["banner_impressions"] >= 1
    assert any(t["name"] == "Full external" for t in a["by_template"])
    assert client.get("/api/analytics", headers=SARA).status_code == 403
    tc = client.get("/api/trust-center", headers=ADMIN).json()
    assert tc["tampered_templates"] == 0 and tc["signatures_today"] > 0


def test_integrity_text_compare():
    lines = integrity.visible_lines("<table><tr><td>A B</td></tr><tr><td>T +1 2</td></tr></table>")
    assert integrity.compare(lines, "x a b y\nt +1 2")["result"] == "intact"
    assert integrity.compare(lines, "a b\nt +1 23")["result"] == "altered"


def test_policy_reorder_and_tester_extras(client):
    policies = client.get("/api/policies", headers=ADMIN).json()
    ids = [p["id"] for p in policies]
    reversed_ids = list(reversed(ids))
    out = client.post("/api/policies/reorder", headers=ADMIN, json={"ids": reversed_ids})
    assert out.status_code == 200 and [p["id"] for p in out.json()] == reversed_ids
    assert [p["priority"] for p in out.json()] == [10 * (n + 1) for n in range(len(ids))]
    assert client.post("/api/policies/reorder", headers=ADMIN, json={"ids": ids[:1]}).status_code == 422
    assert client.post("/api/policies/reorder", headers=SARA, json={"ids": ids}).status_code == 403
    client.post("/api/policies/reorder", headers=ADMIN, json={"ids": ids})  # restore
    t = client.post("/api/policies/test", headers=ADMIN, json={"sender_email": "sara.khan@contoso.com", "recipients": ["x@fabrikam.com"]}).json()
    assert t["campaign"] == "Q4 product webinar" and "External confidentiality" in t["disclaimers"]


def test_my_signature_has_a_copyable_version_without_a_fake_code(client):
    r = client.get("/api/me/trust", headers={"X-Dev-User": "sara.khan@contoso.com"})
    assert r.status_code == 200
    body = r.json()
    html = body["signature_for_mail_apps"]
    assert "Sara Khan" in html
    assert "SG-XXXX" not in html  # previews show a placeholder code; the pasted copy must not


def test_emoji_element_offers_only_sun_night_cloud():
    from app import designer
    assert set(designer.EMOJIS) == {"sun", "night", "cloud"}
    base = {"settings": {}, "blocks": [{"type": "name"}]}
    for choice, entity in (("sun", "&#9728;"), ("night", "&#127769;"), ("cloud", "&#9729;")):
        d = {**base, "blocks": base["blocks"] + [{"type": "emoji", "props": {"emoji": choice}}]}
        assert entity in designer.compile_design(designer.normalize(d))
    # Anything else falls back to the sun, never arbitrary text.
    d = {**base, "blocks": [{"type": "emoji", "props": {"emoji": "<script>"}}]}
    out = designer.compile_design(designer.normalize(d))
    assert "&#9728;" in out and "<script>" not in out


def test_simulator_previews_do_not_count_as_outlook_use(client):
    """The admin web's Outlook simulator calls the same endpoint as the add-in, but must never look like adoption."""
    before = client.get("/api/analytics", headers=ADMIN).json()["totals"]
    before_integ = client.get("/api/integrations", headers=ADMIN).json()["microsoft_365"]["addin_active_senders_7d"]
    r = client.post("/api/addin/signature", headers=LENA, json={"recipients": ["x@fabrikam.com"], "client": "simulator"})
    assert r.status_code == 200 and r.json()["html"]
    after = client.get("/api/analytics", headers=ADMIN).json()["totals"]
    assert after["signatures"] == before["signatures"]
    assert after["not_from_outlook"] == before.get("not_from_outlook", 0) + 1
    assert client.get("/api/integrations", headers=ADMIN).json()["microsoft_365"]["addin_active_senders_7d"] == before_integ
    # The add-in (no client field, as older add-in builds send) still counts.
    client.post("/api/addin/signature", headers=LENA, json={"recipients": ["x@fabrikam.com"]})
    assert client.get("/api/analytics", headers=ADMIN).json()["totals"]["signatures"] == before["signatures"] + 1
    # Anything else is refused.
    assert client.post("/api/addin/signature", headers=LENA, json={"client": "script"}).status_code == 422


def test_image_upload_is_served_publicly_and_checked(client):
    import base64
    png = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")
    body = {"filename": "logo.png", "data_base64": base64.b64encode(png).decode()}
    assert client.post("/api/assets", headers=SARA, json=body).status_code == 403  # admins only
    r = client.post("/api/assets", headers=ADMIN, json=body)
    assert r.status_code == 200, r.text
    a = r.json()
    assert a["content_type"] == "image/png" and a["url"].endswith(f"/img/{a['id']}.png")
    # The same bytes again reuse the first address.
    assert client.post("/api/assets", headers=ADMIN, json=body).json()["id"] == a["id"]

    # Public: no sign-in, right type, long cache, no sniffing.
    img = client.get(f"/img/{a['id']}.png")
    assert img.status_code == 200 and img.content == png
    assert img.headers["content-type"] == "image/png" and "immutable" in img.headers["cache-control"]
    assert img.headers["x-content-type-options"] == "nosniff"
    assert client.get("/img/doesnotexist.png").status_code == 404

    # Only real PNG/JPEG/GIF bytes; SVG (script) and oversized files are refused.
    svg = base64.b64encode(b"<svg xmlns='http://www.w3.org/2000/svg'><script>alert(1)</script></svg>").decode()
    assert client.post("/api/assets", headers=ADMIN, json={"filename": "x.png", "data_base64": svg}).status_code == 422
    big = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"0" * (512 * 1024)).decode()
    assert client.post("/api/assets", headers=ADMIN, json={"filename": "big.png", "data_base64": big}).status_code == 422

    # An uploaded image works as the brand logo and as a banner image, even on a local http:// address.
    brand = client.get("/api/brand", headers=ADMIN).json()
    keep = brand["logo_url"]
    put = {k: v for k, v in brand.items() if k not in ("updated_by", "updated_at", "fonts")}
    try:
        assert client.put("/api/brand", headers=ADMIN, json={**put, "logo_url": a["url"]}).status_code == 200
        c = client.post("/api/campaigns", headers=ADMIN, json={"name": "Upload banner", "headline": "Hi",
                        "link_url": "https://example.com", "image_url": a["url"]})
        assert c.status_code == 200, c.text
        assert client.delete(f"/api/campaigns/{c.json()['id']}", headers=ADMIN).json()["ok"]
    finally:
        client.put("/api/brand", headers=ADMIN, json={**put, "logo_url": keep})


def test_editor_marks_change_nothing_else(client):
    """The canvas shows the real signature: editor HTML minus its marks is exactly the saved HTML."""
    for kind in ("corporate", "split", "minimal"):
        d = designer.starter(kind, {})
        d["blocks"].append({"id": "bx", "type": "button", "props": {}})  # no link: renders nothing
        plain = designer.compile_design(d)
        marked = designer.compile_design(d, marks=True)
        assert marked.count("data-sg-block=") == len(d["blocks"])
        assert 'data-sg-block="bx"' in marked
        assert designer.strip_editor_marks(marked).replace("\n", "") == plain.replace("\n", "")
    r = client.post("/api/designer/compile", headers=ADMIN, json={"design": designer.starter("corporate", {}), "editor": True}).json()
    assert "data-sg-block" not in r["html"] and 'data-sg-block="b1"' in r["editor_html"]


def test_older_html_signatures_rebuild_in_the_designer(client):
    from app.seed import FINANCE, FULL, SHORT
    d = designer.from_html(FULL, {})
    assert [b["type"] for b in d["blocks"]] == ["name", "delegation", "title", "contact", "verification", "banner", "disclaimer"]
    assert d["blocks"][0]["props"]["size"] == 15 and d["blocks"][0]["props"]["color"] == "#102a43"
    assert d["blocks"][2]["props"]["show_department"] and d["blocks"][2]["props"]["show_company"]
    assert d["blocks"][3]["props"]["fields"] == ["phone", "mobile", "email"]
    assert d["settings"]["font"].startswith("Arial") and d["settings"]["font_size"] == 13
    fin = designer.from_html(FINANCE, {})
    notice = [b for b in fin["blocks"] if b["type"] == "text"]
    assert notice and notice[0]["props"]["text"].startswith("{{company}} Finance will never ask")
    assert [b["type"] for b in designer.from_html(SHORT, {})["blocks"]][:4] == ["name", "title", "contact", "delegation"]
    assert "{{verification_code}}" in designer.compile_design(fin)
    assert designer.from_html("<p>hello</p>", {})["blocks"]  # nothing recognisable: a starter layout
    r = client.post("/api/designer/from-html", headers=ADMIN, json={"html": FULL})
    assert r.status_code == 200 and r.json()["design"]["blocks"][0]["type"] == "name"


def test_typed_text_replaces_each_persons_value_only_when_set():
    base = {"blocks": [
        {"type": "name", "props": {"text": "Support <Team>"}},
        {"type": "title", "props": {"text": "Customer care", "show_department": True}},
        {"type": "contact", "props": {"fields": ["phone", "email", "website", "mobile"],
                                      "values": {"phone": "+91 80 1234 5678", "email": "help@vknowtech.ai", "website": "vknowtech.ai"}}},
    ]}
    html = designer.compile_design(base)
    assert "Support &lt;Team&gt;" in html and "{{name}}" not in html and "<Team>" not in html
    assert "Customer care" in html and "{{job_title}}" not in html and "{{department}}" not in html
    assert 'href="tel:+918012345678"' in html and 'href="mailto:help@vknowtech.ai"' in html
    assert 'href="https://vknowtech.ai"' in html and "{{phone}}" not in html
    assert "{{#mobile}}" in html  # not typed: still each person's own, left out when empty
    # Empty typed text means each person's own value again.
    plain = designer.compile_design({"blocks": [{"type": "name", "props": {"text": "  "}}, {"type": "contact", "props": {"values": {"phone": ""}}}]})
    assert "{{name}}" in plain and "{{#phone}}" in plain
    # A typed value can't smuggle a link.
    bad = designer.compile_design({"blocks": [{"type": "contact", "props": {"fields": ["website"], "values": {"website": "javascript:alert(1)"}}}]})
    assert "href=" not in bad and "javascript:alert(1)" in bad


def test_rows_and_columns_layout(client):
    g = {"settings": {"rows": [{"id": "top", "columns": [{"width": 30, "valign": "middle"}, {"align": "right"}], "divider": True},
                               {"id": "bottom"}]},
         "blocks": [{"type": "logo", "row": "top", "col": 0}, {"type": "name", "row": "top", "col": 1},
                    {"type": "contact", "row": "bottom", "col": 7}, {"type": "address", "row": "missing"}]}
    n = designer.normalize(g)
    assert [(b["row"], b["col"]) for b in n["blocks"]] == [("top", 0), ("top", 1), ("bottom", 0), ("top", 0)]
    assert designer.normalize(n) == n
    html = designer.compile_design(g)
    assert 'width="168"' in html and 'valign="middle"' in html and "border-right:2px solid" in html and 'align="right"' in html
    # Older one- and two-column designs convert to rows and columns.
    split = designer.normalize(designer.starter("split", {}))
    assert [len(r["columns"]) for r in split["settings"]["rows"]] == [2, 1]
    assert {b["type"]: (b["row"], b["col"]) for b in split["blocks"]}["logo"] == ("r1", 0)
    assert {b["type"]: (b["row"], b["col"]) for b in split["blocks"]}["banner"] == ("r2", 0)
    starters = client.get("/api/designer/starters", headers=ADMIN).json()
    assert all("rows" in s["design"]["settings"] for s in starters if s["design"].get("mode") != "freeform")
    with pytest.raises(designer.DesignError):
        designer.normalize({"settings": {"rows": [{}] * 13}, "blocks": []})


def test_every_element_can_be_reworded_and_social_links_styled():
    d = {"blocks": [
        {"type": "social", "props": {"style": "circles", "colors": "network", "networks": ["linkedin", "github", "whatsapp"],
                                     "urls": {"github": "https://github.com/vknow", "whatsapp": "javascript:alert(1)"}}},
        {"type": "contact", "props": {"fields": ["phone", "email"], "labels": {"phone": "Tel:", "email": ""}}},
        {"type": "address", "props": {"text": "Hyderabad <HQ>"}},
        {"type": "delegation", "props": {"prefix": "for"}},
        {"type": "verification", "props": {"prefix": "Check at {{verify_url}}:"}},
    ]}
    html = designer.compile_design(d)
    assert 'href="https://github.com/vknow"' in html and "#0a66c2" in html and "{{#linkedin_url}}" in html
    assert "javascript:" not in html and ">WA<" not in html  # an unsafe link is dropped, so is that network
    assert "Tel:" in html and ">E<" not in html and "Hyderabad &lt;HQ&gt;" in html
    assert "for <b>{{on_behalf_of}}</b>" in html and "Check at {{verify_url}}:" in html and "{{verification_code}}" in html
    text = designer.compile_design({"blocks": [{"type": "social", "props": {"style": "text", "size": "large"}}]})
    assert "background:" not in text.split("<a ")[1] and "font-size:14px" in text


def test_image_spacing_row_background_and_show_on():
    d = {"settings": {"rows": [{"id": "r1", "background": "#f4f7fb", "padding": 12, "columns": [{}]}, {"id": "r2"}]},
         "blocks": [
             {"type": "image", "row": "r1", "props": {"src": "https://cdn.contoso.com/award.png", "width": 90, "link": "https://contoso.com", "alt": "Award"}},
             {"type": "image", "row": "r1", "props": {"src": "javascript:alert(1)"}},
             {"type": "text", "row": "r2", "props": {"text": "Book a call", "link": "https://cal.contoso.com", "space_above": 10}},
             {"type": "text", "row": "r2", "props": {"text": "Thanks for your reply", "show_on": "replies"}},
             {"type": "feedback", "row": "r2", "props": {"question": "Rate us", "labels": {"poor": "Not good"}}},
             {"type": "disclaimer", "row": "r2", "props": {"show_on": "new"}},
         ]}
    html = designer.compile_design(d)
    assert 'bgcolor="#f4f7fb"' in html and "padding:12px;" in html
    assert 'src="https://cdn.contoso.com/award.png" width="90"' in html and "javascript:" not in html
    assert '<a href="https://cal.contoso.com"' in html and "height:10px" in html
    assert "{{#is_reply}}" in html and "Thanks for your reply" in html
    assert "{{feedback_url}}/great" in html and "Not good" in html and "Rate us" in html
    assert "{{#is_new}}<tr><td><!--sg:disclaimer-->" not in html  # banner/disclaimer always keep their place
    from app.rendering import check_template
    assert check_template(html) == []


def test_preview_shows_reply_only_elements_on_replies(client):
    who = client.get("/api/employees", headers=ADMIN).json()[0]["email"]
    html = designer.compile_design({"blocks": [{"type": "text", "props": {"text": "NEW ONLY", "show_on": "new"}},
                                               {"type": "text", "props": {"text": "REPLY ONLY", "show_on": "replies"}}]})
    new = client.post("/api/templates/preview", headers=ADMIN, json={"html": html, "employee_email": who}).json()["html"]
    reply = client.post("/api/templates/preview", headers=ADMIN, json={"html": html, "employee_email": who, "message_type": "reply"}).json()["html"]
    assert "NEW ONLY" in new and "REPLY ONLY" not in new
    assert "REPLY ONLY" in reply and "NEW ONLY" not in reply


def test_feedback_answers_are_recorded_only_when_sent(client):
    from app import feedback
    who = client.get("/api/employees", headers=ADMIN).json()[0]
    token = feedback.token_for(who["email"])
    before = client.get("/api/feedback", headers=ADMIN).json()["total"]
    page = client.get(f"/f/{token}/great")
    assert page.status_code == 200 and "Send feedback" in page.text and who["name"] in page.text
    assert client.get("/api/feedback", headers=ADMIN).json()["total"] == before  # opening a link records nothing
    form = {"Content-Type": "application/x-www-form-urlencoded"}
    sent = client.post(f"/f/{token}", content="rating=great&comment=Very+helpful", headers=form)
    assert sent.status_code == 200 and "Thank you" in sent.text
    client.post(f"/f/{token}", content="rating=poor", headers=form)  # a repeat from the same place is ignored
    report = client.get("/api/feedback", headers=ADMIN).json()
    assert report["total"] == before + 1 and report["by_rating"]["great"] >= 1
    assert any(c["comment"] == "Very helpful" for c in report["comments"])
    # A token changed to point at someone else is refused.
    forged = feedback.token_for("someone@else.com").split(".")[0] + "." + token.split(".")[1]
    assert "isn't valid" in client.get(f"/f/{forged}/great").text
    assert client.get("/api/feedback", headers=SARA).status_code == 403


def test_any_element_can_be_aligned_right():
    html = designer.compile_design({"blocks": [{"type": "logo", "props": {"align": "right"}}, {"type": "name", "props": {"align": "left"}}]})
    assert '<td align="right" style="text-align:right;"><table cellpadding="0" cellspacing="0" border="0" align="right">{{#logo_url}}' in html
    assert html.count('align="right"') == 2


def _ff(id, t, x, y, w, h, **k):
    return {"id": id, "type": t, "x": x, "y": y, "w": w, "h": h, **k}


def test_freeform_layout_compiles_to_tables_with_exact_columns_and_gaps():
    from app import freeform
    d = {"mode": "freeform", "settings": {"width": 560}, "nodes": [
        _ff("bg", "shape", 0, 0, 560, 120, props={"background": "#f4f7fb", "radius": 8}),
        _ff("name", "name", 16, 16, 300, 33), _ff("title", "text", 16, 52, 300, 24, props={"text": "TITLE"}),
        _ff("logo", "logo", 420, 16, 120, 48, rot=12),
        _ff("contact", "text", 16, 140, 400, 24, props={"text": "CONTACT"}, rot=30),
        _ff("box", "container", 0, 190, 560, 80, props={"background": "#e8eef6", "padding": 12},
            children=[_ff("inner", "text", 10, 8, 200, 24, props={"text": "INNER"})]),
    ]}
    n = designer.normalize(d)
    assert n["mode"] == "freeform" and {x["id"]: x["rot"] for x in n["nodes"]} == {"bg": 0, "name": 0, "title": 0, "logo": 12, "contact": 0, "box": 0}
    assert designer.normalize(n) == n
    html = designer.compile_design(d)
    assert 'bgcolor="#f4f7fb"' in html and 'bgcolor="#e8eef6"' in html and "padding:12px" in html
    assert 'width="104"' in html  # the gap between the name column (16+300) and the logo (420)
    assert 'height="20"' in html  # 120 → 140: the gap above the contact line
    assert "{{name}}" in html and "{{logo_url}}" in html and 'width="120"' in html
    assert freeform.problems(d) == []  # the shape behind becomes a background, not an overlap
    from app.rendering import check_template
    assert check_template(html) == []


def test_freeform_overlaps_are_reported_and_block_submit(client):
    from app import freeform
    bad = {"mode": "freeform", "nodes": [_ff("a", "text", 0, 0, 200, 30, props={"text": "A"}),
                                         _ff("b", "text", 100, 10, 200, 30, props={"text": "B"})]}
    assert freeform.problems(bad)
    r = client.post("/api/designer/compile", headers=ADMIN, json={"design": bad}).json()
    assert r["layout_problems"] and "A" in r["html"] and "B" in r["html"]  # still shown, one under the other
    t = client.post("/api/templates", headers=ADMIN, json={"name": "Freeform overlap", "html": r["html"], "design": bad}).json()
    assert t["latest"]["design"]["mode"] == "freeform"  # saved and reopened as freeform
    sub = client.post(f"/api/templates/{t['id']}/submit", headers=ADMIN, json={})
    assert sub.status_code == 422 and "overlap" in str(sub.json())
    with pytest.raises(designer.DesignError):
        designer.normalize({"mode": "freeform", "nodes": [_ff(f"n{i}", "text", 0, i * 20, 50, 20) for i in range(121)]})


def test_freeform_starters_compile_without_problems(client):
    from app import freeform
    starters = {x["id"]: x for x in client.get("/api/designer/starters", headers=ADMIN).json()}
    for k in ("free-card", "free-blank"):
        d = starters[k]["design"]
        assert d["mode"] == "freeform" and freeform.problems(d) == []
        assert "{{name}}" in designer.compile_design(d)


def test_health_says_which_build_answers(client):
    body = client.get("/api/health").json()
    assert body["ok"] and body["build"]  # "local" here; the commit on Render


def test_freeform_styling_tables_qr_codes_and_icon_images(client):
    import re
    from app import feedback, qr
    from app.rendering import check_template
    d = {"mode": "freeform", "settings": {"width": 560}, "nodes": [
        _ff("t", "text", 0, 0, 300, 40, props={"text": "Styled", "margin": 6, "pad": 8, "background": "#eef2f7", "border_width": 1,
                                                "font_family": "Georgia", "line_height": 1.6, "letter_spacing": 1, "text_transform": "uppercase"}),
        _ff("tb", "table", 0, 60, 400, 80, props={"rows": 2, "cols": 2, "cells": [["Office", "Hours"], ["{{phone}}", "9-6"]]}),
        _ff("q1", "qr", 420, 0, 100, 100, props={"kind": "card"}),
        _ff("q2", "qr", 420, 110, 100, 100, props={"kind": "url", "url": "https://vknowtech.ai/contact"}),
        _ff("s", "social", 0, 160, 200, 30, props={"style": "icons", "colors": "network", "networks": ["linkedin"]}),
    ]}
    html = designer.compile_design(d)
    assert "font-family:Georgia" in html and "letter-spacing:1px" in html and "padding:8px" in html and 'bgcolor="#eef2f7"' in html
    assert "border-collapse:collapse" in html and "{{phone}}" in html and "{{qr_card_url}}" in html
    assert check_template(html) == []
    # The images email apps load: signed QR link, each person's contact card, round icons.
    link = re.search(r'/qr/u/[^"]+', html).group(0).replace("&amp;", "&")
    r = client.get(link)
    assert r.status_code == 200 and r.headers["content-type"] == "image/png" and r.content[:4] == b"\x89PNG"
    assert client.get(link.replace("/qr/u/", "/qr/u/x")).status_code == 404  # changed payload: refused
    who = client.get("/api/employees", headers=ADMIN).json()[0]
    card = client.get(f"/qr/c/{feedback.token_for(who['email'])}.png?c=0a66c2&s=200")
    assert card.status_code == 200 and card.content[:4] == b"\x89PNG"
    assert "BEGIN:VCARD" in qr.vcard(who["name"], "", "Co", "", "", who["email"], "")
    icon = client.get(re.search(r'/icons/[^"]+\.png', html).group(0))
    assert icon.status_code == 200 and icon.content[:4] == b"\x89PNG"
    assert client.get("/icons/myspace/000000/20.png").status_code == 404
    # The preview fills in the person's contact-card address.
    out = client.post("/api/templates/preview", headers=ADMIN, json={"html": html, "employee_email": who["email"]}).json()["html"]
    assert "/qr/c/" in out and "{{qr_card_url}}" not in out


def test_gallery_designs_compile_cleanly_and_follow_the_brand(client):
    from app.rendering import check_template
    starters = client.get("/api/designer/starters", headers=ADMIN).json()
    gallery = [s for s in starters if s["group"] == "Earlier designs" and s["description"]]  # the Dec 2 gallery, now listed last
    assert len(gallery) == 15 and all(s["description"] for s in gallery)
    brand = client.get("/api/brand", headers=ADMIN).json()
    for s in gallery:
        out = client.post("/api/designer/compile", headers=ADMIN, json={"design": s["design"]}).json()
        assert "{{name}}" in out["html"] or "{{#name}}" in out["html"], s["id"]
        assert not check_template(out["html"]), (s["id"], check_template(out["html"]))
        assert out["compliance"]["score"] >= 80, (s["id"], out["compliance"])
    band = next(s for s in gallery if s["id"] == "header-band")
    assert band["design"]["settings"]["rows"][0]["background"].lower() == brand["primary_color"].lower()
    # The sales button links to each person's own booking page, and is left out for anyone without one.
    sales = next(s for s in gallery if s["id"] == "sales")
    html = client.post("/api/designer/compile", headers=ADMIN, json={"design": sales["design"]}).json()["html"]
    assert '{{#booking_url}}' in html and 'href="{{booking_url}}"' in html
    plain = client.post("/api/templates/preview", headers=ADMIN, json={"html": html, "employee_email": "sara.khan@contoso.com"}).json()["html"]
    assert "Book a meeting" not in plain
    # A job title's colour is used (it used to be ignored).
    title = designer.normalize({"settings": {"rows": [{"id": "r1"}]}, "blocks": [{"id": "t", "type": "title", "row": "r1", "col": 0, "props": {"color": "#ffffff"}}]})
    assert "color:#ffffff" in designer.compile_design(title)


def test_signature_usage_lists_who_gets_it(client):
    templates = {t["name"]: t["id"] for t in client.get("/api/templates", headers=ADMIN).json()}
    usage = client.get(f"/api/templates/{templates['Short internal']}/usage", headers=ADMIN).json()
    sara = next(p for p in usage["people"] if p["email"] == "sara.khan@contoso.com")
    assert "internal_new" in sara["cases"] and "external_new" not in sara["cases"]
    assert client.get("/api/templates/999999/usage", headers=ADMIN).status_code == 404


def test_links_dial_open_and_go_somewhere(client):
    from app import compliance
    from app.rendering import render
    # Phone links: digits and "+" only, in every signature, without re-approving it.
    out = render('<a href="tel:{{phone}}">{{phone}}</a>', {"phone": "+91 80 4000 1001"})
    assert 'href="tel:+918040001001"' in out and ">+91 80 4000 1001<" in out
    # LinkedIn icon set to each person's profile, with the company page as fallback.
    design = designer.normalize({"settings": {"rows": [{"id": "r1"}]}, "blocks": [
        {"id": "s", "type": "social", "row": "r1", "col": 0, "props": {"networks": ["linkedin"], "style": "icons", "linkedin_from": "person"}}]})
    html = designer.compile_design(design)
    assert 'href="{{linkedin_link}}"' in html
    assert 'href="https://linkedin.com/in/me"' in render(html, {"personal_linkedin": "https://linkedin.com/in/me", "linkedin_url": "https://linkedin.com/company/x"})
    assert 'href="https://linkedin.com/company/x"' in render(html, {"linkedin_url": "https://linkedin.com/company/x"})
    assert "linkedin" not in render(html, {}).lower()  # neither: no icon at all
    # A link that goes nowhere is critical, and blocks Submit.
    bad = compliance.check('<table><tr><td><a href="#">Book</a> <a href="www.x.com">x</a></td></tr></table>')
    assert any(i["rule"] == "links" and i["severity"] == "critical" for i in bad["issues"])
    t = client.post("/api/templates", headers=ARJUN, json={"name": "Dead link test", "html": '<table><tr><td>{{name}} <a href="#">Book</a></td></tr></table>'}).json()
    r = client.post(f"/api/templates/{t['id']}/submit", headers=ARJUN)
    assert r.status_code == 422 and "go nowhere" in str(r.json())


def test_uploaded_icons_replace_signguards_and_shapes_work(client):
    from app.rendering import check_template, render
    design = designer.normalize({"settings": {"rows": [{"id": "r1"}]}, "blocks": [
        {"id": "s", "type": "social", "row": "r1", "col": 0,
         "props": {"networks": ["linkedin", "website"], "style": "icons", "icon_shape": "rounded"}}]})
    html = designer.compile_design(design)
    assert not check_template(html)
    base = {"linkedin_url": "https://www.linkedin.com/company/x/", "website": "https://x.example"}
    plain = render(html, base)
    assert "/icons/linkedin/" in plain and "?shape=rounded" in plain and "/icons/website/" in plain
    own = render(html, {**base, "icon_linkedin": "https://cdn.example/linkedin.png"})
    assert 'src="https://cdn.example/linkedin.png"' in own and "/icons/linkedin/" not in own and "/icons/website/" in own
    # Icon images go through the Brand kit (admins only, https only, known networks only).
    brand = client.get("/api/brand", headers=ADMIN).json()
    body = {k: brand[k] for k in brand if k not in ("fonts", "updated_by", "updated_at")}
    assert client.put("/api/brand", headers=ADMIN, json={**body, "icon_images": {"linkedin": "javascript:x"}}).status_code == 422
    assert client.put("/api/brand", headers=ADMIN, json={**body, "icon_images": {"myspace": "https://a.example/i.png"}}).status_code == 422
    try:
        ok = client.put("/api/brand", headers=ADMIN, json={**body, "icon_images": {"linkedin": "https://cdn.example/li.png"}})
        assert ok.status_code == 200 and ok.json()["icon_images"] == {"linkedin": "https://cdn.example/li.png"}
    finally:
        client.put("/api/brand", headers=ADMIN, json={**body, "icon_images": {}})
    assert client.get("/icons/linkedin/0a66c2/24.png?shape=square").status_code == 200
    assert client.get("/icons/linkedin/0a66c2/24.png?shape=star").status_code == 404


def test_official_design_uses_contact_icons_and_a_brand_band(client):
    from app.rendering import check_template, render
    starters = {s["id"]: s for s in client.get("/api/designer/starters", headers=ADMIN).json()}
    html = client.post("/api/designer/compile", headers=ADMIN, json={"design": starters["official"]["design"]}).json()["html"]
    assert not check_template(html)
    assert "/icons/glyph/phone/" in html and "/icons/glyph/email/" in html and "/icons/glyph/address/" in html
    assert "/icons/o/linkedin/white/none/" in html  # the official white version on the brand band
    out = render(html, {"name": "A", "email": "a@x.example", "website": "https://x.example", "website_label": "x.example",
                        "linkedin_url": "https://linkedin.com/company/x", "address": "Somewhere"})
    assert ">x.example<" in out and "linkedin.com/company/x" in out
    for kind in ("phone", "mobile", "email", "website", "address"):
        r = client.get(f"/icons/glyph/{kind}/2878d0/16.png")
        assert r.status_code == 200 and r.content[:4] == b"\x89PNG"
    assert client.get("/icons/glyph/fax/2878d0/16.png").status_code == 404
    assert client.get("/icons/linkedin/ffffff/24.png?ink=2878d0").status_code == 200
    assert client.get("/icons/linkedin/ffffff/24.png?ink=nothex").status_code == 404


def test_band_icons_keep_a_visible_mark_and_white_text_on_a_band_is_fine(client):
    from app import compliance
    starters = {s["id"]: s for s in client.get("/api/designer/starters", headers=ADMIN).json()}
    design = starters["official"]["design"]
    accent = design["settings"]["accent"].lstrip("#").lower()
    html = designer.compile_design(designer.normalize(design))
    assert "/icons/o/linkedin/white/" in html and "ink=ffffff" not in html  # official white icons on the band
    assert f"/icons/glyph/phone/{accent}/" in html
    report = compliance.check(html)
    assert not any("Low-contrast" in i["message"] for i in report["issues"]), report["issues"]
    # White text with no coloured background behind it is still reported.
    bad = compliance.check('<table><tr><td style="color:#ffffff;">Hidden</td></tr></table>')
    assert any("Low-contrast" in i["message"] for i in bad["issues"])


def test_premium_gallery_eight_distinct_designs_compile_to_clean_email_html(client):
    import re as _re
    from app import compliance, freeform
    from app.rendering import check_template, render
    starters = client.get("/api/designer/starters", headers=ADMIN).json()
    premium = [s for s in starters if s["group"] == "Freeform designs" and s["id"] in freeform.PREMIUM]
    assert [s["id"] for s in premium] == list(freeform.PREMIUM)  # in order
    values = {"name": "Asha Rao", "job_title": "Head of Training", "department": "Learning", "company": "Acme",
              "phone": "+91 90000 00000", "email": "asha@acme.example", "website": "https://acme.example",
              "website_label": "acme.example", "logo_url": "https://acme.example/logo.png", "photo_url": "https://acme.example/p.jpg",
              "linkedin_url": "https://www.linkedin.com/company/acme/", "booking_url": "https://acme.example/book",
              "address": "1 Main Road"}
    shapes = set()
    for s in premium:
        d = s["design"]
        assert d["mode"] == "freeform" and not freeform.problems(d), (s["id"], freeform.problems(d))
        html = freeform.compile_design(d)
        assert not check_template(html), (s["id"], check_template(html))
        assert len(html) < 20000, (s["id"], len(html))
        report = compliance.check(html)
        assert report["score"] >= 85 and not report["blocking"], (s["id"], report["issues"])
        out = render(html, values)
        assert "Asha Rao" in out and "{{" not in out, s["id"]
        for href in _re.findall(r'href="([^"]*)"', out):
            assert href.startswith(("https://", "mailto:", "tel:")), (s["id"], href)
        shapes.add(tuple(sorted((n["type"], n["x"], n["w"]) for n in d["nodes"])))
    assert len(shapes) == len(premium) >= 12  # genuinely different layouts, not one layout recoloured
    fonts = {s["design"]["settings"]["font"] for s in premium}
    assert len(fonts) >= 4


def test_no_stray_separators_when_someone_has_no_job_title(client):
    import re
    from app import freeform
    from app.rendering import render
    title = designer.normalize({"settings": {"rows": [{"id": "r1"}]}, "blocks": [
        {"id": "t", "type": "title", "row": "r1", "col": 0, "props": {"show_company": True}}]})
    html = designer.compile_design(title)
    plain = lambda h, v: re.sub(r"<[^>]+>", "", render(h, v)).strip()  # noqa: E731
    assert plain(html, {"company": "VKNOWTECH AI"}) == "VKNOWTECH AI"  # found live: "| VKNOWTECH AI"
    assert plain(html, {"department": "Sales", "company": "Co"}) == "Sales | Co"
    assert plain(html, {"job_title": "Trainer", "department": "Sales", "company": "Co"}) == "Trainer | Sales | Co"
    for kind in ("minimal-elegant", "creative-studio", "sales-marketing"):
        out = render(freeform.compile_design(freeform.premium(kind)), {"name": "A", "company": "VKNOWTECH AI"})
        assert ", VKNOWTECH AI" not in out and "· VKNOWTECH AI" not in out, kind


def test_logo_versions_fall_back_to_the_main_logo_and_never_stretch(client):
    from app.rendering import check_template, render
    design = designer.normalize({"settings": {"rows": [{"id": "r1"}]}, "blocks": [
        {"id": "l", "type": "logo", "row": "r1", "col": 0, "props": {"variant": "icon", "width": 48}}]})
    html = designer.compile_design(design)
    assert not check_template(html)
    main = {"logo_url": "https://cdn.example/logo.png", "website": "https://x.example"}
    uses_main = render(html, main)
    assert 'src="https://cdn.example/logo.png"' in uses_main and "height:auto" in uses_main and 'width="48"' in uses_main
    icon = render(html, {**main, "logo_icon": "https://cdn.example/icon.png"})
    assert 'src="https://cdn.example/icon.png"' in icon and "logo.png" not in icon
    assert render(html, {}).strip() == "" or "<img" not in render(html, {})  # no logo at all: nothing shown
    brand = client.get("/api/brand", headers=ADMIN).json()
    body = {k: brand[k] for k in brand if k not in ("fonts", "updated_by", "updated_at")}
    assert client.put("/api/brand", headers=ADMIN, json={**body, "logo_variants": {"huge": "https://a.example/x.png"}}).status_code == 422
    try:
        ok = client.put("/api/brand", headers=ADMIN, json={**body, "logo_variants": {"dark": "https://cdn.example/dark.png"}})
        assert ok.status_code == 200 and ok.json()["logo_variants"] == {"dark": "https://cdn.example/dark.png"}
    finally:
        client.put("/api/brand", headers=ADMIN, json={**body, "logo_variants": {}})


def test_official_icons_use_the_uploaded_file_unaltered_in_a_frame(client):
    """Official icons: uploaded per network (colour/black/white), shown in a frame at 3x, linked, with alt text."""
    import base64, io, re
    from PIL import Image, ImageDraw
    src = Image.new("RGBA", (120, 120), (0, 0, 0, 0))
    ImageDraw.Draw(src).rectangle((20, 20, 100, 100), fill=(10, 102, 194, 255))
    buf = io.BytesIO(); src.save(buf, "PNG")
    up = client.post("/api/assets", headers=ADMIN, json={"filename": "official.png", "data_base64": base64.b64encode(buf.getvalue()).decode()})
    assert up.status_code == 200, up.text
    brand = client.get("/api/brand", headers=ADMIN).json()
    body = {k: v for k, v in brand.items() if k not in ("updated_by", "updated_at", "fonts")}
    body["icon_images"] = {"linkedin": up.json()["url"]}
    assert client.put("/api/brand", headers=ADMIN, json=body).status_code == 200
    bad = {**body, "icon_images": {"linkedin_purple": up.json()["url"]}}
    assert client.put("/api/brand", headers=ADMIN, json=bad).status_code == 422
    try:
        # The uploaded file, in a circle tile, drawn at 3x.
        r = client.get("/icons/o/linkedin/colour/circle/eef1f5/24.png")
        img = Image.open(io.BytesIO(r.content)).convert("RGBA")
        assert r.status_code == 200 and img.size == (72, 72)
        assert img.getpixel((36, 36))[:3] == (10, 102, 194)  # the icon's own colour, unchanged
        assert img.getpixel((10, 36))[:3] == (0xee, 0xf1, 0xf5)  # the tile
        # Only the colour icon is uploaded: a black or white request (dark tiles, bands) uses it too.
        dark = Image.open(io.BytesIO(client.get("/icons/o/linkedin/white/rounded/1f2933/24.png").content)).convert("RGBA")
        assert dark.getpixel((36, 36))[:3] == (10, 102, 194)
        # A platform with no upload: SignGuard's letter mark (still a valid image).
        assert client.get("/icons/o/youtube/colour/none/eef1f5/24.png").status_code == 200
        assert client.get("/icons/o/linkedin/purple/none/eef1f5/24.png").status_code == 404
        design = {"mode": "blocks", "blocks": [{"type": "social", "props": {
            "style": "official", "networks": ["linkedin", "youtube"], "frame": "square", "tile": "#1f2933", "px": 24}}]}
        html = client.post("/api/designer/compile", headers=ADMIN, json={"design": design}).json()["html"]
        assert "/icons/o/linkedin/white/square/1f2933/24.png" in html  # dark tile: the white version
        assert 'width="24" height="24"' in html and 'alt="{{company}} on LinkedIn"' in html
        from app import rendering
        rendered = rendering.render(html, {"linkedin_url": "https://www.linkedin.com/company/example/", "youtube_url": "",
                                           "company": "Contoso", "icon_v": "abc12345"})
        assert re.search(r'href="https://www\.linkedin\.com/company/example/"[^>]*><img src="[^"]+/icons/o/linkedin/white/square/1f2933/24\.png\?v=abc12345"', rendered)
        assert 'alt="Contoso on LinkedIn"' in rendered and "youtube" not in rendered  # no YouTube link: no icon
    finally:
        client.put("/api/brand", headers=ADMIN, json={**body, "icon_images": brand.get("icon_images", {})})


def test_gallery_designs_have_categories_and_premium_designs_use_official_icons(client):
    starters = client.get("/api/designer/starters", headers=ADMIN).json()
    assert all(s.get("category") for s in starters)
    premium = [s for s in starters if s["group"] == "Freeform designs" and s["category"] != "Blank canvas"]
    assert len(premium) == 28 and {"Executive", "Corporate", "Minimal", "Creative", "Technology"} <= {s["category"] for s in premium}
    for s in premium:
        socials = [n for n in s["design"]["nodes"] if n["type"] == "social"]
        assert all(n["props"]["style"] == "official" for n in socials), s["id"]
        if socials:
            html = client.post("/api/designer/compile", headers=ADMIN, json={"design": s["design"]}).json()["html"]
            assert "/icons/o/" in html and 'alt="{{company}} on ' in html, s["id"]


def test_gallery_comes_with_previews_in_one_request(client):
    """Found live: the gallery sent ~90 requests at once; one 502 left "Create and open" greyed out."""
    items = client.get("/api/designer/starters?preview=true", headers=ADMIN).json()
    assert items and all("html" in s and "preview" in s for s in items)
    assert sum(1 for s in items if s["preview"]) >= len(items) - 1
    assert all("{{" not in s["preview"] for s in items if s["preview"])
    plain = client.get("/api/designer/starters", headers=ADMIN).json()
    assert "preview" not in plain[0]


def test_premium_logos_are_readable_and_layouts_stay_intact(client):
    """WiseStamp's guidance: logos about 150-200 px wide. Logos grow only where the layout still works in email."""
    from app import freeform
    for kind in freeform.PREMIUM:
        d = freeform.premium(kind, {"primary_color": "#1d4ed8"})
        assert not freeform.problems(d), kind
        for logo in (x for x in d["nodes"] if x["type"] == "logo" and x["w"] >= 90):
            assert logo["x"] >= 0 and logo["x"] + logo["w"] <= d["settings"]["width"], kind
    big = [k for k in freeform.PREMIUM for x in freeform.premium(k)["nodes"] if x["type"] == "logo" and x["w"] >= 150]
    assert len(big) >= 18
    for kind in ("inline-social", "logo-above", "schedule-call", "headshot-logo"):
        assert kind in freeform.BEST and freeform.CATEGORIES[kind] and kind in freeform.ICON_LOOKS
