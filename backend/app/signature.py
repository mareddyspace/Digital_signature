"""Choose and build the signature for one email being written."""
import json
import os
import re
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import audit, clients, extras, integrity, verification, feedback, qr
from .config import settings
from .models import (
    Delegation,
    Employee,
    SignatureEvent,
    Setting,
    SignaturePolicy,
    Template,
    TemplateVersion,
    utcnow,
)
from .rendering import place_extras, render


@dataclass
class SignatureResult:
    html: str
    template_name: str | None
    policy_name: str | None
    recipient_type: str
    reason: str
    verification_code: str | None = None
    on_behalf_of: str | None = None
    delegation_id: int | None = None
    warnings: list[str] = field(default_factory=list)
    campaign: str | None = None
    disclaimers: list[str] = field(default_factory=list)
    template_version_id: int | None = None
    # One line per recipient: whether they count as a colleague and why.
    recipient_checks: list[dict] = field(default_factory=list)
    # Other signatures the person may switch to for this email (from the admin's choices).
    choices: list[dict] = field(default_factory=list)
    # The signature's profile (plain, basic, full, client) and, for a client signature, the client's name.
    kind: str = "full"
    client: str | None = None


def person_values(e: Employee) -> dict[str, str]:
    """The person's own details for a signature. "office" joins office, city and country."""
    office = ", ".join(v for v in (e.office_location, e.city, e.country) if v)
    return {
        "office": office, "office_location": e.office_location, "city": e.city, "country": e.country,
        "pronouns": e.pronouns, "credentials": e.credentials,
        "personal_linkedin": e.personal_linkedin, "booking_url": e.booking_url,
        # For monogram designs: the first letters of the first two words of the name.
        "initials": "".join(w[0] for w in (e.name or "").split()[:2] if w).upper(),
    }


def domain(email: str) -> str:
    return email.rsplit("@", 1)[-1].lower() if "@" in email else ""


RECIPIENT_SETTING = "recipients.rules"
# Signatures people may switch to in Outlook, per kind of email: {"internal": [template ids], "external": [...]}.
CHOICES_SETTING = "addin.choices"


def choice_ids(db: Session) -> dict[str, list[int]]:
    row = db.get(Setting, CHOICES_SETTING)
    try:
        data = json.loads(row.value) if row else {}
    except ValueError:
        data = {}
    return {k: [int(i) for i in data.get(k, []) if str(i).isdigit()] for k in ("internal", "external")}


DEFAULTS_PREFIX = "addin.default."  # + email: {"internal": template id, "external": template id}


def rule_template_ids(db: Session, sender: Employee, rtype: str) -> list[int]:
    """The signatures the rules give this person for this kind of email (new emails and replies)."""
    out: list[int] = []
    for mtype in ("new", "reply"):
        m = match_policy(db, sender.department, rtype, mtype, None, sender.email)
        if m and m[1].template_id not in out:
            out.append(m[1].template_id)
    return out


def allowed_ids(db: Session, sender: Employee, rtype: str) -> list[int]:
    """Signatures this person may use for this kind of email: the ones their rules give them, plus the admin's
    Outlook choices. Only live ones. Picking among these (in Outlook, or as a default) never goes outside
    what an admin approved and assigned."""
    out = []
    for tid in rule_template_ids(db, sender, rtype) + choice_ids(db).get(rtype, []):
        t = db.get(Template, tid)
        # Client-specific signatures are never picked this way: only through an approved client assignment.
        if t and t.live_version_id and tid not in out and t.kind != "client":
            out.append(tid)
    return out


def defaults(db: Session, email: str) -> dict[str, int | None]:
    row = db.get(Setting, DEFAULTS_PREFIX + email.lower())
    try:
        data = json.loads(row.value) if row and row.value else {}
    except ValueError:
        data = {}
    return {k: (int(data[k]) if str(data.get(k) or "").isdigit() else None) for k in ("internal", "external")}


def outlook_choices(db: Session, rtype: str) -> list[dict]:
    """The live signatures someone may switch to for this kind of email."""
    out = []
    for tid in choice_ids(db).get(rtype, []):
        t = db.get(Template, tid)
        if t and t.live_version_id:
            out.append({"id": t.id, "name": t.name})
    return out
DOMAIN_RE = re.compile(r"^(?=.{3,253}$)([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")


@dataclass
class RecipientRules:
    """Who counts as a colleague. Built from the directory plus the admin's choices in SignGuard."""

    domains: dict[str, str]          # organisation domain -> where it came from
    addresses: set[str]              # every colleague's main address and aliases
    subdomains: bool = False
    excluded: set[str] = field(default_factory=set)
    # Email only to yourself: "external" uses your full outside signature, "internal" the colleague one.
    self_as: str = "external"

    def check(self, address: str) -> tuple[bool, str]:
        a = address.strip().lower()
        d = domain(a)
        if not d:
            return False, "not an email address"
        if a in self.addresses:
            return True, "a colleague's address"
        if d in self.excluded:
            return False, f"{d} is set to count as outside the organisation"
        if d in self.domains:
            return True, f"{d} is an organisation domain ({self.domains[d]})"
        if self.subdomains:
            for root in self.domains:
                if d.endswith("." + root):
                    return True, f"{d} is a subdomain of {root}"
        return False, f"{d} is not an organisation domain"


def recipient_settings(db: Session) -> dict:
    row = db.get(Setting, RECIPIENT_SETTING)
    try:
        data = json.loads(row.value) if row else {}
    except ValueError:
        data = {}
    return {"extra": list(data.get("extra", [])), "excluded": list(data.get("excluded", [])),
            "subdomains": bool(data.get("subdomains", False)),
            "self_as": "internal" if data.get("self_as") == "internal" else "external"}


def recipient_rules(db: Session) -> RecipientRules:
    """INTERNAL_DOMAINS (only when actually set, or with the sample directory), every domain of the
    directory's addresses and aliases, and domains an admin added. Guests are never synced, so their
    domains never count."""
    chosen = recipient_settings(db)
    domains: dict[str, str] = {}
    addresses: set[str] = set()
    for email, aliases in db.execute(select(Employee.email, Employee.aliases).where(Employee.active)):
        addresses.add(email.lower())
        domains.setdefault(domain(email), "from the directory")
        for a in (aliases or "").split():
            addresses.add(a)
            domains.setdefault(domain(a), "from people's other addresses")
    if os.environ.get("INTERNAL_DOMAINS") or settings.directory_source == "sample":
        for d in settings.internal_domains:
            domains.setdefault(d.lower(), "server setting INTERNAL_DOMAINS")
    for d in chosen["extra"]:
        domains.setdefault(d, "added in SignGuard")
    excluded = set(chosen["excluded"])
    domains.pop("", None)
    for d in excluded:
        domains.pop(d, None)
    return RecipientRules(domains=domains, addresses=addresses, subdomains=chosen["subdomains"], excluded=excluded,
                          self_as=chosen["self_as"])


def internal_domains(db: Session) -> list[str]:
    """Organisation domains (see recipient_rules)."""
    return sorted(recipient_rules(db).domains)


def recipient_type(recipients: list[str], internal: "RecipientRules | list[str] | set[str] | None" = None) -> str:
    """'internal' only when every recipient is a colleague.

    With no recipients yet we assume external, so a customer never gets the short signature.
    """
    real = [r for r in recipients if r.strip()]
    if not real:
        return "external"
    if isinstance(internal, RecipientRules):
        return "internal" if all(internal.check(r)[0] for r in real) else "external"
    domains = set(settings.internal_domains if internal is None else internal)
    return "internal" if all(domain(r) in domains for r in real) else "external"


def active_delegation(db: Session, delegate: str, owner: str) -> Delegation | None:
    now = utcnow()
    return db.scalar(
        select(Delegation).where(
            Delegation.delegate_email == delegate,
            Delegation.owner_email == owner,
            Delegation.status == "approved",
            Delegation.starts_at <= now,
            Delegation.ends_at > now,
        )
    )


def _list(value: str | None) -> set[str]:
    return {x.strip().lower() for x in (value or "").split(",") if x.strip()}


def _domain_matches(recipient_domain: str, wanted: set[str]) -> bool:
    return any(recipient_domain == w or recipient_domain.endswith("." + w) for w in wanted)


def policy_matches_sender(p: SignaturePolicy, department: str, email: str) -> bool:
    """Senders: no departments and no people means everyone; otherwise either list can match."""
    if email.lower() in _list(p.exclude_people):
        return False
    depts, people = _list(p.departments), _list(p.people)
    if not depts and not people:
        return True
    return department.lower() in depts or email.lower() in people


def match_policy(
    db: Session, department: str, rtype: str, message_type: str,
    tampered: list[str] | None = None, sender_email: str = "", recipients: list[str] | None = None,
    now: datetime | None = None,
) -> tuple[SignaturePolicy, TemplateVersion] | None:
    """First enabled policy that matches. Live versions whose integrity seal is broken are skipped
    (their names are appended to `tampered`) so an altered template never reaches anyone's email."""
    now = now or utcnow()
    domains = {domain(r) for r in (recipients or []) if r.strip()}
    policies = db.scalars(
        select(SignaturePolicy)
        .where(SignaturePolicy.enabled)
        .order_by(SignaturePolicy.priority, SignaturePolicy.id)
    )
    for p in policies:
        if not policy_matches_sender(p, department, sender_email):
            continue
        if (p.starts_at and now < p.starts_at) or (p.ends_at and now >= p.ends_at):
            continue
        wanted = _list(p.recipient_domains)
        if wanted and not any(_domain_matches(d, wanted) for d in domains):
            continue
        if p.recipient_type not in ("any", rtype):
            continue
        if p.message_type not in ("any", message_type):
            continue
        template = db.get(Template, p.template_id)
        if template and template.live_version_id:
            version = db.get(TemplateVersion, template.live_version_id)
            if version:
                if integrity.version_intact(db, version) is False:
                    if tampered is not None:
                        tampered.append(template.name)
                    continue
                return p, version
    return None


def build(
    db: Session,
    sender: Employee,
    recipients: list[str],
    message_type: str = "new",
    from_email: str | None = None,
    previous_code: str | None = None,
    dry_run: bool = False,
    static: bool = False,
    source: str = "outlook",
    choice: int | None = None,
    occasion_template_id: int | None = None,
) -> SignatureResult:
    """dry_run=True (policy tester, previews) never issues codes or writes audit events.

    static=True renders a signature to store in a mail system (Gmail, Outlook on the web) where
    there is no per-email code; it implies dry_run.
    """
    if static:
        dry_run = True
    message_type = "reply" if message_type in ("reply", "forward") else "new"
    rules = recipient_rules(db)
    rtype = recipient_type(recipients, rules)
    checks = [{"email": r.strip(), "internal": ok, "why": why} for r in recipients[:50] if r.strip() for ok, why in [rules.check(r)]]
    # Email only to yourself (a note, a test, a copy for your records): by default your full signature,
    # not the short colleague one, since it shows what your recipients see.
    own = {sender.email.lower(), *(sender.aliases or "").split()}
    real_to = [r.strip().lower() for r in recipients if r.strip()]
    to_self = bool(real_to) and all(r in own for r in real_to)
    if to_self:
        rtype = rules.self_as
        for c in checks:
            c["why"] = "your own address"
    warnings: list[str] = []
    owner: Employee | None = None
    delegation: Delegation | None = None
    reason_bits: list[str] = []
    if to_self:
        reason_bits.append("email to yourself: " + ("your outside signature" if rtype == "external" else "your colleague signature"))

    from_email = (from_email or sender.email).lower()
    if from_email != sender.email:
        owner = db.scalar(select(Employee).where(Employee.email == from_email))
        if owner is None:
            reason_bits.append(f"sending from shared mailbox {from_email}")
        else:
            delegation = active_delegation(db, sender.email, owner.email)
            if delegation:
                reason_bits.append(
                    f"approved delegation #{delegation.id} until {delegation.ends_at:%d %b %Y}"
                )
            else:
                warnings.append(
                    f"You have no approved delegation to send for {owner.name}. "
                    "Request one in SignGuard; this email will use your own signature."
                )
                if not dry_run:
                    audit.record(
                        db, sender.email, "signature.unapproved_send_as", "mailbox",
                        owner.email, recipients=len(recipients),
                    )
                owner = None

    # Policies follow the department of the person the email is sent for.
    governing = (owner or sender) if delegation else sender
    department = governing.department
    tampered: list[str] = []
    matched = match_policy(db, department, rtype, message_type, tampered, governing.email, recipients)
    for name in tampered:
        warnings.append(f"Template \"{name}\" failed its integrity check and was not used.")
        if not dry_run:
            audit.record(db, "system", "integrity.template_tampered", "template", name, sender=sender.email)
    if matched is None:
        if tampered and not dry_run:
            db.commit()
        return SignatureResult(
            html="", template_name=None, policy_name=None, recipient_type=rtype,
            reason="No signature policy matches this email", warnings=warnings, recipient_checks=checks,
        )
    policy, version = matched
    # Their own default for this kind of email (set in the Outlook panel), when they didn't pick one now.
    picked_default = False
    if not choice and not occasion_template_id:
        mine = defaults(db, sender.email).get(rtype)
        if mine and mine != version.template_id:
            choice, picked_default = mine, True
    # The person switched to another signature in Outlook: allowed only among the signatures assigned to them
    # for this kind of email (their rules' and the admin's choices), and only a live version whose seal is intact.
    if choice and choice != version.template_id and choice in allowed_ids(db, governing, rtype):
        chosen = db.get(Template, choice)
        if chosen and chosen.live_version_id:
            alt = db.get(TemplateVersion, chosen.live_version_id)
            if alt and integrity.version_intact(db, alt) is not False:
                version = alt
                reason_bits.append(f"your default: {chosen.name}" if picked_default else f"chosen in Outlook: {chosen.name}")
    # An approved occasion message names its own signature (checked by the caller): used in place of
    # the rule's, but only a live version whose seal is intact. Recipients, codes and banners stay as usual.
    if occasion_template_id:
        chosen = db.get(Template, occasion_template_id)
        alt = db.get(TemplateVersion, chosen.live_version_id) if chosen and chosen.live_version_id else None
        if alt and integrity.version_intact(db, alt) is not False:
            version = alt
            reason_bits.append(f"occasion signature: {chosen.name}")
        else:
            warnings.append("The occasion's signature isn't live, so your usual signature is used.")
    # A client-specific signature: only with an approved assignment that's current today, and only when every
    # outside recipient is at that client (clients.py). Not when sending on someone else's behalf.
    client_pick = None
    if not occasion_template_id and not delegation:
        client_pick, client_note = clients.pick(db, sender, recipients, rules, own, choice)
        if client_pick:
            a, c, t = client_pick
            alt = db.get(TemplateVersion, t.live_version_id)
            if alt and integrity.version_intact(db, alt) is not False:
                version = alt
                reason_bits.append(f"client signature for {c.name}" + (f", project {a.project}" if a.project else ""))
            else:
                client_pick = None
                warnings.append(f"The signature for {c.name} failed its integrity check, so your usual signature is used.")
        elif client_note:
            warnings.append(client_note)
    template = db.get(Template, version.template_id)
    if template is not None and template.kind == "client" and client_pick is None:
        # A rule or an old default pointing at a client signature, without an approved assignment for this email.
        return SignatureResult(
            html="", template_name=None, policy_name=policy.name, recipient_type=rtype, warnings=warnings,
            reason=f"\"{template.name}\" is a client-specific signature and needs an approved client assignment",
            recipient_checks=checks,
        )

    code_row = None
    real_recipients = [r for r in recipients if r.strip()]
    if rtype == "external" and real_recipients and not dry_run:
        code_row = verification.issue(
            db, sender.email, real_recipients,
            owner.email if delegation and owner else None, previous_code,
        )

    brand = extras.get_brand(db)
    values = {
        **extras.brand_values(brand),
        "name": sender.name,
        "job_title": sender.job_title,
        "department": sender.department,
        "phone": sender.phone,
        "mobile": sender.mobile,
        "email": sender.email,
        "photo_url": sender.photo_url,
        **person_values(sender),
        "verify_url": settings.verify_url.split("://", 1)[-1],
        "verification_code": code_row.code if code_row else (
            "SG-XXXX-XXXX" if dry_run and not static and rtype == "external" else ""),
        # Elements set to show only on new emails, or only on replies and forwards.
        "is_new": "1" if message_type == "new" else "",
        "is_reply": "1" if message_type == "reply" else "",
        "feedback_url": feedback.url_for(sender.email),
        "qr_card_url": qr.card_url(sender.email),
        "qr_site_url": qr.data_url(brand.website) if brand.website else "",
    }
    if not brand.company_name:
        values["company"] = settings.company_name
    if client_pick:
        values.update(clients.values(client_pick[0], client_pick[1]))
    if delegation and owner:
        values.update(
            on_behalf_of=owner.name,
            on_behalf_title=owner.job_title,
            on_behalf_email=owner.email,
        )

    reason_bits.insert(0, f"policy \"{policy.name}\" ({rtype}, {message_type}, {department or 'no department'})")

    width = min(brand.max_width or 600, 600) - 40
    # Plain-text signatures stay text only: no campaign banner (banners can be pictures).
    campaign = None if template is not None and template.kind == "plain" else extras.pick_campaign(db, department, rtype)
    disclaimers = extras.pick_disclaimers(db, department, rtype)
    html_out = place_extras(
        render(version.html, values),
        extras.campaign_html(campaign, width) if campaign else "",
        extras.disclaimer_html(disclaimers, width),
    )
    if campaign:
        reason_bits.append(f"banner \"{campaign.name}\"")
    if disclaimers:
        reason_bits.append(f"{len(disclaimers)} disclaimer(s)")

    if not dry_run:
        if code_row:
            integrity.seal_signature(db, code_row.code, version.id, sender.email, html_out)
        if campaign and source == "outlook":
            campaign.impressions += 1
        db.add(SignatureEvent(
            employee_email=sender.email, department=department or "",
            template_name=template.name if template else "", policy_name=policy.name,
            recipient_type=rtype, message_type=message_type,
            campaign_id=campaign.id if campaign else None, disclaimers=len(disclaimers),
            on_behalf=bool(delegation), source=source,
        ))
        db.commit()
    return SignatureResult(
        html=html_out,
        template_name=template.name if template else None,
        policy_name=policy.name,
        recipient_type=rtype,
        recipient_checks=checks,
        reason="; ".join(reason_bits),
        verification_code=code_row.code if code_row else None,
        on_behalf_of=owner.name if delegation and owner else None,
        delegation_id=delegation.id if delegation else None,
        warnings=warnings,
        campaign=campaign.name if campaign else None,
        disclaimers=[d.name for d in disclaimers],
        template_version_id=version.id,
        choices=outlook_choices(db, rtype),
        kind=template.kind if template else "full",
        client=client_pick[1].name if client_pick else None,
    )


# ---------------------------------------------------------------- locked signature (checked when Send is pressed)

_COMMENT = re.compile(r"<!--.*?-->", re.S)
_HIDDEN = re.compile(r"<(style|script|head)\b.*?</\1>", re.S | re.I)
_TAG = re.compile(r"<[^>]+>")
_ENTITY = re.compile(r"&#?\w+;")
_HREF = re.compile(r'href="([^"]+)"', re.I)


def lock_text(html: str) -> str:
    """The signature's words, letters and digits only, lower case. The Outlook add-in computes the same from
    the email body (launchevent.js sgLockText), so spacing or markup Outlook adds doesn't count as a change."""
    out = _TAG.sub(" ", _HIDDEN.sub(" ", _COMMENT.sub(" ", html or "")))
    return re.sub(r"[^a-z0-9]", "", _ENTITY.sub("", out).lower())


def fingerprint(html: str) -> dict:
    """What must still be in the email when it's sent: the signature's text and every link in it."""
    links = sorted({h.replace("&amp;", "&") for h in _HREF.findall(html or "")})
    return {"text": lock_text(html), "links": links} if html else {}
