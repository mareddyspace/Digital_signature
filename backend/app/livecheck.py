"""Live signature check: the signature as one real person sends it, checked the way an email app will see it.

The brand checks (compliance.py) read the template. This reads the finished signature and the things it
points to: every picture is opened (SignGuard's own uploads straight from the database, others over https)
to find broken or missing images, stretched logos, blurry or heavy pictures and logos that disappear in dark
mode; every link is requested to find dead ones; icon sizes are compared; empty space is measured; and the
person's own details are checked (missing title or phone, malformed numbers, an address on another domain).

Every finding names the exact picture, link or field, says why it matters and how to fix it. Nothing is
scored from guesses: a check that couldn't run (a site that doesn't answer) is reported as "couldn't check".
"""
from __future__ import annotations

import html as htmllib
import io
import re
from typing import Any, Callable
from urllib.parse import urlparse

IMG = re.compile(r"<img\b[^>]*>", re.I)
ATTR = lambda name: re.compile(rf'\b{name}="([^"]*)"', re.I)  # noqa: E731
HREF = re.compile(r'<a\b[^>]*\bhref="([^"]+)"[^>]*>(.*?)</a>', re.I | re.S)
OWN_IMG = re.compile(r"/img/([0-9a-f]{16,32})\.(?:png|jpe?g|gif)", re.I)
PAD_STYLE = re.compile(r"padding:\s*([\d\spx]+)", re.I)
PHONE_OK = re.compile(r"^\+?[0-9][0-9 ()./-]{6,}$")
EMAIL_OK = re.compile(r"^[^@\s]+@[^@\s]+\.[a-z]{2,}$", re.I)
VAGUE_LINK = {"click here", "here", "link", "more", "read more"}

Fetch = Callable[[str, bool], tuple[int, bytes, str]]  # (url, want_body) -> (status, body, content type)


def default_fetch(url: str, want_body: bool) -> tuple[int, bytes, str]:
    import httpx
    with httpx.Client(timeout=5, follow_redirects=True, headers={"User-Agent": "SignGuard link check"}) as c:
        if not want_body:
            r = c.head(url)
            if r.status_code in (403, 405, 501):  # some sites refuse HEAD
                r = c.get(url)
            return r.status_code, b"", r.headers.get("content-type", "")
        r = c.get(url)
        return r.status_code, r.content[:2_000_000], r.headers.get("content-type", "")


def _issue(severity: str, check: str, message: str, fix: str, where: str = "") -> dict[str, str]:
    return {"severity": severity, "check": check, "message": message, "fix": fix, "where": where}


def _image_facts(data: bytes) -> dict[str, Any] | None:
    try:
        from PIL import Image
        im = Image.open(io.BytesIO(data))
        im.load()
    except Exception:  # noqa: BLE001  not an image the email app could show either
        return None
    facts: dict[str, Any] = {"w": im.width, "h": im.height, "bytes": len(data), "format": im.format}
    if im.mode in ("RGBA", "LA", "P"):
        rgba = im.convert("RGBA")
        small = rgba.resize((min(64, rgba.width), min(64, rgba.height)))
        px = [p for p in small.getdata() if p[3] > 40]
        clear = sum(1 for p in small.getdata() if p[3] <= 40)
        if px and clear > len(small.getdata()) * 0.15:
            dark = sum(1 for r, g, b, _ in px if (0.299 * r + 0.587 * g + 0.114 * b) < 70)
            facts["transparent_dark"] = dark / len(px) > 0.6
    return facts


def check(rendered: str, person: dict[str, str], *, own_image: Callable[[str], bytes | None],
          fetch: Fetch = default_fetch, check_links: bool = True, brand_domain: str = "") -> dict[str, Any]:
    issues: list[dict[str, str]] = []
    checked = {"images": 0, "links": 0}

    # ---- pictures
    icon_sizes: dict[str, set[int]] = {"social": set(), "contact": set()}
    for tag in IMG.findall(rendered):
        src = htmllib.unescape((ATTR("src").search(tag) or [None, ""])[1])
        alt = ATTR("alt").search(tag)
        width = int(ATTR("width").search(tag).group(1)) if ATTR("width").search(tag) else None
        height = int(ATTR("height").search(tag).group(1)) if ATTR("height").search(tag) else None
        short = src.split("?")[0][-60:]
        if "/icons/" in src:
            icon_sizes["contact" if "/icons/glyph/" in src else "social"].add(width or 0)
        if not src:
            issues.append(_issue("critical", "images", "A picture has no address", "Upload the picture again or remove it"))
            continue
        if not src.lower().startswith("https://") and "localhost" not in src:
            issues.append(_issue("warning", "images", "Picture is linked with http://; Outlook may block it", "Use an https:// address", short))
        if alt is None:
            issues.append(_issue("warning", "accessibility", "Picture without alt text: blank when images are blocked, silent for screen readers",
                                 "Give it a short description in its properties", short))
        data: bytes | None
        m = OWN_IMG.search(src)
        if m:
            data = own_image(m.group(1))
            if data is None:
                issues.append(_issue("critical", "images", "Picture is missing from SignGuard (shows as a broken image)",
                                     "Upload it again in the Brand kit or the element's properties", short))
                continue
        elif "/icons/" in src or "/qr/" in src or "/greetings/" in src:
            continue  # drawn by SignGuard itself
        else:
            try:
                status, data, ctype = fetch(src, True)
            except Exception:  # noqa: BLE001
                issues.append(_issue("info", "images", "Couldn't reach this picture to check it", "Open the address in a browser", short))
                continue
            if status >= 400:
                issues.append(_issue("critical", "images", f"Picture is broken (the server answered {status})", "Fix the address or upload the picture to SignGuard", short))
                continue
        checked["images"] += 1
        facts = _image_facts(data or b"")
        if facts is None:
            issues.append(_issue("critical", "images", "The file isn't a picture email apps can show", "Use a PNG or JPEG", short))
            continue
        if width and height and facts["h"]:
            shown, real = width / height, facts["w"] / facts["h"]
            if abs(shown - real) / real > 0.08:
                issues.append(_issue("warning", "proportions", f"Picture is stretched: shown {width}x{height} px but the file is {facts['w']}x{facts['h']} px",
                                     "Set only the width (height follows) or crop the picture to that shape", short))
        if width and facts["w"] < width:
            issues.append(_issue("warning", "images", f"Picture is blurry: the file is {facts['w']} px wide but shown at {width} px",
                                 f"Upload a file at least {width * 2} px wide (sharp on high-resolution screens)", short))
        if facts["bytes"] > 150 * 1024 and not m:
            issues.append(_issue("warning", "images", f"Picture is heavy ({facts['bytes'] // 1024} KB): slow to load in every email",
                                 "Upload it to SignGuard (resized automatically) or compress it below 100 KB", short))
        if facts.get("transparent_dark"):
            issues.append(_issue("warning", "dark_mode", "Dark picture on a transparent background: it disappears in dark mode",
                                 "Upload a light or white version as the Brand kit's light logo, or add a white background", short))
    for kind, sizes in icon_sizes.items():
        sizes.discard(0)
        if len(sizes) > 1:
            issues.append(_issue("warning", "icons", f"{kind.capitalize()} icons are different sizes ({', '.join(f'{s} px' for s in sorted(sizes))})",
                                 "Use one size for all of them", kind))

    # ---- links
    seen: set[str] = set()
    for href, text in HREF.findall(rendered):
        href = htmllib.unescape(href.strip())
        label = re.sub(r"<[^>]+>", "", text).strip().lower()
        if label in VAGUE_LINK:
            issues.append(_issue("info", "accessibility", f'Link text "{label}" says nothing about where it goes', "Use words that name the destination", href[:60]))
        if href in seen:
            continue
        seen.add(href)
        low = href.lower()
        if low.startswith("mailto:"):
            if not EMAIL_OK.match(href[7:].split("?")[0]):
                issues.append(_issue("critical", "links", "Email link with an invalid address", "Correct the address", href[:60]))
            continue
        if low.startswith("tel:"):
            if len(re.sub(r"\D", "", href)) < 7:
                issues.append(_issue("critical", "links", "Phone link with too few digits", "Correct the number", href[:60]))
            continue
        if not low.startswith(("http://", "https://")):
            issues.append(_issue("critical", "links", "Link that goes nowhere", "Give it a full https:// address", href[:60]))
            continue
        if not check_links or "localhost" in low:
            continue
        try:
            status, _, _ = fetch(href, False)
        except Exception:  # noqa: BLE001
            issues.append(_issue("info", "links", "Couldn't reach this link to check it", "Open it in a browser", href[:60]))
            continue
        checked["links"] += 1
        if status >= 400 and status not in (401, 403, 429, 999):  # 999: LinkedIn refusing robots, not a dead page
            issues.append(_issue("critical", "links", f"Broken link (the site answered {status})", "Correct or remove the link", href[:60]))

    # ---- empty space and size
    gaps = [int(h) for h in re.findall(r"height:\s*(\d+)px;font-size:1px", rendered)]
    if sum(gaps) > 60:
        issues.append(_issue("warning", "whitespace", f"{sum(gaps)} px of empty spacing in total makes the signature look loose",
                             "Remove spacers or reduce 'space above/below'"))
    big_pads = [p for p in PAD_STYLE.findall(rendered) if any(int(x) > 24 for x in re.findall(r"\d+", p))]
    if big_pads:
        issues.append(_issue("info", "whitespace", f"{len(big_pads)} area(s) with more than 24 px of padding", "Reduce the row's inner space"))
    widths = [int(w) for w in re.findall(r"max-width:\s*(\d+)px", rendered)]
    if widths and max(widths) > 650:
        issues.append(_issue("warning", "layout", f"{max(widths)} px wide: it will scroll sideways on phones", "Keep signatures at 600 px or less"))

    # ---- the person's details
    if not person.get("job_title"):
        issues.append(_issue("warning", "details", "No job title for this person", "Fill it in the directory, or in People", "job_title"))
    for field in ("phone", "mobile"):
        v = person.get(field) or ""
        if v and not PHONE_OK.match(v):
            issues.append(_issue("warning", "details", f"The {field} number looks wrong: {v}", "Use international format, e.g. +91 80 4000 1001", field))
    email = person.get("email") or ""
    if email and not EMAIL_OK.match(email):
        issues.append(_issue("critical", "details", f"Email address looks wrong: {email}", "Fix it in the directory", "email"))
    if email and brand_domain and not email.lower().endswith("@" + brand_domain) and not email.lower().endswith("." + brand_domain):
        issues.append(_issue("info", "details", f"Email is on another domain than the website ({brand_domain})", "Check it's the right address", "email"))
    name = person.get("name") or ""
    if name and (name.isupper() or name.islower()) and len(name) > 3:
        issues.append(_issue("info", "details", f"Name is all {'capitals' if name.isupper() else 'lower case'}: {name}", "Fix it in the directory", "name"))

    order = {"critical": 0, "warning": 1, "info": 2}
    issues.sort(key=lambda i: order.get(i["severity"], 3))
    return {"issues": issues, "checked": checked,
            "summary": {s: sum(1 for i in issues if i["severity"] == s) for s in ("critical", "warning", "info")}}


def domain_of(url: str) -> str:
    host = urlparse(url if "://" in url else f"https://{url}").hostname or ""
    return host[4:] if host.startswith("www.") else host
