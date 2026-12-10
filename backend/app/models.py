"""Database tables. All timestamps are naive UTC (see utcnow)."""
from datetime import UTC, date, datetime

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Integer, LargeBinary, String, Text, UniqueConstraint, false as sa_false, true as sa_true
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


def utcnow() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


class Employee(Base):
    __tablename__ = "employees"
    id: Mapped[int] = mapped_column(primary_key=True)
    entra_object_id: Mapped[str | None] = mapped_column(String(64), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    job_title: Mapped[str] = mapped_column(String(200), default="")
    department: Mapped[str] = mapped_column(String(200), default="")
    phone: Mapped[str] = mapped_column(String(50), default="")
    mobile: Mapped[str] = mapped_column(String(50), default="")
    manager_email: Mapped[str] = mapped_column(String(320), default="")
    photo_url: Mapped[str] = mapped_column(String(500), default="")
    # admin | dept_admin | auditor | employee
    role: Mapped[str] = mapped_column(String(20), default="employee")
    # Where `role` came from: "local" (set in SignGuard, e.g. sample data or BOOTSTRAP_ADMINS)
    # or "entra" (an app role in the person's access token, re-checked on every sign-in).
    role_source: Mapped[str] = mapped_column(String(10), default="local", server_default="local")
    # For dept_admin: the department they manage.
    scope_department: Mapped[str] = mapped_column(String(200), default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    synced_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    # Filled in by an admin in SignGuard; used only while the directory's own field is empty.
    local_job_title: Mapped[str] = mapped_column(String(200), default="", server_default="")
    local_phone: Mapped[str] = mapped_column(String(50), default="", server_default="")
    local_mobile: Mapped[str] = mapped_column(String(50), default="", server_default="")
    local_photo_url: Mapped[str] = mapped_column(String(500), default="", server_default="")
    # The person's other addresses from the directory (proxyAddresses), lower case, space separated.
    aliases: Mapped[str] = mapped_column(Text, default="", server_default="")
    # Where the person works, from the directory (officeLocation, city, country), with SignGuard fallbacks.
    office_location: Mapped[str] = mapped_column(String(200), default="", server_default="")
    city: Mapped[str] = mapped_column(String(100), default="", server_default="")
    country: Mapped[str] = mapped_column(String(100), default="", server_default="")
    local_office_location: Mapped[str] = mapped_column(String(200), default="", server_default="")
    local_city: Mapped[str] = mapped_column(String(100), default="", server_default="")
    local_country: Mapped[str] = mapped_column(String(100), default="", server_default="")
    # Kept only in SignGuard (the directory has no such fields).
    pronouns: Mapped[str] = mapped_column(String(40), default="", server_default="")
    credentials: Mapped[str] = mapped_column(String(100), default="", server_default="")
    personal_linkedin: Mapped[str] = mapped_column(String(300), default="", server_default="")
    booking_url: Mapped[str] = mapped_column(String(300), default="", server_default="")
    # Occasions. Birthday and wedding anniversary are "MM-DD" only (no birth year is kept).
    # HR enters birthday and joining date; the wedding anniversary only by the person, shared if they choose.
    birthday: Mapped[str] = mapped_column(String(5), default="", server_default="")
    joined_on: Mapped[date | None] = mapped_column(Date)
    wedding_anniversary: Mapped[str] = mapped_column(String(5), default="", server_default="")
    wedding_shared: Mapped[bool] = mapped_column(Boolean, default=False, server_default=sa_false())
    # False: the person asked not to appear in the occasion calendar at all.
    celebrate: Mapped[bool] = mapped_column(Boolean, default=True, server_default=sa_true())


class Template(Base):
    __tablename__ = "templates"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200), unique=True)
    description: Mapped[str] = mapped_column(String(500), default="")
    live_version_id: Mapped[int | None] = mapped_column(Integer)
    created_by: Mapped[str] = mapped_column(String(320))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    # The signature profile (10 Dec 2026): plain (text only), basic (logo, no social icons), full, or client
    # (a client's logo and an approved client designation; used only through an approved client assignment).
    kind: Mapped[str] = mapped_column(String(10), default="full", server_default="full")


class TemplateVersion(Base):
    """Never edited after submission: every edit creates a new version."""

    __tablename__ = "template_versions"
    id: Mapped[int] = mapped_column(primary_key=True)
    template_id: Mapped[int] = mapped_column(ForeignKey("templates.id"), index=True)
    number: Mapped[int] = mapped_column(Integer)
    html: Mapped[str] = mapped_column(Text)
    # draft | pending | live | retired | rejected
    status: Mapped[str] = mapped_column(String(20), default="draft")
    created_by: Mapped[str] = mapped_column(String(320))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    decided_by: Mapped[str | None] = mapped_column(String(320))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime)


class SignaturePolicy(Base):
    """Picks a template. Lowest priority number that matches wins."""

    __tablename__ = "signature_policies"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    priority: Mapped[int] = mapped_column(Integer, default=100)
    # Comma-separated department names; empty = any department.
    departments: Mapped[str] = mapped_column(String(1000), default="")
    # internal | external | any
    recipient_type: Mapped[str] = mapped_column(String(10), default="any")
    # new | reply | any
    message_type: Mapped[str] = mapped_column(String(10), default="any")
    template_id: Mapped[int] = mapped_column(ForeignKey("templates.id"))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    # Comma-separated sender emails. A rule with departments and people matches either.
    people: Mapped[str] = mapped_column(Text, default="", server_default="")
    # Comma-separated sender emails this rule never applies to.
    exclude_people: Mapped[str] = mapped_column(Text, default="", server_default="")
    # Comma-separated domains; when set, at least one recipient must be in one (subdomains included).
    recipient_domains: Mapped[str] = mapped_column(String(1000), default="", server_default="")
    # Optional schedule (UTC). Outside it the rule is skipped.
    starts_at: Mapped[datetime | None] = mapped_column(DateTime)
    ends_at: Mapped[datetime | None] = mapped_column(DateTime)
    # Created by "Assign" (a signature for named people). Kept separate so a new assignment
    # can take people out of their previous one.
    assignment: Mapped[bool] = mapped_column(Boolean, default=False, server_default=sa_false())


class Delegation(Base):
    __tablename__ = "delegations"
    id: Mapped[int] = mapped_column(primary_key=True)
    delegate_email: Mapped[str] = mapped_column(String(320), index=True)
    owner_email: Mapped[str] = mapped_column(String(320), index=True)
    reason: Mapped[str] = mapped_column(String(500), default="")
    starts_at: Mapped[datetime] = mapped_column(DateTime)
    ends_at: Mapped[datetime] = mapped_column(DateTime)
    # pending | approved | rejected | revoked | expired
    status: Mapped[str] = mapped_column(String(20), default="pending")
    requested_by: Mapped[str] = mapped_column(String(320))
    decided_by: Mapped[str | None] = mapped_column(String(320))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime)
    # not_granted | simulated | granted | removed  (real grants come from workers/*.ps1)
    exchange_state: Mapped[str] = mapped_column(String(20), default="not_granted")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class MailboxPermission(Base):
    __tablename__ = "mailbox_permissions"
    id: Mapped[int] = mapped_column(primary_key=True)
    mailbox: Mapped[str] = mapped_column(String(320), index=True)
    trustee: Mapped[str] = mapped_column(String(320), index=True)
    # full_access | send_as | send_on_behalf
    type: Mapped[str] = mapped_column(String(20))
    granted_at: Mapped[datetime | None] = mapped_column(DateTime)
    last_used: Mapped[datetime | None] = mapped_column(DateTime)
    first_seen: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    # sample | import
    source: Mapped[str] = mapped_column(String(20), default="import")
    # open | accepted | removed
    review_state: Mapped[str] = mapped_column(String(20), default="open")


class VerificationCode(Base):
    __tablename__ = "verification_codes"
    code: Mapped[str] = mapped_column(String(20), primary_key=True)
    sender_email: Mapped[str] = mapped_column(String(320), index=True)
    on_behalf_of_email: Mapped[str | None] = mapped_column(String(320))
    # Comma-separated HMACs of each recipient; the addresses themselves are never stored.
    recipient_hash: Mapped[str] = mapped_column(Text, default="")
    subject_hash: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime)
    check_count: Mapped[int] = mapped_column(Integer, default=0)
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime)


class AuditEvent(Base):
    """Append-only: the API never updates or deletes rows here."""

    __tablename__ = "audit_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    actor: Mapped[str] = mapped_column(String(320))
    action: Mapped[str] = mapped_column(String(100), index=True)
    target_type: Mapped[str] = mapped_column(String(50), default="")
    target_id: Mapped[str] = mapped_column(String(100), default="")
    details: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


# ---------------------------------------------------------------------------
# Signature platform tables (brand, designer, campaigns, disclaimers, integrity,
# analytics, deployments). All new tables, so existing databases upgrade by
# create_all() on startup with no column changes.
# ---------------------------------------------------------------------------


class BrandKit(Base):
    """One row (id=1): the company's brand rules used by the designer and compliance checks."""

    __tablename__ = "brand_kit"
    id: Mapped[int] = mapped_column(primary_key=True)
    company_name: Mapped[str] = mapped_column(String(200), default="")
    primary_color: Mapped[str] = mapped_column(String(9), default="#2878d0")
    secondary_color: Mapped[str] = mapped_column(String(9), default="#11263f")
    accent_color: Mapped[str] = mapped_column(String(9), default="#16865b")
    # Extra approved colours, comma-separated hex values.
    palette: Mapped[str] = mapped_column(String(500), default="")
    font_family: Mapped[str] = mapped_column(String(200), default="Arial, Helvetica, sans-serif")
    logo_url: Mapped[str] = mapped_column(String(500), default="")
    logo_width: Mapped[int] = mapped_column(Integer, default=120)
    website: Mapped[str] = mapped_column(String(300), default="")
    address: Mapped[str] = mapped_column(String(300), default="")
    linkedin_url: Mapped[str] = mapped_column(String(300), default="")
    twitter_url: Mapped[str] = mapped_column(String(300), default="")
    facebook_url: Mapped[str] = mapped_column(String(300), default="")
    instagram_url: Mapped[str] = mapped_column(String(300), default="")
    youtube_url: Mapped[str] = mapped_column(String(300), default="")
    # Icon images uploaded for social networks (JSON {"linkedin": "https://..."}); used instead of
    # SignGuard's own icons, e.g. each network's official icon from its brand page.
    icon_images: Mapped[str] = mapped_column(Text, default="{}", server_default="{}")
    # Other versions of the logo (JSON {"stacked": "https://...", "icon": ..., "mono": ..., "light": ..., "dark": ...}).
    logo_variants: Mapped[str] = mapped_column(Text, default="{}", server_default="{}")
    max_width: Mapped[int] = mapped_column(Integer, default=600)
    require_logo: Mapped[bool] = mapped_column(Boolean, default=False)
    # When on, a template version below min_compliance_score can't be submitted.
    enforce_compliance: Mapped[bool] = mapped_column(Boolean, default=False)
    min_compliance_score: Mapped[int] = mapped_column(Integer, default=70)
    updated_by: Mapped[str] = mapped_column(String(320), default="seed")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class TemplateDesign(Base):
    """Designer blocks (JSON) behind a template version, so it can be re-opened in the designer."""

    __tablename__ = "template_designs"
    version_id: Mapped[int] = mapped_column(ForeignKey("template_versions.id"), primary_key=True)
    design_json: Mapped[str] = mapped_column(Text)


class TemplateSeal(Base):
    """HMAC over an approved version's HTML, written at approval. A mismatch means tampering."""

    __tablename__ = "template_seals"
    version_id: Mapped[int] = mapped_column(ForeignKey("template_versions.id"), primary_key=True)
    html_sha256: Mapped[str] = mapped_column(String(64))
    seal: Mapped[str] = mapped_column(String(64))
    sealed_by: Mapped[str] = mapped_column(String(320))
    sealed_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Campaign(Base):
    """Marketing banner shown under signatures that match its audience and dates."""

    __tablename__ = "campaigns"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    headline: Mapped[str] = mapped_column(String(200), default="")
    body: Mapped[str] = mapped_column(String(400), default="")
    cta_text: Mapped[str] = mapped_column(String(60), default="Learn more")
    link_url: Mapped[str] = mapped_column(String(500), default="")
    # Optional image banner; when empty a text banner (works everywhere, no image blocking) is used.
    image_url: Mapped[str] = mapped_column(String(500), default="")
    alt_text: Mapped[str] = mapped_column(String(200), default="")
    background: Mapped[str] = mapped_column(String(9), default="#11263f")
    text_color: Mapped[str] = mapped_column(String(9), default="#ffffff")
    departments: Mapped[str] = mapped_column(String(1000), default="")
    # internal | external | any
    recipient_type: Mapped[str] = mapped_column(String(10), default="external")
    starts_at: Mapped[datetime | None] = mapped_column(DateTime)
    ends_at: Mapped[datetime | None] = mapped_column(DateTime)
    priority: Mapped[int] = mapped_column(Integer, default=100)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    impressions: Mapped[int] = mapped_column(Integer, default=0)
    clicks: Mapped[int] = mapped_column(Integer, default=0)
    created_by: Mapped[str] = mapped_column(String(320), default="seed")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Disclaimer(Base):
    """Legal text added under signatures that match. Every matching disclaimer is added, by priority."""

    __tablename__ = "disclaimers"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    text: Mapped[str] = mapped_column(Text)
    departments: Mapped[str] = mapped_column(String(1000), default="")
    recipient_type: Mapped[str] = mapped_column(String(10), default="external")
    priority: Mapped[int] = mapped_column(Integer, default=100)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    created_by: Mapped[str] = mapped_column(String(320), default="seed")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class SignatureSeal(Base):
    """What an email's signature said when SignGuard issued it, keyed by its verification code."""

    __tablename__ = "signature_seals"
    code: Mapped[str] = mapped_column(String(20), primary_key=True)
    version_id: Mapped[int | None] = mapped_column(Integer)
    sender_email: Mapped[str] = mapped_column(String(320))
    # Visible text, normalised (lower case, single spaces), one line per row of the signature.
    text: Mapped[str] = mapped_column(Text)
    text_sha256: Mapped[str] = mapped_column(String(64))
    seal: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class SignatureEvent(Base):
    """One signature served to a real email (add-in or compose page). Used for analytics."""

    __tablename__ = "signature_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    employee_email: Mapped[str] = mapped_column(String(320), index=True)
    department: Mapped[str] = mapped_column(String(200), default="")
    template_name: Mapped[str] = mapped_column(String(200), default="")
    policy_name: Mapped[str] = mapped_column(String(200), default="")
    recipient_type: Mapped[str] = mapped_column(String(10), default="")
    message_type: Mapped[str] = mapped_column(String(10), default="")
    campaign_id: Mapped[int | None] = mapped_column(Integer)
    disclaimers: Mapped[int] = mapped_column(Integer, default=0)
    on_behalf: Mapped[bool] = mapped_column(Boolean, default=False)
    # Where the request came from: "outlook" (the add-in in a real mailbox) or "simulator" (the admin
    # web's Outlook preview). Rows from before this column existed are "unknown". Usage figures count
    # only "outlook", so a test in the simulator never looks like Outlook adoption.
    source: Mapped[str] = mapped_column(String(20), default="outlook", server_default="unknown")


class Deployment(Base):
    __tablename__ = "deployments"
    id: Mapped[int] = mapped_column(primary_key=True)
    # google_workspace | microsoft_365
    target: Mapped[str] = mapped_column(String(30))
    # all | department | people
    scope: Mapped[str] = mapped_column(String(20), default="all")
    scope_value: Mapped[str] = mapped_column(String(2000), default="")
    # live (calls the provider) | simulated (provider not configured: renders only)
    mode: Mapped[str] = mapped_column(String(12), default="simulated")
    # queued | running | completed | partial | failed
    status: Mapped[str] = mapped_column(String(12), default="queued")
    total: Mapped[int] = mapped_column(Integer, default=0)
    succeeded: Mapped[int] = mapped_column(Integer, default=0)
    failed: Mapped[int] = mapped_column(Integer, default=0)
    notes: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[str] = mapped_column(String(320))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)


class DeploymentItem(Base):
    __tablename__ = "deployment_items"
    id: Mapped[int] = mapped_column(primary_key=True)
    deployment_id: Mapped[int] = mapped_column(ForeignKey("deployments.id"), index=True)
    employee_email: Mapped[str] = mapped_column(String(320))
    # ok | failed | skipped
    status: Mapped[str] = mapped_column(String(10))
    message: Mapped[str] = mapped_column(String(1000), default="")
    template_name: Mapped[str] = mapped_column(String(200), default="")
    html: Mapped[str] = mapped_column(Text, default="")


class Setting(Base):
    """Small key/value store for automation switches (no secrets: those stay in environment variables)."""

    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[str] = mapped_column(Text, default="")
    updated_by: Mapped[str] = mapped_column(String(320), default="system")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Asset(Base):
    """An image uploaded in SignGuard (logo, banner), served publicly at /img/<id> so email apps can load it."""

    __tablename__ = "assets"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    filename: Mapped[str] = mapped_column(String(200))
    content_type: Mapped[str] = mapped_column(String(50))
    size: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64))
    data: Mapped[bytes] = mapped_column(LargeBinary)
    created_by: Mapped[str] = mapped_column(String(320))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class FeedbackResponse(Base):
    """A recipient's answer to a signature's feedback question (Great / OK / Poor)."""

    __tablename__ = "feedback_responses"
    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    sender_email: Mapped[str] = mapped_column(String(320), index=True)
    department: Mapped[str] = mapped_column(String(200), default="")
    rating: Mapped[str] = mapped_column(String(10))
    comment: Mapped[str] = mapped_column(String(500), default="")
    # Keyed hash of the responder's network address, only to ignore repeats; not reversible.
    source_hash: Mapped[str] = mapped_column(String(64), default="")



class OccasionTemplate(Base):
    """A reusable occasion message: subject and message (with {{placeholders}}), plus the signature,
    greeting image and button that go with it. Used only once approved, by the people it's shared with."""

    __tablename__ = "occasion_templates"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    # One of occasions.OCCASIONS (birthday, work_anniversary, festival, ...).
    occasion: Mapped[str] = mapped_column(String(40), index=True)
    tone: Mapped[str] = mapped_column(String(20), default="warm")
    language: Mapped[str] = mapped_column(String(40), default="English")
    subject: Mapped[str] = mapped_column(String(300), default="")
    message: Mapped[str] = mapped_column(Text, default="")
    # Other wordings to choose from: JSON list of {"subject": ..., "message": ...}.
    variants: Mapped[str] = mapped_column(Text, default="[]", server_default="[]")
    # A signature (Templates) to use under this message instead of the usual one; must be live.
    signature_template_id: Mapped[int | None] = mapped_column(ForeignKey("templates.id"))
    image_url: Mapped[str] = mapped_column(String(500), default="")
    image_alt: Mapped[str] = mapped_column(String(200), default="")
    cta_text: Mapped[str] = mapped_column(String(60), default="")
    cta_url: Mapped[str] = mapped_column(String(500), default="")
    # Who may use it: comma-separated departments and/or people; both empty = everyone.
    departments: Mapped[str] = mapped_column(String(1000), default="")
    people: Mapped[str] = mapped_column(Text, default="")
    # draft | pending | approved | rejected
    status: Mapped[str] = mapped_column(String(10), default="draft")
    decision_note: Mapped[str] = mapped_column(String(500), default="")
    created_by: Mapped[str] = mapped_column(String(320))
    updated_by: Mapped[str] = mapped_column(String(320), default="")
    submitted_by: Mapped[str] = mapped_column(String(320), default="")
    decided_by: Mapped[str] = mapped_column(String(320), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime)


class OccasionDay(Base):
    """A festival or company day in the occasion calendar, entered by HR."""

    __tablename__ = "occasion_days"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    # festival | announcement | any other occasion key
    occasion: Mapped[str] = mapped_column(String(40), default="festival")
    day: Mapped[date] = mapped_column(Date, index=True)
    # Every year on the same date (e.g. New Year), or only on `day` (festivals that move).
    yearly: Mapped[bool] = mapped_column(Boolean, default=False)
    # Comma-separated countries; empty = everyone.
    countries: Mapped[str] = mapped_column(String(500), default="")
    # The office is closed (public holiday): automatic emails follow each rule's holiday setting.
    is_holiday: Mapped[bool] = mapped_column(Boolean, default=False, server_default=sa_false())
    template_id: Mapped[int | None] = mapped_column(ForeignKey("occasion_templates.id"))
    created_by: Mapped[str] = mapped_column(String(320))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class OccasionSchedule(Base):
    """HR asks someone to send an occasion message on a day. Nothing is sent by SignGuard: on the day the
    prepared message waits in that person's Outlook panel for them to review, edit and send themselves."""

    __tablename__ = "occasion_schedules"
    id: Mapped[int] = mapped_column(primary_key=True)
    template_id: Mapped[int] = mapped_column(ForeignKey("occasion_templates.id"))
    sender_email: Mapped[str] = mapped_column(String(320), index=True)
    day: Mapped[date] = mapped_column(Date, index=True)
    # The person the message is about (birthday, promotion...), if they're in the directory.
    honoree_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id"))
    # Otherwise (a customer, a team) just a name.
    honoree_name: Mapped[str] = mapped_column(String(200), default="")
    recipients: Mapped[str] = mapped_column(String(2000), default="")
    note: Mapped[str] = mapped_column(String(500), default="")
    # scheduled | used | dismissed
    status: Mapped[str] = mapped_column(String(10), default="scheduled")
    created_by: Mapped[str] = mapped_column(String(320))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    done_at: Mapped[datetime | None] = mapped_column(DateTime)


class PromptRun(Base):
    """One prompt someone ran in the prompt library: what they asked for and the wordings that came back.
    Their history to reuse, and their favourites (starred runs)."""

    __tablename__ = "prompt_runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    employee_email: Mapped[str] = mapped_column(String(320), index=True)
    # One of occasions.OCCASIONS; "custom" when the person wrote the prompt themselves.
    occasion: Mapped[str] = mapped_column(String(40))
    tone: Mapped[str] = mapped_column(String(20), default="warm")
    language: Mapped[str] = mapped_column(String(40), default="English")
    prompt: Mapped[str] = mapped_column(Text, default="")
    notes: Mapped[str] = mapped_column(String(500), default="")
    # "claude" or "built-in"
    engine: Mapped[str] = mapped_column(String(20), default="built-in")
    # JSON list of {"subject": ..., "message": ...}
    variants: Mapped[str] = mapped_column(Text, default="[]")
    favourite: Mapped[bool] = mapped_column(Boolean, default=False, server_default=sa_false())
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class OccasionFavourite(Base):
    """An occasion template someone starred, so it's listed first for them."""

    __tablename__ = "occasion_favourites"
    employee_email: Mapped[str] = mapped_column(String(320), primary_key=True)
    template_id: Mapped[int] = mapped_column(ForeignKey("occasion_templates.id"), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class SavedBlock(Base):
    """A reusable part of a freeform signature (a contact card, a logo with a line, a social row), saved
    once and dropped into any signature. Inserting copies it: later changes to the block don't touch
    signatures that already use it, so nothing changes without that signature's own approval."""

    __tablename__ = "saved_blocks"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    # JSON list of freeform nodes, positioned from the block's top-left corner.
    nodes: Mapped[str] = mapped_column(Text)
    w: Mapped[int] = mapped_column(Integer)
    h: Mapped[int] = mapped_column(Integer)
    created_by: Mapped[str] = mapped_column(String(320))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class SentEmail(Base):
    """An email SignGuard sent itself (through Microsoft Graph, from the sender's own mailbox).
    sent = Microsoft accepted it for delivery; failed = refused, with Microsoft's reason, and can be retried.
    The body is kept only while it may need a retry, then cleared."""

    __tablename__ = "sent_emails"
    id: Mapped[int] = mapped_column(primary_key=True)
    sender_email: Mapped[str] = mapped_column(String(320), index=True)
    recipients: Mapped[str] = mapped_column(String(4000))
    cc: Mapped[str] = mapped_column(String(4000), default="")
    subject: Mapped[str] = mapped_column(String(300))
    body_html: Mapped[str] = mapped_column(Text, default="")
    # occasion (from the prompt library) | campaign | test
    source: Mapped[str] = mapped_column(String(20), default="occasion")
    template_id: Mapped[int | None] = mapped_column(Integer)
    run_id: Mapped[int | None] = mapped_column(Integer)
    signature_name: Mapped[str] = mapped_column(String(200), default="")
    verification_code: Mapped[str] = mapped_column(String(20), default="")
    # sending | sent | failed | held (waiting for an admin to approve this email) | cancelled
    status: Mapped[str] = mapped_column(String(10), default="sending", index=True)
    # A passing failure (Microsoft busy, network) is tried again automatically at this time.
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime)
    # The automatic-email rule that sent it, if any.
    rule_id: Mapped[int | None] = mapped_column(Integer, index=True)
    error: Mapped[str] = mapped_column(String(1000), default="")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    request_id: Mapped[str] = mapped_column(String(100), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime)


class AutoSendRule(Base):
    """An automatic email: birthdays or work anniversaries (sent on the day from one company mailbox to the
    person), or meeting reminders (read from Outlook calendars, sent from the organiser to each attendee a set
    number of hours before). An admin approves a rule once; after that SignGuard sends on its own. Changing an
    approved rule makes it a draft again, so nothing new goes out without approval."""

    __tablename__ = "auto_send_rules"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    # birthday | work_anniversary | wedding_anniversary | festival | promotion | onboarding | achievement |
    # farewell | custom_event | meeting_reminder | scheduled
    kind: Mapped[str] = mapped_column(String(30))
    # The wording: an approved occasion template ("template"), or generated from the prompt library ("prompt").
    content_mode: Mapped[str] = mapped_column(String(10), default="template", server_default="template")
    template_id: Mapped[int | None] = mapped_column(ForeignKey("occasion_templates.id"))
    prompt_occasion: Mapped[str] = mapped_column(String(40), default="", server_default="")
    prompt_text: Mapped[str] = mapped_column(Text, default="", server_default="")
    tone: Mapped[str] = mapped_column(String(20), default="warm", server_default="warm")
    language: Mapped[str] = mapped_column(String(40), default="English", server_default="English")
    subject_hint: Mapped[str] = mapped_column(String(300), default="", server_default="")
    # Scheduled emails: when, as a cron expression in local time (daily 12 PM = "0 12 * * *"), and between which dates.
    recurrence: Mapped[str] = mapped_column(String(10), default="", server_default="")
    cron: Mapped[str] = mapped_column(String(100), default="", server_default="")
    start_date: Mapped[date | None] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date)
    # Who gets it: person | person_cc_manager | team | everyone | list (recipients below).
    recipient_mode: Mapped[str] = mapped_column(String(20), default="person", server_default="person")
    recipients: Mapped[str] = mapped_column(Text, default="", server_default="")
    cc: Mapped[str] = mapped_column(String(2000), default="", server_default="")
    # Who it comes from: mailbox (sender_email) | manager (the person's manager) | organiser (meetings).
    sender_mode: Mapped[str] = mapped_column(String(10), default="mailbox", server_default="mailbox")
    # An official live signature to use instead of the sender's usual one; never changed by the occasion.
    signature_template_id: Mapped[int | None] = mapped_column(ForeignKey("templates.id"))
    # once: approve the rule, then it sends on its own | each: every email waits for an admin's approval.
    approval: Mapped[str] = mapped_column(String(10), default="once", server_default="once")
    # On a weekend or company holiday: send | skip | next (next working day) | previous (working day before).
    holiday_rule: Mapped[str] = mapped_column(String(10), default="send", server_default="send")
    weekend_days: Mapped[str] = mapped_column(String(20), default="5,6", server_default="5,6")
    # When it was last switched on: scheduled times before this are never sent late.
    enabled_at: Mapped[datetime | None] = mapped_column(DateTime)
    # Birthdays and anniversaries: the company mailbox they come from (must be a person in SignGuard).
    sender_email: Mapped[str] = mapped_column(String(320), default="")
    # Birthdays and anniversaries: local time of day to send, and the offset from UTC (India: +330 minutes).
    send_time: Mapped[str] = mapped_column(String(5), default="09:00")
    utc_offset_minutes: Mapped[int] = mapped_column(Integer, default=330)
    # Meeting reminders: hours before the start; only to attendees outside the company, or to everyone.
    hours_before: Mapped[int] = mapped_column(Integer, default=24)
    external_only: Mapped[bool] = mapped_column(Boolean, default=True)
    # Whose birthdays / whose meetings: comma-separated departments; empty = everyone.
    departments: Mapped[str] = mapped_column(String(1000), default="")
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    # draft | pending | approved | rejected
    status: Mapped[str] = mapped_column(String(10), default="draft")
    decision_note: Mapped[str] = mapped_column(String(500), default="")
    created_by: Mapped[str] = mapped_column(String(320))
    updated_by: Mapped[str] = mapped_column(String(320), default="")
    decided_by: Mapped[str] = mapped_column(String(320), default="")
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime)
    last_error: Mapped[str] = mapped_column(String(1000), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class AutoSend(Base):
    """One automatic email per rule and occasion (a birthday in a year, one reminder per meeting and attendee).
    The unique key is written before sending, so no email is ever sent twice, even by two servers at once."""

    __tablename__ = "auto_sends"
    __table_args__ = (UniqueConstraint("rule_id", "key", name="uq_auto_sends_rule_key"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    rule_id: Mapped[int] = mapped_column(ForeignKey("auto_send_rules.id"), index=True)
    key: Mapped[str] = mapped_column(String(300))
    sent_email_id: Mapped[int | None] = mapped_column(ForeignKey("sent_emails.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class PersonEvent(Base):
    """A moment HR records for a person (a promotion, a first day, an achievement, a farewell, anything custom).
    Automatic emails for these kinds go out on the day."""

    __tablename__ = "person_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), index=True)
    # promotion | onboarding | achievement | farewell | custom_event
    occasion: Mapped[str] = mapped_column(String(30))
    day: Mapped[date] = mapped_column(Date, index=True)
    # Shown in the message as {{event_note}} (e.g. "Senior Engineer", "Best Customer Award").
    note: Mapped[str] = mapped_column(String(300), default="")
    created_by: Mapped[str] = mapped_column(String(320))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Client(Base):
    """A client or partner whose branding approved people may use in a client-specific signature. Only admins
    manage clients and their logos."""

    __tablename__ = "clients"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200), unique=True)
    # Comma-separated email domains of the client (subdomains count). A client signature is used only when
    # every outside recipient is at one of them.
    domains: Mapped[str] = mapped_column(String(1000), default="")
    logo_url: Mapped[str] = mapped_column(String(500), default="")
    color: Mapped[str] = mapped_column(String(9), default="")
    website: Mapped[str] = mapped_column(String(300), default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_by: Mapped[str] = mapped_column(String(320))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class ClientAssignment(Base):
    """A person working for a client: project, the designation approved for that client, optional contact
    details, dates and the client-specific signature. Changes nothing in their employee profile. Usable only
    once approved, and only between its dates."""

    __tablename__ = "client_assignments"
    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), index=True)
    template_id: Mapped[int] = mapped_column(ForeignKey("templates.id"))
    project: Mapped[str] = mapped_column(String(200), default="")
    designation: Mapped[str] = mapped_column(String(200), default="")
    # Shown instead of the person's own, for this client only (e.g. a client mailbox or project phone).
    email: Mapped[str] = mapped_column(String(320), default="")
    phone: Mapped[str] = mapped_column(String(50), default="")
    starts_on: Mapped[date] = mapped_column(Date)
    ends_on: Mapped[date | None] = mapped_column(Date)
    # Used by itself whenever every outside recipient is at the client (otherwise only when picked).
    auto_use: Mapped[bool] = mapped_column(Boolean, default=True)
    # pending | approved | rejected | revoked
    status: Mapped[str] = mapped_column(String(10), default="pending")
    note: Mapped[str] = mapped_column(String(500), default="")
    decision_note: Mapped[str] = mapped_column(String(500), default="")
    created_by: Mapped[str] = mapped_column(String(320))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    decided_by: Mapped[str] = mapped_column(String(320), default="")
    decided_at: Mapped[datetime | None] = mapped_column(DateTime)
