"""Premium template library, import (cleaning, pictures, placeholders, duplicates), export (HTML, Outlook .htm,
plain text, JSON, bulk), and design protection enforced by the server."""
import base64
import io
import json
import zipfile

from PIL import Image

from app import designer, sigio
from conftest import ADMIN, ARJUN, PRIYA, SARA


def _templates(client):
    return {t["name"]: t for t in client.get("/api/templates", headers=ADMIN).json()}


def _role(client, headers):
    return client.get("/api/me", headers=headers).json().get("role")


def _png(w=40, h=20) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), "#0b5cab").save(buf, "PNG")
    return buf.getvalue()


# ---------------------------------------------------------------- premium library

def test_premium_library_has_24_distinct_email_safe_designs():
    from app.rendering import check_template
    seen = set()
    for key, name, group, _ in designer.PREMIUM:
        html = designer.compile_design(designer.starter(key, {"primary_color": "#0b5cab"}))
        assert not check_template(html), (key, check_template(html))
        assert "{{name}}" in html and "{{email}}" in html, key
        assert html not in seen, f"{key} duplicates another design"
        seen.add(html)
    assert len(designer.PREMIUM) >= 20
    assert {g for _, _, g, _ in designer.PREMIUM} >= {"Executive", "Corporate", "Minimal", "Modern", "Creative", "Department"}


def test_picture_columns_shrink_to_their_content():
    html = designer.compile_design(designer.starter("dept-sales", {}))
    assert 'width="1" style="padding:0 16px 0 0px;width:1px;white-space:nowrap;' in html


def test_gallery_lists_premium_first_and_keeps_earlier_designs(client):
    items = client.get("/api/designer/starters", headers=ADMIN).json()
    groups = [i["group"] for i in items]
    assert groups[0] == "Premium" and groups.count("Premium") == len(designer.PREMIUM)
    assert "Freeform designs" in groups and "Earlier designs" in groups


def test_freeform_drops_the_height_of_an_empty_verification_box():
    from app import freeform
    from app.rendering import render
    html = freeform.compile_design(freeform.starter("executive-card", {}))
    without = render(html, {"name": "A", "email": "a@b.c"})
    with_code = render(html, {"name": "A", "email": "a@b.c", "verification_code": "SG-1"})
    assert without.count("height:") < with_code.count("height:")


# ---------------------------------------------------------------- cleaning

DIRTY = """<html><head><style>.MsoNormal{color:red}</style><script>alert(1)</script></head><body>
<!--[if gte mso 9]><xml>junk</xml><![endif]-->
<table class="MsoTable" onclick="steal()"><tr><td style="mso-line-height-rule:exactly;color:#123456;position:absolute">
<p class=MsoNormal>Sara Khan<o:p></o:p></p>
<a href="javascript:alert(1)">bad</a> <a href="https://contoso.com" onmouseover="x()">good</a>
<img src="file:///C:/Users/x/logo.png"><img src="https://cdn.contoso.com/logo.png">
<iframe src="https://evil"></iframe><form><input name=a></form>
<span style="background:url(https://evil/track.gif)">x</span>
</td></tr></table></body></html>"""


def test_cleaning_removes_everything_unsafe_and_says_what():
    html, removed, warnings = sigio.clean(DIRTY)
    low = html.lower()
    for bad in ("<script", "<style", "onclick", "onmouseover", "javascript:", "<iframe", "<form", "<input", "mso-",
                "position:absolute", "url(", "class=", "<o:p", "file:///", "junk", "<xml"):
        assert bad not in low, bad
    assert 'href="https://contoso.com"' in html and 'src="https://cdn.contoso.com/logo.png"' in html
    assert "color:#123456" in html and "Sara Khan" in html
    joined = " ".join(removed)
    assert "event handlers" in joined and "<script>" in joined and "pictures pointing to files" in joined
    assert any("alt text" in w for w in warnings)


def test_plain_text_and_outlook_files():
    html = '<table><tr><td><b>Sara Khan</b><br>Sales</td></tr><tr><td><a href="https://contoso.com">contoso.com</a> &amp; <a href="mailto:s@c.com">Email</a></td></tr></table>'
    text = sigio.plain_text(html)
    assert text.splitlines()[0] == "Sara Khan" and "contoso.com & Email" in text
    z = zipfile.ZipFile(io.BytesIO(sigio.outlook_zip([("Sales: Sara/Khan", html)])))
    names = z.namelist()
    assert names == ["Sales SaraKhan.htm", "Sales SaraKhan.txt"]
    assert "charset=utf-8" in z.read(names[0]).decode()


# ---------------------------------------------------------------- import

def test_import_outlook_zip_stores_pictures_and_adds_placeholders(client):
    page = ('<html><head><meta charset="windows-1252"></head><body><table><tr><td>'
            '<img src="Sara_files/image001.png" width="40"><br><b>Sara Khan</b><br>sara.khan@contoso.com'
            '</td></tr></table></body></html>')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("Signatures/Sara.htm", page)
        z.writestr("Signatures/Sara_files/image001.png", _png())
    body = {"filename": "Signatures.zip", "data_base64": base64.b64encode(buf.getvalue()).decode(),
            "person_email": "sara.khan@contoso.com"}
    r = client.post("/api/templates/import/preview", headers=ADMIN, json=body)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["pictures"] == 1 and "/img/" in out["html"] and "Sara_files" not in out["html"]
    assert {"name", "email"} <= set(out["placeholders"]) and "{{name}}" in out["html"] and "{{email}}" in out["html"]
    assert "Meera Iyer" in out["preview"] and "Sara Khan" not in out["html"]  # placeholders, filled in for whoever previews it
    r = client.post("/api/templates/import", headers=ADMIN, json={**body, "name": "Imported Sara"})
    assert r.status_code == 200, r.text
    assert r.json()["latest"]["status"] == "draft"
    # The same file again is recognised as a duplicate.
    again = client.post("/api/templates/import", headers=ADMIN, json={**body, "name": "Imported Sara 2"})
    assert again.status_code == 409 and "Imported Sara" in again.json()["detail"]


def test_import_pasted_html_and_json_round_trip(client):
    t = _templates(client)["Full external"]
    exported = client.get(f"/api/templates/{t['id']}/export?format=json", headers=ADMIN)
    assert exported.status_code == 200 and exported.headers["content-disposition"].endswith('.signguard.json"')
    data = exported.json()
    assert data["signguard"] == 1 and data["html"] == t["live_html"]
    r = client.post("/api/templates/import/preview", headers=ADMIN,
                    json={"filename": "x.signguard.json", "data_base64": base64.b64encode(exported.content).decode()})
    assert r.status_code == 200 and r.json()["duplicate_of"]["name"] == "Full external"
    pasted = client.post("/api/templates/import/preview", headers=ADMIN,
                         json={"filename": "pasted.html", "text": "<p>{{name}}<br>{{email}}</p><script>x</script>"})
    assert pasted.status_code == 200 and "<script" not in pasted.json()["html"]


def test_import_rejects_junk_and_needs_a_designer_role(client):
    assert client.post("/api/templates/import/preview", headers=ADMIN, json={"filename": "a.zip", "data_base64": base64.b64encode(b"PK\x03\x04nope").decode()}).status_code == 422
    assert client.post("/api/templates/import/preview", headers=ADMIN, json={"filename": "a.html"}).status_code == 422
    assert client.post("/api/templates/import/preview", headers=SARA, json={"filename": "a.html", "text": "<p>x</p>"}).status_code == 403


# ---------------------------------------------------------------- export

def test_export_formats_for_a_person(client):
    t = _templates(client)["Full external"]
    for fmt, ctype, ext in (("html", "text/html", ".html"), ("htm", "text/html", ".htm"), ("txt", "text/plain", ".txt"),
                            ("outlook", "application/zip", ".zip")):
        r = client.get(f"/api/templates/{t['id']}/export?format={fmt}&person=sara.khan@contoso.com", headers=ADMIN)
        assert r.status_code == 200, (fmt, r.text)
        assert r.headers["content-type"].startswith(ctype) and r.headers["content-disposition"].endswith(f'{ext}"')
        if fmt in ("html", "htm", "txt"):
            assert "Sara Khan" in r.text and "{{" not in r.text
    assert client.get(f"/api/templates/{t['id']}/export?format=html", headers=SARA).status_code == 403


def test_bulk_exports(client):
    r = client.get("/api/templates-export.zip", headers=ADMIN)
    z = zipfile.ZipFile(io.BytesIO(r.content))
    assert any(n.endswith(".signguard.json") for n in z.namelist()) and any(n.endswith(".html") for n in z.namelist())
    r = client.post("/api/signatures/export", headers=ADMIN, json={"scope": "all", "recipient": "external"})
    assert r.status_code == 200, r.text
    z = zipfile.ZipFile(io.BytesIO(r.content))
    assert "index.csv" in z.namelist() and any(n.endswith(".htm") for n in z.namelist())
    assert client.post("/api/signatures/export", headers=SARA, json={"scope": "all"}).status_code == 403


def test_employees_download_their_own_signature(client):
    r = client.get("/api/me/signature/export?format=htm", headers=SARA)
    assert r.status_code == 200, r.text
    assert "Sara Khan" in r.text and "{{" not in r.text


def test_all_my_signatures_for_outlook_insert_signature_list(client):
    """Every live signature assigned to the person, filled in, as Outlook files plus install steps."""
    assert client.get("/api/me/signatures/outlook.zip").status_code == 401
    r = client.get("/api/me/signatures/outlook.zip", headers=SARA)
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/zip"
    z = zipfile.ZipFile(io.BytesIO(r.content))
    names = z.namelist()
    assert "HOW TO INSTALL.txt" in names
    steps = z.read("HOW TO INSTALL.txt").decode()
    assert "%APPDATA%\\Microsoft\\Signatures" in steps and "Insert > Signature" in steps and "\r\n" in steps
    htm = [n for n in names if n.endswith(".htm")]
    assert htm and len(htm) == len([n for n in names if n.endswith(".txt") and n != "HOW TO INSTALL.txt"])
    # One file per assigned signature (colleague and outside ones), named after the signature.
    mine = client.post("/api/addin/signatures", headers=SARA, json={"recipients": []}).json()["signatures"]
    assert {"internal", "external"} <= {a for s in mine for a in s["audiences"]}  # Sara has both kinds
    assert {f"{sigio.safe_filename(s['name'])}.htm" for s in mine} == set(htm)
    # Each file is its own signature (the colleague one isn't the outside one under another name).
    assert len({z.read(n) for n in htm}) == len(htm)
    for n in htm:
        body = z.read(n).decode("utf-8", "replace")
        assert "Sara Khan" in body and "{{" not in body
    events = client.get("/api/audit?action=signature.exported_all_own", headers=ADMIN).json()
    assert events and events[0]["actor"] == "sara.khan@contoso.com"


# ---------------------------------------------------------------- protection

def test_protection_rules():
    approved = designer.normalize(designer.starter("exec-classic", {}))
    edit = json.loads(json.dumps(approved))
    assert sigio.protection_problems(approved, edit) == []
    logo = next(b for b in edit["blocks"] if b["type"] == "logo")
    logo["props"]["width"] = 300
    assert any("logo" in p for p in sigio.protection_problems(approved, edit))
    edit = json.loads(json.dumps(approved))
    edit["settings"]["accent"] = "#ff0000"
    assert any("brand colour" in p for p in sigio.protection_problems(approved, edit))
    edit = json.loads(json.dumps(approved))
    name = next(b for b in edit["blocks"] if b["type"] == "name")
    name["props"]["size"] = 24  # not locked: fine
    assert sigio.protection_problems(approved, edit) == []
    approved2 = json.loads(json.dumps(approved))
    next(b for b in approved2["blocks"] if b["type"] == "name")["props"]["locked"] = True
    assert any("locked" in p for p in sigio.protection_problems(approved2, edit))
    assert sigio.protection_problems(approved, None)  # can't swap a design for raw HTML


def _approve_new(client, name: str) -> dict:
    design = designer.normalize(designer.starter("exec-classic", {}))
    html = designer.compile_design(design)
    client.put("/api/settings/approval", headers=ADMIN, json={"mode": "one_admin"})
    try:
        t = client.post("/api/templates", headers=ADMIN, json={"name": name, "html": html, "design": design}).json()
        assert client.post(f"/api/templates/{t['id']}/submit", headers=ADMIN).status_code == 200
        d = client.post(f"/api/templates/{t['id']}/decide", headers=ADMIN, json={"decision": "approve"})
        assert d.status_code == 200, d.text
    finally:
        client.put("/api/settings/approval", headers=ADMIN, json={"mode": "two_admins"})
    return {**t, "design": design}


def test_server_blocks_protected_changes_from_non_admins_and_resets(client):
    t = _approve_new(client, "Protected exec")
    designer_user = ARJUN  # dept_admin (Finance) in the sample directory
    edit = json.loads(json.dumps(t["design"]))
    next(b for b in edit["blocks"] if b["type"] == "logo")["props"]["width"] = 200
    r = client.put(f"/api/templates/{t['id']}", headers=designer_user, json={"html": designer.compile_design(edit), "design": edit})
    assert r.status_code == 403 and "logo" in r.json()["detail"]
    # An allowed change (the name's size) goes through for the same person.
    ok = json.loads(json.dumps(t["design"]))
    next(b for b in ok["blocks"] if b["type"] == "name")["props"]["size"] = 22
    r = client.put(f"/api/templates/{t['id']}", headers=designer_user, json={"html": designer.compile_design(ok), "design": ok})
    assert r.status_code == 200, r.text
    # The admin may change protected elements.
    r = client.put(f"/api/templates/{t['id']}", headers=ADMIN, json={"html": designer.compile_design(edit), "design": edit})
    assert r.status_code == 200, r.text
    p = client.get(f"/api/templates/{t['id']}/protection", headers=designer_user).json()
    assert p["has_approved"] and not p["can_change"] and p["protected_ids"]
    # Reset to the approved design.
    r = client.post(f"/api/templates/{t['id']}/reset", headers=ADMIN)
    assert r.status_code == 200, r.text
    assert r.json()["latest"]["html"] == r.json()["live_html"]


def test_outlook_picker_favourites_are_listed_first(client):
    body = {"recipients": ["someone@example.com"], "message_type": "new"}
    before = client.post("/api/addin/signatures", headers=SARA, json=body).json()["signatures"]
    assert before and all("favourite" in s for s in before)
    pick = before[-1]["id"]
    r = client.put("/api/addin/favourite", headers=SARA, json={"template_id": pick, "favourite": True})
    assert r.status_code == 200 and r.json()["favourites"][0] == pick
    after = client.post("/api/addin/signatures", headers=SARA, json=body).json()["signatures"]
    starred = [s for s in after if s["favourite"]]
    assert [s["id"] for s in starred] == [pick]
    first_not_in_use = next(s for s in after if not s["in_use"])
    assert first_not_in_use["id"] == pick or starred[0]["in_use"]
    assert client.put("/api/addin/favourite", headers=SARA, json={"template_id": 999999}).status_code == 422
    client.put("/api/addin/favourite", headers=SARA, json={"template_id": pick, "favourite": False})
