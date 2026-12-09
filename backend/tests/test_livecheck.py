"""Live signature check: pictures opened, links requested, icon sizes, spacing and the person's details."""
import io

from PIL import Image

from app import livecheck
from conftest import ADMIN, SARA


def _png(w, h, mode="RGB", color="#0b5cab") -> bytes:
    buf = io.BytesIO()
    Image.new(mode, (w, h), color).save(buf, "PNG")
    return buf.getvalue()


def _dark_transparent() -> bytes:
    im = Image.new("RGBA", (100, 40), (0, 0, 0, 0))
    for x in range(20, 80):
        for y in range(10, 30):
            im.putpixel((x, y), (10, 10, 10, 255))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


PERSON = {"name": "Sara Khan", "job_title": "", "phone": "12ab", "mobile": "+91 98450 12345", "email": "sara@contoso.com"}
ASSETS = {"a" * 32: _png(100, 50), "b" * 32: _png(60, 60), "c" * 32: _dark_transparent()}


def fake_fetch(url, want_body):
    if "dead" in url:
        return 404, b"", "text/html"
    if url.endswith("big.jpg"):
        buf = io.BytesIO()
        Image.effect_noise((900, 900), 120).convert("RGB").save(buf, "JPEG", quality=100)
        return 200, buf.getvalue(), "image/jpeg"
    return 200, b"", "text/html"


SIG = f"""<table style="max-width:560px;"><tr><td>
<img src="https://sg.example/img/{'a' * 32}.png" width="120" height="120" alt="logo">
<img src="https://sg.example/img/{'b' * 32}.png" width="120" alt="photo">
<img src="https://sg.example/img/{'d' * 32}.png" width="40" alt="gone">
<img src="https://sg.example/img/{'c' * 32}.png" width="50" alt="dark logo">
<img src="https://cdn.example/big.jpg" width="100" alt="banner">
<img src="https://cdn.example/dead.png" width="100">
<img src="https://sg.example/icons/linkedin/0b5cab/20.png" width="20" height="20" alt="in">
<img src="https://sg.example/icons/twitter/0b5cab/24.png" width="24" height="24" alt="x">
<a href="https://contoso.com/dead-page">Website</a> <a href="https://contoso.com">click here</a>
<a href="mailto:not-an-email">mail</a> <a href="tel:123">call</a>
</td></tr><tr><td style="height:40px;font-size:1px;line-height:1px;">&nbsp;</td></tr>
<tr><td style="height:30px;font-size:1px;line-height:1px;">&nbsp;</td></tr></table>"""


def test_live_check_finds_each_real_problem():
    r = livecheck.check(SIG, PERSON, own_image=ASSETS.get, fetch=fake_fetch, brand_domain="contoso.com")
    msgs = [(i["check"], i["message"], i["where"]) for i in r["issues"]]
    text = " | ".join(m for _, m, _ in msgs)
    assert "stretched: shown 120x120 px but the file is 100x50" in text
    assert "blurry: the file is 60 px wide but shown at 120" in text
    assert "missing from SignGuard" in text
    assert "disappears in dark mode" in text
    assert "heavy" in text
    assert "broken (the server answered 404)" in text
    assert "without alt text" in text
    assert "different sizes (20 px, 24 px)" in text
    assert "Broken link (the site answered 404)" in text and "dead-page" in " ".join(w for *_, w in msgs)
    assert "invalid address" in text and "too few digits" in text and '"click here"' in text
    assert "70 px of empty spacing" in text
    assert "No job title" in text and "phone number looks wrong" in text
    assert r["issues"][0]["severity"] == "critical" and r["summary"]["critical"] >= 4


def test_live_check_of_a_clean_signature_is_quiet():
    clean = (f'<table style="max-width:560px;"><tr><td><img src="https://sg.example/img/{"a" * 32}.png" width="100" alt="logo">'
             '<a href="https://contoso.com">contoso.com</a> <a href="mailto:sara@contoso.com">sara@contoso.com</a></td></tr></table>')
    person = {**PERSON, "job_title": "Sales", "phone": "+91 80 4000 1001"}
    r = livecheck.check(clean, person, own_image=lambda _id: _png(400, 200), fetch=fake_fetch, brand_domain="contoso.com")
    assert r["issues"] == [] and r["checked"] == {"images": 1, "links": 1}


def test_live_check_endpoint(client, monkeypatch):
    from app.routers import quality as q
    monkeypatch.setattr(q, "FETCH", fake_fetch)
    t = {x["name"]: x for x in client.get("/api/templates", headers=ADMIN).json()}["Full external"]
    r = client.post("/api/quality/live", headers=ADMIN, json={"template_id": t["id"], "employee_email": "sara.khan@contoso.com"})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["person"] == "sara.khan@contoso.com" and "issues" in out and set(out["summary"]) == {"critical", "warning", "info"}
    assert client.post("/api/quality/live", headers=SARA, json={"template_id": t["id"], "employee_email": "x@y.z"}).status_code == 403
