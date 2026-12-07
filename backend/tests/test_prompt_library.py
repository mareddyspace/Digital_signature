"""Prompt library: business purposes and custom prompts, prompt history and favourites, starred templates,
choosing another signature, and the content check that blocks inserting an unfinished message."""
from conftest import ADMIN, PRIYA, SARA

BASE = "/api/occasions"


def test_catalogue_groups_purposes_into_categories(client):
    cat = client.get(f"{BASE}/catalogue", headers=SARA).json()
    grouped = [k for keys in cat["categories"].values() for k in keys]
    assert sorted(grouped) == sorted(cat["occasions"]) and len(grouped) == len(set(grouped))
    assert {"meeting_follow_up", "business_introduction", "marketing", "professional", "custom"} <= set(cat["occasions"])
    assert "meeting_follow_up" in cat["to_someone"] and cat["favourite_templates"] == []


def test_business_purpose_wording_leaves_gaps_for_the_sender(client):
    r = client.post(f"{BASE}/generate", headers=SARA, json={"occasion": "meeting_follow_up", "tone": "formal"}).json()
    assert r["engine"] == "built-in" and len(r["variants"]) == 3 and r["run_id"]
    first = r["variants"][0]
    assert first["message"].startswith("Dear {{honoree_first_name}},") and "[add" in first["message"]


def test_custom_prompt_needs_a_prompt_and_says_when_ai_is_missing(client):
    r = client.post(f"{BASE}/generate", headers=SARA, json={"occasion": "custom"})
    assert r.status_code == 422
    r = client.post(f"{BASE}/generate", headers=SARA, json={"occasion": "custom", "prompt": "Thank our vendor for a fast delivery"})
    assert r.status_code == 200
    body = r.json()
    assert body["engine"] == "built-in" and "ANTHROPIC_API_KEY" in body["notice"]
    for bad in ({"occasion": "party"}, {"occasion": "birthday", "language": "Klingon"},
                {"occasion": "custom", "prompt": "x" * 1001}):
        assert client.post(f"{BASE}/generate", headers=SARA, json=bad).status_code == 422, bad


def test_history_is_private_and_favourites_are_kept(client):
    run = client.post(f"{BASE}/generate", headers=SARA, json={"occasion": "birthday", "notes": "loves cricket"}).json()["run_id"]
    mine = client.get(f"{BASE}/history", headers=SARA).json()
    assert mine[0]["id"] == run and mine[0]["notes"] == "loves cricket" and len(mine[0]["variants"]) == 3
    # Nobody else sees, stars or deletes it.
    assert all(x["id"] != run for x in client.get(f"{BASE}/history", headers=PRIYA).json())
    assert client.put(f"{BASE}/history/{run}/favourite", headers=PRIYA, json={"favourite": True}).status_code == 404
    assert client.delete(f"{BASE}/history/{run}", headers=ADMIN).status_code == 404
    assert client.put(f"{BASE}/history/{run}/favourite", headers=SARA, json={"favourite": True}).json()["favourite"] is True
    assert [x["id"] for x in client.get(f"{BASE}/history?favourites=true", headers=SARA).json()] == [run]
    # Old runs beyond 50 are dropped, starred ones stay.
    for _ in range(51):
        client.post(f"{BASE}/generate", headers=SARA, json={"occasion": "congratulations", "count": 1})
    ids = [x["id"] for x in client.get(f"{BASE}/history", headers=SARA).json()]
    assert run in ids and len(ids) <= 50
    assert client.delete(f"{BASE}/history/{run}", headers=SARA).json()["ok"]
    assert run not in [x["id"] for x in client.get(f"{BASE}/history", headers=SARA).json()]


def _approved_template(client, **fields):
    body = {"name": "Prompt library test", "occasion": "professional", "tone": "formal",
            "subject": "Update for {{honoree_first_name}}", "message": "Dear {{honoree_first_name}},\n\nHere's the update.\n\nBest,", **fields}
    t = client.post(f"{BASE}/templates", headers=ADMIN, json=body).json()
    client.put("/api/settings/approval", headers=ADMIN, json={"mode": "one_admin"})
    client.post(f"{BASE}/templates/{t['id']}/submit", headers=ADMIN)
    r = client.post(f"{BASE}/templates/{t['id']}/decide", headers=ADMIN, json={"decision": "approve"})
    client.put("/api/settings/approval", headers=ADMIN, json={"mode": "two_admins"})
    assert r.status_code == 200, r.text
    return r.json()


def test_star_a_template_you_can_use(client):
    t = _approved_template(client)
    try:
        assert client.put(f"{BASE}/templates/{t['id']}/favourite", headers=SARA, json={"favourite": True}).status_code == 200
        assert client.get(f"{BASE}/catalogue", headers=SARA).json()["favourite_templates"] == [t["id"]]
        assert client.get(f"{BASE}/catalogue", headers=PRIYA).json()["favourite_templates"] == []
        assert client.put(f"{BASE}/templates/999999/favourite", headers=SARA, json={"favourite": True}).status_code == 404
        client.put(f"{BASE}/templates/{t['id']}/favourite", headers=SARA, json={"favourite": False})
        assert client.get(f"{BASE}/catalogue", headers=SARA).json()["favourite_templates"] == []
        client.put(f"{BASE}/templates/{t['id']}/favourite", headers=SARA, json={"favourite": True})
    finally:
        # Deleting the template removes the stars too.
        assert client.delete(f"{BASE}/templates/{t['id']}", headers=ADMIN).status_code == 200
    assert client.get(f"{BASE}/catalogue", headers=SARA).json()["favourite_templates"] == []


def test_compose_blocks_an_unfinished_message(client):
    base = {"occasion": "meeting_follow_up", "recipients": ["meera.iyer@contoso.com"]}
    r = client.post(f"{BASE}/compose", headers=SARA, json={**base, "subject": "Next steps",
                    "message": "Hi {{honoree_first_name}},\n\nAs agreed, [add the agreed next steps].\n\nBest,"}).json()
    assert r["ready"] is False
    assert any("honoree first name" in b for b in r["blocking"]) and any("[add the agreed next steps]" in b for b in r["blocking"])
    r = client.post(f"{BASE}/compose", headers=SARA, json={**base, "honoree_name": "Meera Iyer", "subject": "Next steps",
                    "message": "Hi {{honoree_first_name}},\n\nAs agreed, I'll send the plan on Friday.\n\nBest,"}).json()
    assert r["ready"] is True and r["blocking"] == [] and r["subject"] == "Next steps"
    assert r["message"].startswith("Hi Meera,") and r["signature_html"]
    assert client.post(f"{BASE}/compose", headers=SARA, json={**base, "subject": "", "message": "x"}).json()["ready"] is False


def test_compose_can_switch_to_an_allowed_signature_only(client):
    templates = {t["name"]: t for t in client.get("/api/templates", headers=ADMIN).json()}
    full, short = templates["Full external"]["id"], templates["Short internal"]["id"]
    base = {"occasion": "professional", "recipients": ["meera.iyer@contoso.com"], "honoree_name": "Meera",
            "subject": "Hello", "message": "Hi {{honoree_first_name}},\n\nThanks.\n\nBest,"}
    usual = client.post(f"{BASE}/compose", headers=SARA, json=base).json()
    assert usual["signature_template"] == "Short internal" and usual["choices"] == []
    not_allowed = client.post(f"{BASE}/compose", headers=SARA, json={**base, "choice": full}).json()
    assert not_allowed["signature_template"] == "Short internal"
    try:
        client.put("/api/settings/outlook-choices", headers=ADMIN, json={"internal": [short, full]})
        picked = client.post(f"{BASE}/compose", headers=SARA, json={**base, "choice": full}).json()
        assert picked["signature_template"] == "Full external" and {c["id"] for c in picked["choices"]} == {short, full}
        assert picked["recipient_type"] == "internal"
    finally:
        client.put("/api/settings/outlook-choices", headers=ADMIN, json={})


def test_using_your_own_words_is_recorded_against_the_prompt(client):
    run = client.post(f"{BASE}/generate", headers=SARA, json={"occasion": "professional"}).json()["run_id"]
    assert client.post(f"{BASE}/used", headers=SARA, json={"run_id": run}).json()["ok"]
    assert client.post(f"{BASE}/used", headers=PRIYA, json={"run_id": run}).status_code == 404
    events = client.get("/api/audit?action=prompt.used", headers=ADMIN)
    assert events.status_code == 200 and str(run) in events.text
