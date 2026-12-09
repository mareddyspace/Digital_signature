"""Signature import, export and design protection.

Import: HTML or Outlook signature files (.htm, or the zip of an Outlook "Signatures" folder with its
<name>_files images) are cleaned to email-safe HTML: scripts, styles, forms, event handlers, unsafe links,
Word/Outlook markup (mso- styles, <o:p>, conditional comments) are removed and every removal is listed.
Pictures in the zip or embedded as data: are stored in SignGuard and linked by https, because email apps
don't show local files. The importer's own details can be turned into placeholders ({{name}}, {{email}}...)
so the signature works for everyone, and the result is converted into designer elements where possible.

Export: a signature as an HTML page, an Outlook signature file (.htm, with a plain-text .txt beside it in a
zip, the format Outlook keeps in its Signatures folder), plain text, or SignGuard JSON for re-import.

Protection: what someone who isn't a full admin may not change in a signature that has an approved version.
Enforced by the server when a template is saved, not only greyed out in the designer.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import html as htmllib
import io
import json
import re
import zipfile
from html.parser import HTMLParser
from typing import Any

# ---------------------------------------------------------------- cleaning

ALLOWED_TAGS = {
    "table", "tbody", "thead", "tfoot", "tr", "td", "th", "a", "img", "span", "div", "p", "br", "b", "strong",
    "i", "em", "u", "font", "hr", "small", "sup", "sub", "center", "h1", "h2", "h3", "h4", "ul", "ol", "li",
}
VOID = {"br", "img", "hr"}
# Dropped with everything inside them.
DROP_WITH_CONTENT = {
    "script", "style", "iframe", "object", "embed", "form", "input", "button", "select", "textarea", "svg", "math",
    "noscript", "template", "head", "title", "meta", "link", "xml", "frame", "frameset", "applet", "audio", "video",
    "canvas", "base",
}
ALLOWED_ATTRS = {
    "href", "src", "alt", "width", "height", "style", "align", "valign", "bgcolor", "border", "cellpadding",
    "cellspacing", "colspan", "rowspan", "title", "color", "face", "size",
}
BAD_CSS = re.compile(r"(expression\s*\(|javascript:|behavior\s*:|-moz-binding|@import|url\s*\()", re.I)
POSITION = re.compile(r"position\s*:\s*(fixed|absolute|sticky)", re.I)
PLACEHOLDER = re.compile(r"^\{\{\w+\}\}$")
MAX_IMPORT_BYTES = 2 * 1024 * 1024


def _safe_url(value: str, *, image: bool = False) -> str:
    v = (value or "").strip()
    if PLACEHOLDER.match(v):
        return v
    low = v.lower()
    if image:
        return v if low.startswith("https://") or low.startswith("http://") else ""
    if low.startswith(("https://", "http://", "mailto:", "tel:")):
        return v
    return ""


def _clean_style(style: str, removed: set[str]) -> str:
    out = []
    for decl in style.split(";"):
        if ":" not in decl:
            continue
        prop, _, val = decl.partition(":")
        prop, val = prop.strip().lower(), val.strip()
        if not prop or not val:
            continue
        if prop.startswith("mso-") or prop.startswith("-ms-"):
            removed.add("Word/Outlook-only styles (mso-)")
            continue
        if BAD_CSS.search(val) or BAD_CSS.search(prop):
            removed.add("unsafe CSS (expressions, url(), imports)")
            continue
        if POSITION.search(f"{prop}:{val}"):
            removed.add("fixed or absolute positioning")
            continue
        out.append(f"{prop}:{val}")
    return ";".join(out) + (";" if out else "")


class _Cleaner(HTMLParser):
    def __init__(self, images: dict[str, str]):
        super().__init__(convert_charrefs=False)
        self.out: list[str] = []
        self.removed: set[str] = set()
        self.warnings: set[str] = set()
        self.skip = 0  # inside a dropped element
        self.images = images  # local file name (lower) -> https URL
        self.open: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if self.skip:
            if tag in DROP_WITH_CONTENT and tag not in VOID:
                self.skip += 1
            return
        if tag in DROP_WITH_CONTENT:
            self.removed.add(f"<{tag}> elements")
            if tag not in ("meta", "link", "base", "input"):
                self.skip = 1
            return
        if ":" in tag:  # <o:p>, <v:shape>, <w:...>: Word markup
            self.removed.add("Word/Outlook markup (<o:p>, VML)")
            return
        if tag not in ALLOWED_TAGS:
            if tag not in ("html", "body"):
                self.removed.add(f"<{tag}> tags (their text is kept)")
            return
        kept = []
        for name, value in attrs:
            name = name.lower()
            value = value or ""
            if name.startswith("on"):
                self.removed.add("event handlers (onclick, onload...)")
                continue
            if name == "class" or name == "id" or name.startswith("data-"):
                self.removed.add("classes and ids (styles are kept inline)")
                continue
            if name not in ALLOWED_ATTRS:
                continue
            if name == "href":
                safe = _safe_url(value)
                if not safe:
                    self.removed.add("links that aren't http(s), mailto or tel")
                    continue
                value = safe
            elif name == "src":
                value = self._image(value)
                if not value:
                    continue
            elif name == "style":
                value = _clean_style(value, self.removed)
                if not value:
                    continue
            kept.append(f'{name}="{htmllib.escape(htmllib.unescape(value), quote=True)}"')
        if tag == "img" and not any(k.startswith("src=") for k in kept):
            self.warnings.add("a picture without a usable web address was left out")
            return
        if tag == "img" and not any(k.startswith("alt=") for k in kept):
            kept.append('alt=""')
            self.warnings.add("pictures without alt text were given an empty one; add a description")
        self.out.append(f"<{tag}{(' ' + ' '.join(kept)) if kept else ''}>")
        if tag not in VOID:
            self.open.append(tag)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        if tag.lower() not in VOID and self.open and self.open[-1] == tag.lower():
            self.handle_endtag(tag)

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if self.skip:
            if tag in DROP_WITH_CONTENT:
                self.skip -= 1
            return
        if tag not in ALLOWED_TAGS or tag in VOID:
            return
        if tag in self.open:
            while self.open:
                t = self.open.pop()
                self.out.append(f"</{t}>")
                if t == tag:
                    break

    def handle_data(self, data: str) -> None:
        if not self.skip:
            self.out.append(htmllib.escape(htmllib.unescape(data), quote=False))

    def handle_entityref(self, name: str) -> None:
        if not self.skip:
            self.out.append(f"&{name};")

    def handle_charref(self, name: str) -> None:
        if not self.skip:
            self.out.append(f"&#{name};")

    def handle_comment(self, data: str) -> None:
        if data.strip() in ("sg:banner", "sg:disclaimer"):
            self.out.append(f"<!--{data.strip()}-->")
        elif not self.skip:
            self.removed.add("comments and Outlook conditional blocks")

    def unknown_decl(self, data: str) -> None:
        self.removed.add("comments and Outlook conditional blocks")

    def _image(self, src: str) -> str:
        s = (src or "").strip()
        if PLACEHOLDER.match(s):
            return s
        low = s.lower()
        if low.startswith("https://"):
            return s
        if low.startswith("http://"):
            self.warnings.add("pictures linked with http:// may be blocked by Outlook; use https://")
            return s
        if low.startswith("cid:"):
            self.removed.add("embedded cid: pictures (they only work inside one email)")
            return ""
        key = s.replace("\\", "/").split("/")[-1].lower()
        if key in self.images:
            return self.images[key]
        if low.startswith("data:"):
            return self.images.get(s[:120], "")
        self.removed.add("pictures pointing to files on a computer")
        return ""

    def result(self) -> str:
        while self.open:
            self.out.append(f"</{self.open.pop()}>")
        text = "".join(self.out)
        text = re.sub(r"\n\s*\n+", "\n", text)
        return text.strip()


DATA_URI = re.compile(r'src\s*=\s*["\'](data:image/(png|jpe?g|gif);base64,([A-Za-z0-9+/=\s]+))["\']', re.I)


def clean(source: str, images: dict[str, str] | None = None) -> tuple[str, list[str], list[str]]:
    """(email-safe HTML, what was removed, warnings)."""
    c = _Cleaner(images or {})
    body = re.search(r"<body\b[^>]*>(.*)</body>", source, re.S | re.I)
    c.feed(body.group(1) if body else source)
    c.close()
    for tag in ("script", "style"):  # often in <head>, which is dropped whole: still say so
        if re.search(rf"<{tag}\b", source, re.I):
            c.removed.add(f"<{tag}> elements")
    out = c.result()
    if "<svg" in source.lower():
        c.warnings.add("SVG pictures were removed: Outlook doesn't show them. Upload a PNG instead")
    return out, sorted(c.removed), sorted(c.warnings)


def data_images(source: str) -> list[tuple[str, bytes]]:
    """Pictures embedded in the HTML as data: URIs: (the first 120 characters as a key, the bytes)."""
    found = []
    for m in DATA_URI.finditer(source):
        try:
            found.append((m.group(1)[:120], base64.b64decode(re.sub(r"\s", "", m.group(3)), validate=True)))
        except (binascii.Error, ValueError):
            continue
    return found


def read_upload(filename: str, data: bytes) -> tuple[str, dict[str, bytes], str]:
    """(the signature's HTML, pictures by file name, the signature's name) from a file: .htm/.html, or a zip of
    an Outlook Signatures folder (one <name>.htm plus <name>_files/), or a SignGuard JSON export."""
    if len(data) > MAX_IMPORT_BYTES:
        raise ValueError("The file is larger than 2 MB")
    name = re.sub(r"\.(html?|zip|json|txt)$", "", filename.rsplit("/", 1)[-1], flags=re.I).strip() or "Imported signature"
    if data[:2] == b"PK":
        try:
            z = zipfile.ZipFile(io.BytesIO(data))
        except zipfile.BadZipFile as exc:
            raise ValueError("The zip file couldn't be opened") from exc
        pages = [i for i in z.infolist() if i.filename.lower().endswith((".htm", ".html")) and not i.is_dir()
                 and "__macosx" not in i.filename.lower()]
        if not pages:
            raise ValueError("The zip has no .htm signature file in it")
        if sum(i.file_size for i in z.infolist()) > 10 * MAX_IMPORT_BYTES:
            raise ValueError("The zip is too large once unpacked")
        page = pages[0]
        pics = {}
        for i in z.infolist():
            if i.filename.lower().endswith((".png", ".jpg", ".jpeg", ".gif")) and i.file_size <= 512 * 1024:
                pics[i.filename.replace("\\", "/").split("/")[-1].lower()] = z.read(i)
        return _decode(z.read(page)), pics, page.filename.rsplit("/", 1)[-1].rsplit(".", 1)[0] or name
    return _decode(data), {}, name


def _decode(raw: bytes) -> str:
    if raw.startswith(b"\xff\xfe") or raw.startswith(b"\xfe\xff"):
        return raw.decode("utf-16")
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw[3:].decode("utf-8", "replace")
    m = re.search(rb'charset=["\']?([\w-]+)', raw[:2000], re.I)
    enc = m.group(1).decode() if m else "utf-8"
    try:
        return raw.decode(enc)
    except (LookupError, UnicodeDecodeError):
        return raw.decode("windows-1252", "replace")


def personalise(html: str, person: dict[str, str]) -> tuple[str, list[str]]:
    """The importer's own details replaced by placeholders, so the signature fills in for each person.
    Longest values first, so a full phone number goes before a shorter one inside it."""
    swapped = []
    pairs = sorted(((v.strip(), k) for k, v in person.items() if v and len(v.strip()) >= 3), key=lambda x: -len(x[0]))
    for value, field in pairs:
        variants = {value, htmllib.escape(value, quote=False)}
        hit = False
        for v in variants:
            if v in html:
                html = html.replace(v, "{{" + field + "}}")
                hit = True
        if hit:
            swapped.append(field)
    return html, swapped


def lost_in_conversion(before: str, after: str) -> str:
    """What a redrawn signature is missing compared with the original: pictures, links or words."""
    srcs = lambda h: set(re.findall(r'<img\b[^>]*\bsrc="([^"]+)"', h, re.I))
    hrefs = lambda h: set(re.findall(r'<a\b[^>]*\bhref="([^"]+)"', h, re.I))
    words = lambda h: set(re.findall(r"[\w@.+{}-]{3,}", htmllib.unescape(re.sub(r"<[^>]+>", " ", h)).lower()))
    lost = []
    if srcs(before) - srcs(after):
        lost.append("pictures")
    if hrefs(before) - hrefs(after):
        lost.append("links")
    if words(before) - words(after):
        lost.append("text")
    return " and ".join(lost)


def fingerprint(html: str) -> str:
    """Same signature, whatever the spacing: used to stop the same signature being imported twice."""
    return hashlib.sha256(re.sub(r"\s+", "", html or "").lower().encode()).hexdigest()


# ---------------------------------------------------------------- export

def page(html: str, title: str) -> str:
    """A complete HTML file that opens in a browser and pastes cleanly into Outlook, Gmail and others."""
    return ("<!DOCTYPE html>\n<html><head><meta charset=\"utf-8\">"
            f"<title>{htmllib.escape(title)}</title></head>\n<body style=\"margin:0;padding:16px;\">\n{html}\n</body></html>\n")


def outlook_htm(html: str, title: str) -> str:
    """Outlook's signature file: an HTML page whose charset Outlook can read. Kept as a file named after the
    signature in %APPDATA%\\Microsoft\\Signatures (classic Outlook), or pasted in Settings > Signatures."""
    return ("<html xmlns:o=\"urn:schemas-microsoft-com:office:office\"><head>"
            "<meta http-equiv=\"Content-Type\" content=\"text/html; charset=utf-8\">"
            f"<title>{htmllib.escape(title)}</title></head>\n<body lang=\"EN-US\">\n{html}\n</body></html>\n")


def plain_text(html: str) -> str:
    """The signature as plain text, for plain-text emails and Outlook's .txt file."""
    t = re.sub(r"(?is)<(script|style).*?</\1>", "", html or "")
    t = re.sub(r"(?i)<br\s*/?>|</(tr|p|div|h\d|li)>", "\n", t)
    t = re.sub(r'(?i)<a\b[^>]*href="(https?://[^"]+)"[^>]*>(.*?)</a>',
               lambda m: m.group(2) if m.group(1).rstrip("/").split("//")[-1] in re.sub("<[^>]+>", "", m.group(2)) else f"{m.group(2)} ({m.group(1)})", t)
    t = re.sub(r"<[^>]+>", " ", t)
    t = htmllib.unescape(t).replace("\xa0", " ")
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in t.splitlines()]
    out, blank = [], False
    for ln in lines:
        if ln:
            out.append(ln)
            blank = False
        elif not blank and out:
            out.append("")
            blank = True
    return "\n".join(out).strip() + "\n"


def safe_filename(name: str) -> str:
    return re.sub(r"[^\w .-]+", "", name or "signature").strip()[:80] or "signature"


def outlook_zip(entries: list[tuple[str, str]]) -> bytes:
    """A zip of Outlook signature files: <name>.htm and <name>.txt for each (name, html)."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        seen: dict[str, int] = {}
        for name, html in entries:
            base = safe_filename(name)
            seen[base] = seen.get(base, 0) + 1
            if seen[base] > 1:
                base = f"{base} ({seen[base]})"
            z.writestr(f"{base}.htm", outlook_htm(html, name))
            z.writestr(f"{base}.txt", plain_text(html))
    return buf.getvalue()


# ---------------------------------------------------------------- protection

# Elements that carry brand assets or mandatory information: once a signature has an approved version,
# only a full admin may remove or change them.
PROTECTED_TYPES = ("logo", "disclaimer", "verification", "banner")
PROTECTED_SETTINGS = ("font", "accent", "text_color")


def _items(design: dict | None) -> dict[str, dict]:
    if not isinstance(design, dict):
        return {}
    items = design.get("nodes") if design.get("mode") == "freeform" else design.get("blocks")
    return {str(b.get("id")): b for b in (items or []) if isinstance(b, dict)}


def protection_problems(approved: dict | None, new: dict | None) -> list[str]:
    """What a non-admin change would break, comparing the new design with the approved one (both normalised).
    Locked elements (props.locked) and brand elements must stay exactly as approved; brand font and colours
    must not change; and the design can't be swapped for hand-written HTML."""
    if not approved:
        return []
    if new is None:
        return ["This signature has an approved design; only an admin can replace it with hand-written HTML"]
    problems = []
    old_items, new_items = _items(approved), _items(new)
    for bid, b in old_items.items():
        locked = bool((b.get("props") or {}).get("locked"))
        if not (locked or b.get("type") in PROTECTED_TYPES):
            continue
        label = (b.get("props") or {}).get("label_text") or b.get("type")
        now = new_items.get(bid)
        if now is None:
            problems.append(f"The {label} element is protected and can't be removed")
        elif json.dumps(now, sort_keys=True) != json.dumps(b, sort_keys=True):
            problems.append(f"The {label} element is {'locked' if locked else 'a protected brand element'} and can't be changed")
    old_s, new_s = approved.get("settings") or {}, new.get("settings") or {}
    for k in PROTECTED_SETTINGS:
        if k in old_s and old_s.get(k) != new_s.get(k):
            problems.append({"font": "The brand font", "accent": "The brand colour", "text_color": "The text colour"}[k]
                            + " is protected; ask an admin to change it")
    return problems


def locked_ids(design: dict | None) -> list[str]:
    return [bid for bid, b in _items(design).items() if (b.get("props") or {}).get("locked") or b.get("type") in PROTECTED_TYPES]


def as_json(name: str, description: str, html: str, design: Any) -> str:
    return json.dumps({"signguard": 1, "name": name, "description": description or "", "html": html, "design": design},
                      indent=2)
