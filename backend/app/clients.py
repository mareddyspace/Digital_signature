"""Signature profiles and client-specific signatures.

Four profiles (Template.kind):
- plain:  text only (name, designation, company, contact details); no pictures, logos or icons.
- basic:  the company logo and essential details; no social media icons.
- full:   logo, details, contact, social icons and approved branding (every signature made before Dec 2026).
- client: a client's logo, colour and an approved client designation, used only through a ClientAssignment.

A client signature is filled in only when the person has an approved assignment that is current today, the
client is active, the signature is live, and every outside recipient of the email is at one of the client's
domains (colleagues may be on the email too). Otherwise the person's usual signature is used. The designation
and contact details from the assignment replace the person's own in that signature only; their employee record
is never changed.
"""
from __future__ import annotations

import re
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Client, ClientAssignment, Employee, Template

KINDS = {"plain": "Plain text", "basic": "Basic corporate", "full": "Full professional", "client": "Client-specific"}
KIND_HELP = {
    "plain": "Only editable text: name, designation, company and contact details. No logo, pictures or icons.",
    "basic": "The company logo and essential details. No social media icons.",
    "full": "Logo, details, contact, social media icons and approved branding.",
    "client": "A client's logo and an approved client designation, for email to that client only.",
}
CLIENT_FIELDS = ("client_name", "client_logo_url", "client_color", "client_website", "client_website_label",
                 "project", "client_designation")
_CLIENT_VAR = re.compile(r"\{\{[#^/]?(client_\w+|project)\}\}")
_IMG = re.compile(r"<img\b", re.I)
_ICON_URL = re.compile(r"/icons/|\{\{icon_\w+\}\}", re.I)


def domain_list(value: str) -> list[str]:
    """Clean, lower-case domains from "a.com, @b.com; c.com"."""
    out = []
    for d in re.split(r"[,;\s]+", value or ""):
        d = d.strip().lower().lstrip("@").rstrip(".")
        if d and "." in d and d not in out:
            out.append(d)
    return out


def _at(recipient_domain: str, domains: list[str]) -> bool:
    return any(recipient_domain == d or recipient_domain.endswith("." + d) for d in domains)


def is_current(a: ClientAssignment, today: date | None = None) -> bool:
    today = today or date.today()
    return a.status == "approved" and a.starts_on <= today and (a.ends_on is None or today <= a.ends_on)


def usable(db: Session, employee: Employee, today: date | None = None) -> list[tuple[ClientAssignment, Client, Template]]:
    """This person's client signatures that may be used today (approved, current, client active, signature live)."""
    out = []
    rows = db.scalars(select(ClientAssignment).where(ClientAssignment.employee_id == employee.id,
                                                     ClientAssignment.status == "approved").order_by(ClientAssignment.id))
    for a in rows:
        if not is_current(a, today):
            continue
        c, t = db.get(Client, a.client_id), db.get(Template, a.template_id)
        if c and c.active and t and t.kind == "client" and t.live_version_id:
            out.append((a, c, t))
    return out


def outside_recipients(recipients: list[str], rules, own: set[str]) -> list[str]:
    """Recipients outside the organisation (not colleagues, not the sender's own addresses)."""
    out = []
    for r in recipients:
        r = r.strip().lower()
        if r and r not in own and not rules.check(r)[0]:
            out.append(r)
    return out


def fits(client: Client, outside: list[str]) -> bool:
    """Every outside recipient is at the client (and there is at least one)."""
    domains = domain_list(client.domains)
    return bool(outside) and bool(domains) and all(_at(r.rsplit("@", 1)[-1], domains) for r in outside)


def pick(db: Session, sender: Employee, recipients: list[str], rules, own: set[str], choice: int | None
         ) -> tuple[tuple[ClientAssignment, Client, Template] | None, str]:
    """The client signature for this email, or None with a reason to show (empty when there's nothing to say).
    `choice`: a signature picked in Outlook or set as the default."""
    mine = usable(db, sender)
    outside = outside_recipients(recipients, rules, own)
    if choice:
        picked = [x for x in mine if x[2].id == choice]
        if picked:
            a, c, t = picked[0]
            if fits(c, outside):
                return picked[0], ""
            return None, (f"{t.name} is only for email to {c.name} ({', '.join(domain_list(c.domains))}). "
                          "Your usual signature is used for this email.")
        t = db.get(Template, choice)
        if t is not None and t.kind == "client":
            return None, f"{t.name} isn't approved for you today. Your usual signature is used."
    for a, c, t in mine:
        if a.auto_use and fits(c, outside):
            return (a, c, t), ""
    return None, ""


def values(a: ClientAssignment, c: Client) -> dict[str, str]:
    """What a client signature shows. Contact details replace the person's own only when set."""
    site = (c.website or "").strip()
    out = {
        "client_name": c.name, "client_logo_url": c.logo_url, "client_color": c.color,
        "client_website": site, "client_website_label": re.sub(r"^https?://(www\.)?", "", site).rstrip("/"),
        "project": a.project, "client_designation": a.designation,
    }
    if a.designation:
        out["job_title"] = a.designation
    if a.email:
        out["email"] = a.email
    if a.phone:
        out["phone"] = a.phone
    return out


def profile_problems(kind: str, html: str, design: dict | None = None) -> list[str]:
    """What stops a signature of this profile from being submitted."""
    problems = []
    blocks = [b.get("type") for b in (design or {}).get("blocks", []) if isinstance(b, dict)] if design and design.get("mode") != "freeform" \
        else [n.get("type") for n in (design or {}).get("nodes", []) if isinstance(n, dict)]
    uses_client = bool(_CLIENT_VAR.search(html or ""))
    if kind == "plain":
        if _IMG.search(html or "") or any(t in ("logo", "photo", "image", "social", "qr", "emoji") for t in blocks):
            problems.append("A plain-text signature can't contain a logo, pictures or icons: remove them, or choose another profile.")
    if kind == "basic":
        if "social" in blocks or _ICON_URL.search(html or ""):
            problems.append("A basic corporate signature has no social media icons: remove them, or choose Full professional.")
        if "{{logo_url}}" not in (html or "") and "{{logo_" not in (html or "") and "logo" not in blocks:
            problems.append("A basic corporate signature shows the company logo: add the logo.")
    if kind == "client":
        if "{{client_logo_url}}" not in (html or "") and "{{client_name}}" not in (html or ""):
            problems.append("A client-specific signature shows the client: add the client's logo or name.")
    elif uses_client:
        problems.append("Client details ({{client_…}}, {{project}}) can only be used in a client-specific signature.")
    return problems
