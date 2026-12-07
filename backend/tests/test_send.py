"""Sending from SignGuard (Microsoft Graph sendMail). Microsoft is replaced by a fake: nothing leaves the test."""
import httpx
import pytest

from app import mailer
from conftest import ADMIN, PRIYA, SARA

BASE = "/api/occasions"
MSG = {"occasion": "professional", "honoree_name": "Alex Morgan", "subject": "Proposal",
       "message": "Hi {{honoree_first_name}},\n\nThe proposal is attached.\n\nBest,"}


@pytest.fixture()
def graph(monkeypatch):
    """Sending set up, with a fake Microsoft that answers what the test says and records each call."""
    calls, answers = [], []
    monkeypatch.setattr(mailer, "status", lambda: {"configured": True, "missing": [], "permission": "Mail.Send", "help": ""})
    monkeypatch.setattr(mailer, "get_token", lambda: "fake-token")

    def fake(url, token, payload):
        calls.append({"url": url, "payload": payload})
        code, body = answers.pop(0) if answers else (202, None)
        return httpx.Response(code, json=body, headers={"request-id": "req-1"})
    monkeypatch.setattr(mailer, "transport", fake)
    return calls, answers


def test_refuses_clearly_when_sending_is_not_set_up(client):
    r = client.post(f"{BASE}/send", headers=SARA, json={**MSG, "recipients": ["alex@fabrikam.example"]})
    assert r.status_code == 409 and "ENTRA_" in r.text
    assert client.get("/api/mail/status", headers=SARA).json()["configured"] is False


def test_sends_message_and_signature_from_your_own_mailbox(client, graph):
    calls, _ = graph
    r = client.post(f"{BASE}/send", headers=SARA, json={**MSG, "recipients": ["Alex@Fabrikam.example"], "cc": ["meera.iyer@contoso.com"],
                                                        "from_email": "meera.iyer@contoso.com"})
    assert r.status_code == 200, r.text
    sent = r.json()
    assert sent["status"] == "sent" and sent["sender_email"] == "sara.khan@contoso.com" and sent["attempts"] == 1
    assert sent["recipients"] == "alex@fabrikam.example" and sent["cc"] == "meera.iyer@contoso.com"
    assert sent["verification_code"].startswith("SG-") and sent["can_retry"] is False
    (call,) = calls
    assert "/users/" in call["url"] and "meera" not in call["url"]  # never someone else's mailbox
    m = call["payload"]["message"]
    assert m["subject"] == "Proposal" and m["toRecipients"] == [{"emailAddress": {"address": "alex@fabrikam.example"}}]
    body = m["body"]["content"]
    message, signature_part = body.split("<!--/sg:occasion-->")
    assert "Hi Alex," in message and "<table" in signature_part  # the message, then the signature
    mine = client.get("/api/mail/sent", headers=SARA).json()
    assert mine[0]["id"] == sent["id"] and all(x["id"] != sent["id"] for x in client.get("/api/mail/sent", headers=PRIYA).json())
    assert any(x["id"] == sent["id"] for x in client.get("/api/mail/sent?everyone=true", headers=ADMIN).json())


def test_a_refused_email_is_failed_with_the_reason_and_can_be_retried(client, graph):
    calls, answers = graph
    answers.append((403, {"error": {"code": "ErrorAccessDenied", "message": "Access is denied."}}))
    r = client.post(f"{BASE}/send", headers=SARA, json={**MSG, "recipients": ["alex@fabrikam.example"]}).json()
    assert r["status"] == "failed" and "Mail.Send" in r["error"] and r["can_retry"] is True
    assert client.post(f"/api/mail/sent/{r['id']}/retry", headers=PRIYA).status_code == 404
    again = client.post(f"/api/mail/sent/{r['id']}/retry", headers=SARA).json()
    assert again["status"] == "sent" and again["attempts"] == 2 and again["error"] == "" and len(calls) == 2
    assert client.post(f"/api/mail/sent/{r['id']}/retry", headers=SARA).status_code == 409
    events = client.get("/api/audit?action=email.send_failed", headers=ADMIN).json()
    assert any(e["target_id"] == str(r["id"]) for e in events)


def test_nothing_is_sent_until_the_checks_pass(client, graph):
    calls, _ = graph
    unfinished = {**MSG, "message": "Hi {{honoree_first_name}},\n\n[add the details]\n\nBest,", "recipients": ["alex@fabrikam.example"]}
    r = client.post(f"{BASE}/send", headers=SARA, json=unfinished)
    assert r.status_code == 422 and "[add the details]" in r.text
    assert client.post(f"{BASE}/send", headers=SARA, json={**MSG, "recipients": []}).status_code == 422
    assert client.post(f"{BASE}/send", headers=SARA, json={**MSG, "recipients": ["not-an-address"]}).status_code == 422
    assert calls == []
