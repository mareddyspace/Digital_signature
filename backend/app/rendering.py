"""A tiny, safe template language for signatures.

{{field}}              -> the value, HTML-escaped
{{#field}}...{{/field}} -> the block is kept only when the field has a value
Unknown fields render as empty text.
"""
import html
import re

SECTION = re.compile(r"\{\{#(\w+)\}\}(.*?)\{\{/\1\}\}", re.DOTALL)
# {{^field}}...{{/field}}: shown only when the field is empty.
INVERTED = re.compile(r"\{\{\^(\w+)\}\}(.*?)\{\{/\1\}\}", re.DOTALL)
VARIABLE = re.compile(r"\{\{(\w+)\}\}")
MAX_SIGNATURE_CHARS = 30_000  # Outlook's setSignatureAsync limit

FIELDS = (
    "name", "job_title", "department", "phone", "mobile", "email", "company",
    "photo_url", "on_behalf_of", "on_behalf_title", "on_behalf_email",
    "verification_code", "verify_url",
    # Brand kit fields (same for everyone, set in Brand kit)
    "logo_url", "website", "address", "brand_color", "linkedin_url", "twitter_url",
    "facebook_url", "instagram_url", "youtube_url", "website_label",
    # Set per email: which kind it is, and the sender's feedback address.
    "is_new", "is_reply", "feedback_url",
    # QR code images: each person's contact card, and the company website.
    "qr_card_url", "qr_site_url",
    # More about the person: where they work, and details kept in SignGuard.
    "office", "office_location", "city", "country", "pronouns", "credentials", "personal_linkedin", "booking_url",
    # The person's LinkedIn profile, or the company page when they have none.
    "linkedin_link",
    # Icon images uploaded in the Brand kit, one per social network.
    "icon_linkedin", "icon_twitter", "icon_facebook", "icon_instagram", "icon_youtube", "icon_github",
    "icon_whatsapp", "icon_tiktok", "icon_website",
    # Logo versions from the Brand kit.
    "logo_stacked", "logo_icon", "logo_mono", "logo_light", "logo_dark",
    # The person's initials (monogram designs).
    "initials",
    # Changes whenever Brand kit icons change, so email apps fetch the new official icons (?v=...).
    "icon_v",
    # Client-specific signatures (10 Dec 2026): filled in only through an approved client assignment.
    "client_name", "client_logo_url", "client_color", "client_website", "client_website_label", "project",
    "client_designation",
)
TEL_LINK = re.compile(r'href="tel:([^"]*)"', re.I)

BANNER_MARK = "<!--sg:banner-->"
DISCLAIMER_MARK = "<!--sg:disclaimer-->"


def place_extras(rendered: str, banner_html: str = "", disclaimer_html: str = "") -> str:
    """Put the campaign banner and disclaimers where the template has markers, else at the end.

    banner_html and disclaimer_html are built by SignGuard from escaped values, never from user HTML.
    """
    out = rendered
    for mark, extra in ((BANNER_MARK, banner_html), (DISCLAIMER_MARK, disclaimer_html)):
        if mark in out and not extra:
            # Freeform layouts keep a fixed-height box for the banner or disclaimers. With nothing to show, drop
            # the box's height so the email has no empty gap (the stored, sealed template stays as approved).
            out = _empty_slot(mark).sub(lambda m: f'{m.group(1)}>{m.group(2)}', out)
        if mark in out:
            out = out.replace(mark, extra, 1).replace(mark, "")
        elif extra:
            out = f"{out}\n{extra}"
    return out


def _empty_slot(mark: str) -> "re.Pattern[str]":
    # <td valign="top" height="64" style="height:64px;"><table ...><tr><td><!--sg:banner-->
    return re.compile(r'(<td\b[^>]*?)\s+height="\d+"\s+style="height:\d+px;"\s*>((?:\s*<table\b[^>]*>\s*<tr>\s*<td\b[^>]*>){1,3}\s*)'
                      + re.escape(mark))


def render(template_html: str, values: dict[str, str]) -> str:
    values = {**values, "linkedin_link": values.get("linkedin_link") or values.get("personal_linkedin") or values.get("linkedin_url") or ""}

    def section(m: re.Match) -> str:
        return m.group(2) if values.get(m.group(1)) else ""

    # Sections may contain sections, so expand until nothing changes.
    previous = None
    out = template_html
    while previous != out:
        previous, out = out, INVERTED.sub(lambda m: "" if values.get(m.group(1)) else m.group(2), SECTION.sub(section, out))
    out = VARIABLE.sub(lambda m: html.escape(str(values.get(m.group(1), "") or "")), out)
    # Phone links with only digits and "+": "tel:+91 80 4000 1001" doesn't dial everywhere.
    out = TEL_LINK.sub(lambda m: f'href="tel:{re.sub(r"[^0-9+]", "", html.unescape(m.group(1)))}"', out)
    return sized_images(out)


_IMG = re.compile(r"<img\b[^>]*>", re.I)
_OWN_SRC = re.compile(r'(src="[^"]*/img/[0-9a-f]{16,32}\.(?:png|jpe?g))(")', re.I)
_WIDTH = re.compile(r'\bwidth="(\d+)"', re.I)


def sized_images(out: str) -> str:
    """Pictures uploaded to SignGuard are asked for at twice the width they're shown at (sharp on high-density
    screens), not at their full size: a 128 px logo no longer downloads a 1,200 px file in every email."""
    def fix(m: re.Match) -> str:
        tag = m.group(0)
        w = _WIDTH.search(tag)
        if not w or "?" in (_OWN_SRC.search(tag).group(1) if _OWN_SRC.search(tag) else "?"):
            return tag
        want = min(1200, -(-int(w.group(1)) * 2 // 8) * 8)
        return _OWN_SRC.sub(lambda s: f"{s.group(1)}?w={want}{s.group(2)}", tag, count=1)
    return _IMG.sub(fix, out)


def check_template(template_html: str) -> list[str]:
    """Problems that would break the signature in Outlook."""
    problems = []
    if len(template_html) > MAX_SIGNATURE_CHARS:
        problems.append(f"Longer than Outlook's {MAX_SIGNATURE_CHARS} character limit")
    lowered = template_html.lower()
    if "<svg" in lowered:
        problems.append("SVG images are not supported by Outlook signatures")
    if "<style" in lowered or "class=" in lowered:
        problems.append("Use inline style attributes; Outlook ignores <style> blocks and classes")
    if "<script" in lowered:
        problems.append("Scripts are not allowed")
    names = set(VARIABLE.findall(template_html)) | set(SECTION_TAG.findall(template_html))
    for name in sorted(names):
        if name not in FIELDS:
            problems.append(f"Unknown placeholder {{{{{name}}}}}")
    return problems


SECTION_TAG = re.compile(r"\{\{[#^/](\w+)\}\}")
