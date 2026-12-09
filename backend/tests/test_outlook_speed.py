"""Outlook signature picker and defaults, batch previews, the template list in few queries, Server-Timing,
empty banner slots collapsing, and pictures served at the size they're shown."""
import base64
import io
import re

from PIL import Image

from app.rendering import place_extras, sized_images
from conftest import ADMIN, SARA


def _templates(client):
    return {t["name"]: t for t in client.get("/api/templates", headers=ADMIN).json()}


def test_every_api_response_reports_server_and_database_time(client):
    r = client.get("/api/templates", headers=ADMIN)
    m = re.search(r'app;dur=([\d.]+), db;dur=([\d.]+);desc="(\d+) queries"', r.headers["server-timing"])
    assert m, r.headers.get("server-timing")
    # The list loads every signature's versions, designs and seals at once: a handful of queries, not several per signature.
    assert int(m.group(3)) <= 12, m.group(0)
    assert "server-timing" not in client.get("/").headers


def test_template_list_keeps_its_shape(client):
    t = _templates(client)["Full external"]
    assert {"id", "name", "description", "live_version", "live_html", "latest", "integrity"} <= set(t)
    assert t["live_html"] and t["latest"]["html"] and t["integrity"] in (True, None)


def test_batch_previews_match_single_previews(client):
    ts = _templates(client)
    ids = [ts["Full external"]["id"], ts["Short internal"]["id"]]
    r = client.post("/api/templates/previews", headers=ADMIN, json={"employee_email": "sara.khan@contoso.com", "template_ids": ids})
    assert r.status_code == 200, r.text
    batch = r.json()["previews"]
    single = client.post("/api/templates/preview", headers=ADMIN, json={"html": ts["Full external"]["live_html"],
                                                                         "employee_email": "sara.khan@contoso.com", "with_extras": False}).json()["html"]
    assert batch[str(ids[0])] == single and "Sara Khan" in batch[str(ids[1])]
    assert client.post("/api/templates/previews", headers=SARA, json={"employee_email": "x@contoso.com", "template_ids": ids}).status_code == 403


def test_empty_banner_slot_leaves_no_gap():
    slot = ('<td valign="top" height="64" style="height:64px;"><table cellpadding="0" cellspacing="0" border="0" width="560" '
            'style="width:560px;"><tr><td><!--sg:banner--></td></tr></table></td>')
    assert 'height="64"' not in place_extras(slot)
    assert 'height="64"' in place_extras(slot, banner_html="<p>Banner</p>") and "<p>Banner</p>" in place_extras(slot, "<p>Banner</p>")


def test_signature_pictures_are_asked_for_at_twice_their_shown_width(client):
    tag = '<img src="https://x/img/0123456789abcdef0123456789abcdef.png" width="128" alt="Logo">'
    assert "?w=256" in sized_images(tag)
    assert sized_images('<img src="https://x/icons/a.png" width="16">') == '<img src="https://x/icons/a.png" width="16">'
    # And the server sends a smaller copy (never bigger, never upscaled).
    buf = io.BytesIO()
    Image.new("RGB", (1200, 400), (40, 120, 210)).save(buf, "PNG")
    a = client.post("/api/assets", headers=ADMIN, json={"filename": "wide.png", "data_base64": base64.b64encode(buf.getvalue()).decode()}).json()
    path = "/" + a["url"].split("/", 3)[3]
    full, small = client.get(path), client.get(path + "?w=256")
    assert small.status_code == 200 and len(small.content) < len(full.content)
    assert Image.open(io.BytesIO(small.content)).size == (256, 85)
    assert client.get(path + "?w=2000").content == full.content  # outside the allowed sizes: the original


def test_outlook_picker_lists_assigned_signatures_and_saves_a_default(client):
    ts = _templates(client)
    full, short = ts["Full external"]["id"], ts["Short internal"]["id"]
    body = {"recipients": ["meera.iyer@contoso.com"], "message_type": "new", "client": "simulator"}
    r = client.post("/api/addin/signatures", headers=SARA, json=body)
    assert r.status_code == 200, r.text
    data = r.json()
    by = {s["id"]: s for s in data["signatures"]}
    assert data["recipient_type"] == "internal" and by[short]["in_use"] and by[short]["fits_this_email"] and by[short]["html"]
    assert by[full]["fits_this_email"] is False and by[full]["html"] == ""  # outside signature: listed, not for this email
    try:
        # A default must be one of your assigned signatures for that kind of email.
        assert client.put("/api/addin/default", headers=SARA, json={"recipient_type": "internal", "template_id": full}).status_code == 422
        client.put("/api/settings/outlook-choices", headers=ADMIN, json={"internal": [short, full]})
        assert client.put("/api/addin/default", headers=SARA, json={"recipient_type": "internal", "template_id": full}).status_code == 200
        sig = client.post("/api/addin/signature", headers=SARA, json=body).json()
        assert sig["template_name"] == "Full external" and "your default" in sig["reason"]
        # Choosing for one email still wins over the default.
        assert client.post("/api/addin/signature", headers=SARA, json={**body, "choice": short}).json()["template_name"] == "Short internal"
        listed = {s["id"]: s for s in client.post("/api/addin/signatures", headers=SARA, json=body).json()["signatures"]}
        assert listed[full]["default_for"] == ["internal"] and listed[full]["in_use"]
    finally:
        client.put("/api/addin/default", headers=SARA, json={"recipient_type": "internal", "template_id": None})
        client.put("/api/settings/outlook-choices", headers=ADMIN, json={})
    assert client.post("/api/addin/signature", headers=SARA, json=body).json()["template_name"] == "Short internal"
