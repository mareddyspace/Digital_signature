"""Quality intelligence: specific fixes, recommendations from approved signatures, version comparison,
and the compliance and health report. All read-only."""
from conftest import ADMIN, ARJUN, SARA


def _design(**text_props):
    return {"mode": "freeform", "settings": {"width": 560, "grid": 8}, "nodes": [
        {"id": "nm", "type": "name", "x": 0, "y": 0, "w": 300, "h": 26, "props": {}},
        {"id": "t1", "type": "text", "x": 0, "y": 30, "w": 300, "h": 20, "props": {"text": "Hello", "color": "#ff00ff", "size": 7, **text_props}},
        {"id": "t2", "type": "text", "x": 0, "y": 56, "w": 300, "h": 20, "props": {"text": "Faint", "color": "#dddddd"}},
        {"id": "im", "type": "image", "x": 0, "y": 80, "w": 120, "h": 40, "props": {"src": "https://cdn.contoso.com/a.png"}},
        {"id": "bt", "type": "button", "x": 0, "y": 130, "w": 150, "h": 36, "props": {"label": "Book", "url": "http://contoso.com/book"}},
        {"id": "ct", "type": "contact", "x": 0, "y": 170, "w": 300, "h": 60, "props": {}},
    ]}


def test_every_issue_says_how_to_fix_it(client):
    r = client.post("/api/compliance/check", headers=ADMIN, json={"html": '<table><tr><td><img src="http://x.com/a.png"></td></tr></table>'}).json()
    assert r["issues"] and all(i["fix"] for i in r["issues"])


def test_specific_fixes_are_suggested_and_applied_without_saving(client):
    brand = client.get("/api/brand", headers=ADMIN).json()
    assert brand["primary_color"], "the sample brand kit has a primary colour"
    r = client.post("/api/quality/fixes", headers=ADMIN, json={"design": _design()})
    assert r.status_code == 200, r.text
    body = r.json()
    by = {f["id"]: f for f in body["fixes"]}
    assert by["t1:color"]["rule"] in ("brand_colors", "accessibility") and by["t1:color"]["before"] == "#ff00ff"
    assert by["t1:size"]["after"] == 9
    assert by["t2:color"]["rule"] == "accessibility"
    assert by["im:alt"]["after"] == "Image"
    assert by["bt:url"]["after"] == "https://contoso.com/book"
    nodes = {n["id"]: n for n in body["design"]["nodes"]}
    assert nodes["t1"]["props"]["size"] == 9 and nodes["bt"]["props"]["url"].startswith("https://")
    assert body["after"]["score"] >= body["before"]["score"]
    # Only the chosen fixes.
    some = client.post("/api/quality/fixes", headers=ADMIN, json={"design": _design(), "only": ["t1:size"]}).json()
    nodes = {n["id"]: n for n in some["design"]["nodes"]}
    assert nodes["t1"]["props"]["size"] == 9 and nodes["bt"]["props"]["url"].startswith("http://")
    assert client.post("/api/quality/fixes", headers=SARA, json={"design": _design()}).status_code == 403
    assert client.post("/api/quality/fixes", headers=ADMIN, json={"design": {"mode": "freeform", "nodes": [{"type": "iframe"}]}}).status_code == 422


def test_recommendations_explain_themselves_and_change_nothing(client):
    before = len(client.get("/api/templates", headers=ADMIN).json())
    r = client.get("/api/recommendations?department=Finance&audience=external", headers=ARJUN)
    assert r.status_code == 200, r.text
    body = r.json()
    items = body["items"]
    assert 1 <= len(items) <= 6 and all(i["reasons"] and i["design"] and "preview" in i for i in items)
    assert [i["score"] for i in items] == sorted((i["score"] for i in items), reverse=True)
    assert body["basis"] in ("approved", "brand_only")
    if body["basis"] == "approved":
        assert body["learned_from"] and any("approved" in x for i in items for x in i["reasons"])
    assert len(client.get("/api/templates", headers=ADMIN).json()) == before
    assert client.get("/api/recommendations", headers=SARA).status_code == 403


def test_compare_two_versions(client):
    d1 = _design()
    d1["nodes"] = d1["nodes"][:1] + d1["nodes"][-1:]  # name and contact
    html1 = client.post("/api/designer/compile", headers=ARJUN, json={"design": d1}).json()["html"]
    t = client.post("/api/templates", headers=ARJUN, json={"name": "Compare test", "html": html1, "design": d1}).json()
    client.post(f"/api/templates/{t['id']}/submit", headers=ARJUN)
    assert client.post(f"/api/templates/{t['id']}/decide", headers=ADMIN, json={"decision": "approve"}).status_code == 200
    d2 = _design()
    d2["nodes"][0]["props"] = {"color": "#2878d0"}
    html2 = client.post("/api/designer/compile", headers=ARJUN, json={"design": d2}).json()["html"]
    assert client.put(f"/api/templates/{t['id']}", headers=ARJUN, json={"html": html2, "design": d2}).status_code == 200
    v = {x["number"]: x["id"] for x in client.get(f"/api/templates/{t['id']}/versions", headers=ARJUN).json()}
    r = client.get(f"/api/templates/{t['id']}/compare?a={v[1]}&b={v[2]}", headers=ARJUN)
    assert r.status_code == 200, r.text
    body = r.json()
    texts = [c["text"] for c in body["changes"]]
    assert sum(c["kind"] == "added" for c in body["changes"]) == 4
    assert any("Name: color" in x for x in texts)
    assert body["a"]["status"] == "live" and body["b"]["status"] == "draft" and body["a"]["preview"] and body["b"]["grade"]
    same = client.get(f"/api/templates/{t['id']}/compare?a={v[1]}&b={v[1]}", headers=ARJUN).json()
    assert same["changes"] == [{"kind": "same", "text": "No differences"}]
    other = next(x for x in client.get("/api/templates", headers=ADMIN).json() if x["id"] != t["id"])
    assert client.get(f"/api/templates/{other['id']}/compare?a={v[1]}&b={v[2]}", headers=ARJUN).status_code == 404
    assert client.get(f"/api/templates/{t['id']}/compare?a={v[1]}&b={v[2]}", headers=SARA).status_code == 403


def test_compliance_and_health_report(client):
    r = client.get("/api/compliance/report", headers=ADMIN)
    assert r.status_code == 200, r.text
    rep = r.json()
    rows, s = rep["rows"], rep["summary"]
    assert rows and s["signatures"] == len(rows) and s["healthy"] + s["attention"] + s["broken"] == len(rows)
    assert all(x["health"] in ("healthy", "attention", "broken") for x in rows)
    assert all(x["problems"] for x in rows if x["health"] != "healthy")
    assert all("not live" in x["problems"] for x in rows if not x["live_version"])
    csv = client.get("/api/compliance/report.csv", headers=ADMIN)
    assert csv.status_code == 200 and csv.text.startswith("Signature,Health,Problems") and "attachment" in csv.headers["content-disposition"]
    assert client.get("/api/compliance/report", headers=SARA).status_code == 403
