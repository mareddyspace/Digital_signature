"""Reusable blocks: saved from a selection, checked like a signature, shared, deleted by owner or admin."""
from conftest import ADMIN, ARJUN, LENA, SARA

CARD = [
    {"id": "a", "type": "shape", "x": 40, "y": 30, "w": 300, "h": 90, "props": {"shape": "rect", "background": "#eef2f7"}},
    {"id": "b", "type": "name", "x": 52, "y": 40, "w": 260, "h": 26, "props": {}},
    {"id": "c", "type": "group", "x": 52, "y": 70, "w": 200, "h": 40, "children": [
        {"id": "d", "type": "title", "x": 0, "y": 0, "w": 200, "h": 22, "props": {}}]},
]


def test_save_list_and_delete_a_block(client):
    r = client.post("/api/blocks", headers=ARJUN, json={"name": "Contact card", "nodes": CARD})
    assert r.status_code == 200, r.text
    b = r.json()
    try:
        # Moved to start at 0,0, sized to what it holds, children kept.
        assert (b["w"], b["h"]) == (300, 90)
        assert {(n["id"], n["x"], n["y"]) for n in b["nodes"]} == {("a", 0, 0), ("b", 12, 10), ("c", 12, 40)}
        assert b["nodes"][2]["children"][0]["type"] == "title"
        assert any(x["id"] == b["id"] for x in client.get("/api/blocks", headers=LENA).json())
        assert client.get("/api/blocks", headers=SARA).status_code == 403
        # Only whoever saved it, or an admin, deletes it.
        assert client.delete(f"/api/blocks/{b['id']}", headers=LENA).status_code == 403
        assert client.delete(f"/api/blocks/{b['id']}", headers=ARJUN).json()["ok"]
        assert client.delete(f"/api/blocks/{b['id']}", headers=ADMIN).status_code == 404
    finally:
        client.delete(f"/api/blocks/{b['id']}", headers=ADMIN)


def test_blocks_are_checked_like_signatures(client):
    assert client.post("/api/blocks", headers=SARA, json={"name": "x", "nodes": CARD}).status_code == 403
    assert client.post("/api/blocks", headers=LENA, json={"name": "x", "nodes": CARD}).status_code == 403
    bad = client.post("/api/blocks", headers=ADMIN, json={"name": "x", "nodes": [{"type": "script"}]})
    assert bad.status_code == 422 and "unknown type" in bad.text
    assert client.post("/api/blocks", headers=ADMIN, json={"name": "x", "nodes": []}).status_code == 422
    assert client.post("/api/blocks", headers=ADMIN, json={"name": "", "nodes": CARD}).status_code == 422
    many = [{"id": f"t{i}", "type": "text", "x": 0, "y": i * 20, "w": 100, "h": 20, "props": {"text": "x"}} for i in range(41)]
    assert client.post("/api/blocks", headers=ADMIN, json={"name": "x", "nodes": many}).status_code == 422
