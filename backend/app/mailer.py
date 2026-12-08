"""Sending email from SignGuard through Microsoft Graph, from the sender's own mailbox.

Uses the same Entra app registration as directory sync (client credentials) and needs the Graph
application permission Mail.Send with admin consent. SignGuard only ever sends as the signed-in person
(the routes pass their own address), never as someone else.

"sent" means Microsoft accepted the message for delivery (HTTP 202). Anything else is "failed" with
Microsoft's reason in plain words, and can be retried; nothing is ever reported as sent that wasn't.
"""
from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any, Callable

import httpx

from .config import settings
from .models import SentEmail, utcnow

log = logging.getLogger("signguard.mailer")
GRAPH = "https://graph.microsoft.com/v1.0"
PERMISSION_HELP = ("Microsoft refused: SignGuard's app registration doesn't have the Mail.Send permission. "
                   "An admin grants it in Entra ID → App registrations → SignGuard → API permissions → "
                   "Add → Microsoft Graph → Application permissions → Mail.Send → Grant admin consent.")


def status() -> dict[str, Any]:
    """Whether SignGuard can try to send, and what's missing if not."""
    missing = [name for name, value in (("ENTRA_TENANT_ID", settings.entra_tenant_id),
                                        ("ENTRA_API_CLIENT_ID", settings.entra_api_client_id),
                                        ("ENTRA_API_CLIENT_SECRET", settings.entra_api_client_secret)) if not value]
    return {"configured": not missing, "missing": missing, "permission": "Mail.Send (Microsoft Graph, application)",
            "help": "" if not missing else "Sending needs SignGuard's Microsoft 365 app settings in Render: " + ", ".join(missing)}


def _post(url: str, token: str, payload: dict) -> httpx.Response:
    return httpx.post(url, json=payload, headers={"Authorization": f"Bearer {token}"}, timeout=30)


def _token() -> str:
    from .directory import _graph_token
    return _graph_token()


def _get(url: str, token: str) -> httpx.Response:
    return httpx.get(url, headers={"Authorization": f"Bearer {token}", "Prefer": 'outlook.timezone="UTC"'}, timeout=30)


# Tests replace these with fakes; nothing else talks to Microsoft.
transport: Callable[[str, str, dict], httpx.Response] = _post
graph_get: Callable[[str, str], httpx.Response] = _get
get_token: Callable[[], str] = lambda: _token()  # noqa: E731


def _addresses(csv: str) -> list[dict]:
    return [{"emailAddress": {"address": a}} for a in (x.strip() for x in csv.split(",")) if a]


def _reason(resp: httpx.Response) -> str:
    try:
        err = resp.json().get("error", {})
        code, msg = err.get("code", ""), err.get("message", "")
    except ValueError:
        code, msg = "", resp.text[:200]
    if resp.status_code == 403 or code in ("ErrorAccessDenied", "Authorization_RequestDenied"):
        return PERMISSION_HELP
    if resp.status_code == 404 or code in ("ResourceNotFound", "MailboxNotEnabledForRESTAPI", "ErrorInvalidUser"):
        return "Microsoft couldn't find a mailbox for this sender (no Exchange Online licence, or a different address)."
    if resp.status_code == 429:
        return "Microsoft is limiting how fast emails can be sent. Try again in a minute."
    if resp.status_code >= 500:
        return f"Microsoft's mail service had a problem ({resp.status_code}). Try again."
    return f"Microsoft refused the email ({resp.status_code} {code}): {msg[:300]}"


# Passing failures (Microsoft busy, a network blip) are tried again after these waits; others wait for a person.
RETRY_AFTER = (timedelta(minutes=10), timedelta(hours=1), timedelta(hours=6))
MAX_ATTEMPTS = len(RETRY_AFTER) + 1


def _schedule_retry(row: SentEmail, transient: bool) -> None:
    attempts = row.attempts or 0
    row.next_attempt_at = utcnow() + RETRY_AFTER[attempts - 1] if transient and 0 < attempts < MAX_ATTEMPTS else None


def deliver(row: SentEmail, mailbox: str | None = None) -> SentEmail:
    """One attempt to send. mailbox: the sender's Entra object id when known (Graph's most reliable way to
    name a mailbox), otherwise their address. Updates status, error, attempts; clears the body once sent."""
    row.attempts = (row.attempts or 0) + 1
    if not status()["configured"]:
        row.status, row.error = "failed", status()["help"]
        return row
    payload = {"message": {"subject": row.subject, "body": {"contentType": "HTML", "content": row.body_html},
                           "toRecipients": _addresses(row.recipients), "ccRecipients": _addresses(row.cc)},
               "saveToSentItems": True}
    try:
        resp = transport(f"{GRAPH}/users/{mailbox or row.sender_email}/sendMail", get_token(), payload)
    except Exception as exc:  # network, or the Microsoft sign-in itself refused (bad secret)
        log.warning("Send failed for email %s: %s", row.id, exc)
        row.status, row.error = "failed", f"Couldn't reach Microsoft: {str(exc)[:300]}"
        _schedule_retry(row, True)
        return row
    row.request_id = resp.headers.get("request-id", "")[:100]
    if resp.status_code == 202:
        row.status, row.error, row.sent_at, row.body_html, row.next_attempt_at = "sent", "", utcnow(), "", None
    else:
        row.status, row.error = "failed", _reason(resp)[:1000]
        _schedule_retry(row, resp.status_code == 429 or resp.status_code >= 500)
    if row.status == "failed" and row.next_attempt_at:
        row.error = f"{row.error} SignGuard will try again automatically."[:1000]
    return row
