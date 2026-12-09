"""Freeform signatures: elements placed anywhere, compiled into nested tables for email.

A freeform design:
    {"mode": "freeform",
     "settings": {"width": 560, "font": "...", "font_size": 13, "text_color": "#..", "accent": "#..",
                  "muted": "#..", "background": "", "grid": 8},
     "nodes": [{"id": "n1", "type": "text", "x": 0, "y": 0, "w": 200, "h": 20, "rot": 0, "z": 1,
                "props": {...}, "children": [...]}]}

x/y are px from the top-left of the parent (the signature, a container or a group). Containers and
groups hold children; containers also draw a box (background, border, padding).

Email can't position anything, so compile() cuts the layout into horizontal bands (elements that
share vertical space), then each band into columns, recursively, and writes nested tables with fixed
widths and spacer cells. Text keeps its box's width and wraps. What email can't keep is reported by
problems() and blocks Submit: overlapping elements (except a shape or container behind others, which
becomes their background) and rotated text (rotation is for pictures and shapes only).
"""
from __future__ import annotations

from typing import Any

from . import designer
from .designer import DesignError, color, esc, number

MAX_NODES = 120
MAX_DEPTH = 5
MAX_HEIGHT = 1600
SHAPES = ("rect", "circle", "line")
BOX_TYPES = ("container", "group")
# Rotation survives email only as a rotated picture.
ROTATABLE = ("image", "logo", "photo", "shape", "qr")
FREEFORM_TYPES = (*designer.BLOCK_TYPES, "shape", "container", "group", "table", "qr")
MAX_TABLE = 12  # rows and columns


def is_freeform(design: Any) -> bool:
    return isinstance(design, dict) and design.get("mode") == "freeform"


# ---------------------------------------------------------------- normalize

def _node(n: Any, width: int, depth: int, count: list[int], seen: set[str]) -> dict:
    if not isinstance(n, dict) or n.get("type") not in FREEFORM_TYPES:
        raise DesignError("An element has an unknown type")
    count[0] += 1
    if count[0] > MAX_NODES:
        raise DesignError(f"A signature can have at most {MAX_NODES} elements")
    nid = str(n.get("id") or f"n{count[0]}")[:40]
    if nid in seen:
        nid = f"{nid}-{count[0]}"
    seen.add(nid)
    w = number(n.get("w"), 120, 4, width)
    out = {
        "id": nid,
        "type": n["type"],
        "x": number(n.get("x"), 0, 0, max(0, width - w)),
        "y": number(n.get("y"), 0, 0, MAX_HEIGHT),
        "w": w,
        "h": number(n.get("h"), 20, 1, MAX_HEIGHT),
        "rot": number(n.get("rot"), 0, -180, 180) if n["type"] in ROTATABLE else 0,
        "z": number(n.get("z"), 0, -1000, 1000),
        "props": n.get("props") if isinstance(n.get("props"), dict) else {},
    }
    if n["type"] in BOX_TYPES:
        if depth >= MAX_DEPTH:
            raise DesignError(f"Containers can be nested at most {MAX_DEPTH} deep")
        pad = number(out["props"].get("padding"), 0, 0, 40) if n["type"] == "container" else 0
        inner = max(4, out["w"] - 2 * pad)
        kids = n.get("children") if isinstance(n.get("children"), list) else []
        out["children"] = [_node(c, inner, depth + 1, count, seen) for c in kids]
    return out


def normalize(design: dict) -> dict:
    s = design.get("settings") or {}
    width = number(s.get("width"), 560, 280, 700)
    nodes = design.get("nodes") if isinstance(design.get("nodes"), list) else []
    count, seen = [0], set()
    return {
        "mode": "freeform",
        "settings": {
            "width": width,
            "font": s.get("font") if s.get("font") in designer.SAFE_FONTS else designer.SAFE_FONTS[0],
            "font_size": number(s.get("font_size"), 13, 10, 16),
            "text_color": color(s.get("text_color"), "#1f2933"),
            "accent": color(s.get("accent"), "#2878d0"),
            "muted": color(s.get("muted"), "#5b6b7c"),
            "background": color(s.get("background"), ""),
            "grid": number(s.get("grid"), 8, 1, 40),
        },
        "nodes": [_node(n, width, 0, count, seen) for n in nodes],
    }


# ---------------------------------------------------------------- checks

def _overlap(a: dict, b: dict) -> bool:
    return a["x"] < b["x"] + b["w"] and b["x"] < a["x"] + a["w"] and a["y"] < b["y"] + b["h"] and b["y"] < a["y"] + a["h"]


def _contains(outer: dict, inner: dict) -> bool:
    return (outer["x"] <= inner["x"] and outer["y"] <= inner["y"]
            and inner["x"] + inner["w"] <= outer["x"] + outer["w"] and inner["y"] + inner["h"] <= outer["y"] + outer["h"])


def _backdrop(n: dict) -> bool:
    """A plain shape or container can sit behind other elements: it becomes their background."""
    return (n["type"] == "shape" and n["props"].get("shape", "rect") != "line") or n["type"] == "container"


def _label(n: dict) -> str:
    return {"text": "Text", "name": "Name", "title": "Job title"}.get(n["type"], n["type"].capitalize())


_NOTES: list[str] | None = None  # set while problems() runs a layout


def problems(design: Any) -> list[str]:
    """What email can't reproduce exactly. Shown in Checks; Submit waits until they're fixed."""
    global _NOTES
    _NOTES = []
    try:
        compile_design(design)
        return list(dict.fromkeys(_NOTES))
    finally:
        _NOTES = None


# ---------------------------------------------------------------- compile

def _gap_row(h: int) -> str:
    return f'<tr><td height="{h}" style="height:{h}px;font-size:1px;line-height:1px;">&nbsp;</td></tr>'


def _gap_cell(w: int) -> str:
    return f'<td width="{w}" style="width:{w}px;font-size:1px;line-height:1px;">&nbsp;</td>'


def _table(rows: str, width: int | None = None, extra: str = "") -> str:
    wa = f' width="{width}"' if width else ""
    ws = f' style="width:{width}px;{extra}"' if width else (f' style="{extra}"' if extra else "")
    return f'<table cellpadding="0" cellspacing="0" border="0"{wa}{ws}>{rows}</table>'


def _box_style(p: dict, s: dict) -> tuple[str, str]:
    """(style, bgcolor attribute) for a container or a shape."""
    bg = color(p.get("background"), "")
    border_w = number(p.get("border_width"), 0, 0, 12)
    border = f"border:{border_w}px solid {color(p.get('border_color'), s['accent'])};" if border_w else ""
    radius = number(p.get("radius"), 0, 0, 200)
    style = (f"background:{bg};" if bg else "") + border + (f"border-radius:{radius}px;" if radius else "")
    return style, (f' bgcolor="{bg}"' if bg else "")


CONDITIONAL = {"verification": "verification_code", "delegation": "on_behalf_of", "photo": "photo_url"}


def _leaf(n: dict, s: dict) -> str:
    """One element as a table exactly as wide as its box."""
    t, p, w, h = n["type"], dict(n["props"]), n["w"], n["h"]
    if t == "shape":
        kind = p.get("shape", "rect")
        if kind == "line":
            thick = number(p.get("thickness"), 1, 1, 12)
            c = color(p.get("color"), "#c9d2dc")
            if h > w:  # a vertical line
                return _table(f'<tr><td height="{h}" style="height:{h}px;border-left:{thick}px solid {c};font-size:1px;line-height:1px;">&nbsp;</td></tr>', w)
            return _table(f'<tr><td style="border-top:{thick}px solid {c};font-size:1px;line-height:1px;">&nbsp;</td></tr>', w)
        if kind == "circle":
            p.setdefault("radius", max(w, h))
        style, bg = _box_style(p, s)
        return _table(f'<tr><td{bg} height="{h}" style="height:{h}px;{style}font-size:1px;line-height:1px;">&nbsp;</td></tr>', w)
    # Every other element can have its own box: outer space (margin), background, border, inner space
    # (padding) and typography. The content gets what's left of the width.
    margin = number(p.get("margin"), 0, 0, 40)
    pad = number(p.get("pad"), 0, 0, 40)
    border = number(p.get("border_width"), 0, 0, 12)
    inner = max(4, w - 2 * (margin + pad + border))
    if t in ("logo", "image"):
        p["width"] = inner
    elif t == "photo":
        p["size"] = max(16, min(inner, h - 2 * (margin + pad + border)))
    if t == "table":
        rows = _table_rows(p, inner, s)
    elif t == "qr":
        rows = _qr_rows(p, inner, s)
    else:
        rows = designer._rows([{"id": n["id"], "type": t, "row": "", "col": 0, "props": p}], s)
    look, bg = _box_style({"background": p.get("background"), "border_width": border, "border_color": p.get("border_color"),
                           "radius": p.get("radius")}, s)
    look += _type_style(p)
    if pad:
        look += f"padding:{pad}px;"
    align = p.get("text_align") if p.get("text_align") in ("center", "right") else ""
    if align:
        look += f"text-align:{align};"
    if align and rows:
        # Centred or right-aligned: the content table shrinks to its content and the table itself is
        # placed with align= (which Outlook honours); a full-width inner table would keep text at the left.
        body = (f'<table cellpadding="0" cellspacing="0" border="0" width="100%"><tr><td align="{align}" style="text-align:{align};">'
                f'<table cellpadding="0" cellspacing="0" border="0" align="{align}" style="margin:0 {"auto" if align == "center" else "0 0 auto"};">'
                f'{rows}</table></td></tr></table>')
    else:
        body = _table(rows, inner) if rows else "&nbsp;"
    box_h = max(1, h - 2 * margin)
    # The box keeps its drawn height, so what follows stays where it was drawn; longer content grows it.
    # Elements that only some emails have (a verification code, "on behalf of", a photo) give up their height
    # when empty, so a signature without them has no blank band (Dec 2026).
    when = CONDITIONAL.get(t)
    if when:
        hold = f'{{{{#{when}}}}} height="{box_h}"{{{{/{when}}}}}', f"{{{{#{when}}}}}height:{box_h}px;{{{{/{when}}}}}"
    else:
        hold = f' height="{box_h}"', f"height:{box_h}px;"
    cell = f'<td{bg} valign="top"{hold[0]} style="{hold[1]}{look}">{body}</td>'
    if margin:
        cell = f'<td style="padding:{margin}px;"><table cellpadding="0" cellspacing="0" border="0" width="{w - 2 * margin}"><tr>{cell}</tr></table></td>'
    return _table(f"<tr>{cell}</tr>", w)


FONT_STACKS = {f.split(",")[0].strip("'").lower(): f for f in designer.SAFE_FONTS}


def _type_style(p: dict) -> str:
    """Typography for one element; its text inherits it."""
    out = ""
    fam = str(p.get("font_family") or "").split(",")[0].strip(" '").lower()
    if fam in FONT_STACKS:
        out += f"font-family:{FONT_STACKS[fam]};"
    try:
        lh = float(p.get("line_height") or 0)
    except (TypeError, ValueError):
        lh = 0
    if 1 <= lh <= 3:
        out += f"line-height:{lh:g};"
    ls = number(p.get("letter_spacing"), 0, -2, 12)
    if ls:
        out += f"letter-spacing:{ls}px;"
    if p.get("text_transform") in ("uppercase", "lowercase", "capitalize"):
        out += f"text-transform:{p['text_transform']};"
    return out


def _table_rows(p: dict, width: int, s: dict) -> str:
    """A table element: rows of cells with text (placeholders allowed)."""
    nrows = number(p.get("rows"), 2, 1, MAX_TABLE)
    ncols = number(p.get("cols"), 2, 1, MAX_TABLE)
    cells = p.get("cells") if isinstance(p.get("cells"), list) else []
    bw = number(p.get("cell_border"), 1, 0, 6)
    bc = color(p.get("cell_border_color"), "#d6dee8")
    cp = number(p.get("cell_padding"), 6, 0, 24)
    fs = number(p.get("font_size"), s["font_size"] - 1, 9, 20)
    head = bool(p.get("header", True))
    head_bg = color(p.get("header_background"), "")
    stripe = color(p.get("stripe"), "")
    widths = p.get("col_widths") if isinstance(p.get("col_widths"), list) else []
    out = []
    for r in range(nrows):
        row = cells[r] if r < len(cells) and isinstance(cells[r], list) else []
        tds = []
        for c in range(ncols):
            text = esc(fixed_text(row[c] if c < len(row) else "")).replace("\n", "<br>")
            pct = number(widths[c], 0, 5, 95) if c < len(widths) and widths[c] else 0
            wa = f' width="{round(width * pct / 100)}"' if pct else ""
            bg = head_bg if (r == 0 and head and head_bg) else (stripe if stripe and r % 2 == (1 if head else 0) else "")
            st = (f"padding:{cp}px;font-size:{fs}px;vertical-align:top;" + (f"border:{bw}px solid {bc};" if bw else "")
                  + ("font-weight:bold;" if r == 0 and head else "") + (f"background:{bg};" if bg else ""))
            bga = f' bgcolor="{bg}"' if bg else ""
            tds.append(f'<td{wa}{bga} style="{st}">{text or "&nbsp;"}</td>')
        out.append("<tr>" + "".join(tds) + "</tr>")
    table = (f'<table cellpadding="0" cellspacing="0" border="0" width="{width}" '
             f'style="width:{width}px;border-collapse:collapse;">{"".join(out)}</table>')
    return f"<tr><td>{table}</td></tr>"


def fixed_text(v: Any) -> str:
    return str(v or "")[:300]


def _qr_rows(p: dict, width: int, s: dict) -> str:
    """A QR code image: a fixed link (signed, so the image address can't be reused for anything else),
    the company website, or each person's contact card."""
    from . import qr  # image generation lives in qr.py
    kind = p.get("kind") if p.get("kind") in ("url", "website", "card") else "card"
    dark = color(p.get("color"), "#111111")
    if kind == "card":
        src = "{{qr_card_url}}"
    elif kind == "website":
        src = "{{qr_site_url}}"
    else:
        link = designer.safe_url(p.get("url"))
        if not link or link.startswith("{{"):
            return ""
        src = qr.signed_url(html_unescape(link), dark, min(800, width * 2)).replace("&", "&amp;")
    if kind != "url":
        src += f"?c={dark[1:]}&amp;s={min(800, width * 2)}"  # twice the shown size, so it stays sharp
    img = (f'<img src="{src}" width="{width}" height="{width}" alt="{esc(p.get("alt") or "QR code")}" '
           f'style="display:block;border:0;width:{width}px;height:{width}px;">')
    field = {"card": "qr_card_url", "website": "qr_site_url"}.get(kind)
    row = f'<tr><td style="padding:0;">{img}</td></tr>'
    return f"{{{{#{field}}}}}{row}{{{{/{field}}}}}" if field else row


def html_unescape(v: str) -> str:
    import html as _h
    return _h.unescape(v)


def _box(n: dict, s: dict, children: list[dict] | None = None) -> str:
    """A container or group: its own box, with its children laid out inside."""
    p = n["props"]
    kids = n.get("children", []) if children is None else children
    if n["type"] == "group":
        return _table(_layout(kids, n["w"], s, n["h"]), n["w"])
    pad = number(p.get("padding"), 0, 0, 40)
    style, bg = _box_style(p, s)
    inner = _layout(kids, max(4, n["w"] - 2 * pad), s, max(0, n["h"] - 2 * pad))
    return _table(f'<tr><td{bg} valign="top" style="{style}padding:{pad}px;">{_table(inner, max(4, n["w"] - 2 * pad))}</td></tr>', n["w"])


def _render(n: dict, s: dict) -> str:
    return _box(n, s) if n["type"] in BOX_TYPES else _leaf(n, s)


def _shift(nodes: list[dict], dx: int, dy: int) -> list[dict]:
    return [{**n, "x": n["x"] - dx, "y": n["y"] - dy} for n in nodes]


def _groups(nodes: list[dict], lo: str, size: str) -> list[list[dict]]:
    """Split into runs that don't share any span along one axis (x or y)."""
    out: list[list[dict]] = []
    end = None
    for n in sorted(nodes, key=lambda n: (n[lo], n[size])):
        if out and end is not None and n[lo] < end:
            out[-1].append(n)
            end = max(end, n[lo] + n[size])
        else:
            out.append([n])
            end = n[lo] + n[size]
    return out


def _stacked(nodes: list[dict], width: int, s: dict) -> str:
    """Elements that can't be separated either way. A shape or container behind the others becomes
    their background; anything else is stacked top to bottom (and reported by problems())."""
    back = [n for n in nodes if _backdrop(n) and all(_contains(n, o) for o in nodes if o is not n)]
    if back:
        b = sorted(back, key=lambda n: n["z"])[0]
        rest = [o for o in nodes if o is not b]
        pad = number(b["props"].get("padding"), 0, 0, 40) if b["type"] == "container" else 0
        holder = {**b, "type": "container", "props": {**b["props"], "padding": pad}}
        kids = (b.get("children") or []) + _shift(rest, b["x"] + pad, b["y"] + pad)
        return _offset(_box(holder, s, kids), b["x"])
    if _NOTES is not None:
        _NOTES.append(" and ".join(sorted({_label(n) for n in nodes})) + " can't be placed as drawn in email (they overlap or interlock); they're shown one under the other. Move them apart, or put a shape behind them.")
    rows = "".join(f"<tr><td>{_offset(_render(n, s), n['x'])}</td></tr>" for n in sorted(nodes, key=lambda n: (n["y"], n["z"])))
    return _table(rows)


def _offset(html: str, x: int) -> str:
    """Content x px from the left edge."""
    return html if x <= 0 else _table(f"<tr>{_gap_cell(x)}<td valign=\"top\">{html}</td></tr>")


def _layout(nodes: list[dict], width: int, s: dict, min_height: int = 0) -> str:
    """Rows (<tr>…) laying out nodes inside an area `width` px wide, top at y = 0."""
    rows, y = [], 0
    for band in _groups(nodes, "y", "h"):
        top = min(n["y"] for n in band)
        if top > y:
            rows.append(_gap_row(top - y))
        cols = _groups(band, "x", "w")
        if len(cols) == 1 and len(cols[0]) > 1:
            # Entangled both ways: a backdrop behind the others, or a real overlap.
            rows.append(f"<tr><td>{_stacked(_shift(cols[0], 0, top), width, s)}</td></tr>")
        else:
            cells, x = [], 0
            for col in cols:
                left = min(n["x"] for n in col)
                right = max(n["x"] + n["w"] for n in col)
                if left > x:
                    cells.append(_gap_cell(left - x))
                if len(col) == 1 and col[0]["y"] == top:
                    content = _render({**col[0], "x": 0}, s)
                else:
                    content = _table(_layout(_shift(col, left, top), right - left, s))
                cells.append(f'<td valign="top" width="{right - left}" style="width:{right - left}px;">{content}</td>')
                x = right
            rows.append(f'<tr><td>{_table("<tr>" + "".join(cells) + "</tr>")}</td></tr>')
        y = max(n["y"] + n["h"] for n in band)
    if min_height > y:
        rows.append(_gap_row(min_height - y))
    return "\n".join(rows)


def compile_design(design: dict) -> str:
    d = normalize(design)
    s = d["settings"]
    base = (f'font-family:{s["font"]};font-size:{s["font_size"]}px;line-height:1.45;color:{s["text_color"]};'
            f'max-width:{s["width"]}px;' + (f'background:{s["background"]};' if s["background"] else ""))
    bg = f' bgcolor="{s["background"]}"' if s["background"] else ""
    body = _layout(d["nodes"], s["width"], s)
    return f'<table cellpadding="0" cellspacing="0" border="0" width="{s["width"]}"{bg} style="{base}">\n{body}\n</table>'


# ---------------------------------------------------------------- starting layouts

def starter(kind: str, brand: dict | None = None) -> dict:
    brand = brand or {}
    settings = {"width": 560, "font": brand.get("font_family") or designer.SAFE_FONTS[0], "font_size": 13,
                "text_color": brand.get("secondary_color") or "#1f2933", "accent": brand.get("primary_color") or "#2878d0", "grid": 8}

    def n(i: str, t: str, x: int, y: int, w: int, h: int, **props) -> dict:
        return {"id": i, "type": t, "x": x, "y": y, "w": w, "h": h, "rot": 0, "z": 0, "props": props}

    if kind in PREMIUM:
        return normalize(premium(kind, brand))
    if kind == "free-blank":
        nodes = [n("n1", "name", 0, 0, 280, 26), n("n2", "title", 0, 32, 280, 24)]
    else:  # "free-card": a card with the logo at the top right
        nodes = [
            n("bg", "shape", 0, 0, 560, 112, shape="rect", background="#f4f7fb", radius=8),
            n("name", "name", 20, 16, 330, 26), n("title", "title", 20, 44, 330, 24),
            n("contact", "contact", 20, 74, 330, 24, inline=True, fields=["phone", "email"]),
            n("logo", "logo", 420, 20, 120, 44),
            n("social", "social", 20, 124, 240, 30, style="circles", colors="network"),
            n("verify", "verification", 20, 160, 520, 24),
            n("banner", "banner", 0, 192, 560, 60), n("disclaimer", "disclaimer", 0, 260, 560, 40),
        ]
    return normalize({"mode": "freeform", "settings": settings, "nodes": nodes})


# ---------------------------------------------------------------- the premium gallery (2 Dec 2026)
# Eight designs, each with its own layout, type and detail. Colours come from the Brand kit only
# (primary = accent, secondary = text). Thin rules and accent bars rather than large colour areas,
# which can fail in dark mode; one call to action at most; three to five icons.

# The ten best (2 Dec, owner: "best 10 should be here"), drafted and checked against the live compiler.
BEST = ("executive-prestige", "signature-bar", "executive-card", "logo-panel", "brand-header", "split-columns",
        "centred-classic", "cta-showcase", "monogram-identity", "asymmetric-modern", "tech-identity",
        "personal-profile", "campaign-signature", "footer-band", "photo-spotlight", "compact-pro",
        # Layouts drawn from WiseStamp's professional examples (3 Dec).
        "inline-social", "logo-above", "schedule-call", "headshot-logo")

PREMIUM = {
    "executive-luxury": ("Executive Luxury", "Serif type, spaced capitals, a fine rule: quiet and senior"),
    "modern-corporate": ("Modern Corporate", "Logo beside a brand-colour bar, contact icons, clean grid"),
    "minimal-elegant": ("Minimal Elegant", "Light name, short accent rule, one line of contact"),
    "creative-studio": ("Creative Studio", "Square photo, bold name, colour edge and square icons"),
    "tech-saas": ("Technology / SaaS", "Outlined card with logo, contact and a website button"),
    "sales-marketing": ("Sales & Marketing", "Round photo, booking button and a campaign banner"),
    "professional-profile": ("Professional Profile", "Centred: photo, name, contact and logo"),
    "brand-campaign": ("Brand Campaign", "Brand bar, then a tinted panel with a website call to action"),
    "signature-bar": ("Signature Bar", "Brand-colour edge, strong name, spaced role line, logo and icons on the right"),
    "logo-panel": ("Logo Panel", "Logo in a soft brand-tinted panel beside the details"),
    "brand-header": ("Brand Header", "Company band across the top, details in two columns, logo on the right"),
    "executive-card": ("Executive Card", "Outlined card, logo, fine divider and a brand-colour base line"),
    "footer-band": ("Footer Band", "Details on white; logo, website and icons in a soft brand-tinted footer"),
    "centred-classic": ("Centred Classic", "Logo on top, centred name, short rule, one line of contact and icons"),
    "split-columns": ("Split Columns", "Who you are, how to reach you and the logo, divided by fine lines"),
    "cta-showcase": ("CTA Showcase", "Logo and details with a button to the website"),
    "photo-spotlight": ("Photo Spotlight", "Round photo first, logo signing off, brand rule above the icons"),
    "compact-pro": ("Compact Pro", "Icon logo and two tidy lines: light but designed"),
    "inline-social": ("Inline Social", "Headshot, name with the social icons beside it, contacts paired on two lines"),
    "logo-above": ("Logo Above", "Large logo on top, a short accent rule, then name, contacts and icons"),
    "schedule-call": ("Schedule a Call", "Headshot and details, logo on the right, a full-width Schedule a call link"),
    "headshot-logo": ("Headshot & Logo", "Headshot left, details in the middle, a divider, large logo and icons right"),
    "executive-prestige": ("Executive Prestige", "Serif name over a fine rule, one refined line of contact, logo signing off"),
    "monogram-identity": ("Monogram Identity", "Initials in a brand-colour circle, details beside, logo on the right"),
    "asymmetric-modern": ("Asymmetric Modern", "Large name on the left, an accent rule set in, contact stacked on the right"),
    "tech-identity": ("Tech Identity", "Tinted top strip with logo and website, contact in two tidy columns"),
    "personal-profile": ("Personal Profile", "Round photo first, a pill button to book a meeting"),
    "campaign-signature": ("Campaign Signature", "Details, the campaign banner given pride of place, a link home"),
}


def _tint(hex_: str, amount: float) -> str:
    h = hex_.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    return "#" + "".join(f"{round(c + (255 - c) * amount):02x}" for c in (r, g, b))


def premium(kind: str, brand: dict | None = None) -> dict:
    brand = brand or {}
    accent = brand.get("primary_color") or "#2878d0"
    ink = brand.get("secondary_color") or "#1f2933"
    W = 560

    def n(i: str, t: str, x: int, y: int, w: int, h: int, **props) -> dict:
        return {"id": i, "type": t, "x": x, "y": y, "w": w, "h": h, "rot": 0, "z": 0, "props": props}

    def tail(y: int) -> list[dict]:
        return [n("verify", "verification", 0, y, W, 26), n("banner", "banner", 0, y + 32, W, 64),
                n("legal", "disclaimer", 0, y + 102, W, 44)]

    role = "{{job_title}}{{#department}} \u00b7 {{department}}{{/department}}"
    caps = {"text_transform": "uppercase", "letter_spacing": 2}
    font = designer.SAFE_FONTS[0]
    if kind == "executive-luxury":
        font = "Georgia, 'Times New Roman', serif"
        nodes = [
            n("logo", "logo", 0, 0, 140, 56),
            n("rule", "shape", 0, 70, W, 1, shape="line", color="#d8dde4"),
            n("name", "name", 0, 84, W, 34, size=24, bold=False, color=ink),
            n("role", "text", 0, 120, W, 24, text=role, size=10, color=accent, **caps),
            n("contact", "contact", 0, 150, W, 24, fields=["phone", "email", "website"], inline=True, show_labels=False, color=ink),
            n("address", "address", 0, 178, W, 22),
            n("social", "social", 0, 206, 220, 30, style="icons", colors="grey", size="small", linkedin_from="person",
              networks=["linkedin", "youtube", "instagram", "facebook"]),
        ] + tail(248)
    elif kind == "modern-corporate":
        nodes = [
            n("logo", "logo", 0, 40, 150, 58),
            n("bar", "shape", 170, 0, 3, 166, shape="line", color=accent, thickness=3),
            n("name", "name", 194, 0, 366, 30, size=20, color=ink),
            n("role", "text", 194, 32, 366, 24, text="{{job_title}}", size=11, color=accent, bold=True, **caps),
            n("contact", "contact", 194, 60, 366, 72, fields=["phone", "mobile", "email", "website"], label_style="icons", color=ink),
            n("social", "social", 194, 134, 366, 32, style="icons", colors="network", size="small", icon_shape="rounded",
              linkedin_from="person", networks=["linkedin", "youtube", "instagram", "facebook"]),
        ] + tail(182)
    elif kind == "minimal-elegant":
        font = "Helvetica, Arial, sans-serif"
        nodes = [
            n("name", "name", 0, 0, W, 28, size=18, bold=False, color=ink, letter_spacing=0.3),
            n("role", "text", 0, 30, W, 24, text="{{#job_title}}{{job_title}}{{#company}}, {{/company}}{{/job_title}}{{company}}", size=12, color="#6b7785", italic=True),
            n("rule", "shape", 0, 60, 40, 2, shape="rect", background=accent),
            n("contact", "contact", 0, 72, W, 24, fields=["phone", "email", "website"], inline=True, show_labels=False, color=ink),
        ] + tail(108)
    elif kind == "creative-studio":
        font = "'Trebuchet MS', Arial, sans-serif"
        nodes = [
            n("edge", "shape", 0, 0, 6, 116, shape="rect", background=accent),
            n("photo", "photo", 22, 0, 116, 116, shape="square"),
            n("name", "name", 158, 0, 402, 34, size=24, color=ink),
            n("role", "text", 158, 36, 402, 22, text="{{job_title}}", size=11, color=accent, bold=True, **caps),
            n("contact", "contact", 158, 62, 402, 48, fields=["phone", "email"], label_style="icons", color=ink),
            n("social", "social", 158, 118, 402, 30, style="icons", colors="network", size="small", icon_shape="square",
              linkedin_from="person", networks=["linkedin", "instagram", "youtube", "facebook"]),
        ] + tail(162)
    elif kind == "tech-saas":
        font = "'Segoe UI', Arial, sans-serif"
        nodes = [
            n("card", "shape", 0, 0, W, 152, shape="rect", border_width=1, border_color="#dfe5ec", radius=10),
            n("logo", "logo", 20, 22, 124, 48),
            n("name", "name", 166, 16, 374, 28, size=18, color=ink),
            n("role", "text", 166, 46, 374, 22, text=role, size=12, color=accent),
            n("contact", "contact", 166, 70, 374, 24, fields=["phone", "email"], inline=True, label_style="icons", color=ink),
            n("cta", "button", 166, 100, 170, 40, label="Visit our website", link_to="website", color=accent),
            n("social", "social", 346, 106, 194, 30, style="icons", colors="accent", size="small", icon_shape="rounded",
              text_align="right", linkedin_from="person", networks=["linkedin", "youtube", "instagram"]),
        ] + tail(166)
    elif kind == "sales-marketing":
        nodes = [
            n("photo", "photo", 0, 0, 96, 96),
            n("name", "name", 116, 0, 444, 30, size=20, color=ink),
            n("role", "text", 116, 32, 444, 22, text="{{#job_title}}{{job_title}}{{#company}} \u00b7 {{/company}}{{/job_title}}{{company}}", size=12, color=accent, bold=True),
            n("contact", "contact", 116, 56, 444, 24, fields=["phone", "email"], inline=True, label_style="icons", color=ink),
            n("cta", "button", 116, 84, 190, 40, label="Book a meeting", link_to="booking", color=accent),
            n("social", "social", 316, 90, 244, 30, style="icons", colors="network", size="small", text_align="right",
              linkedin_from="person", networks=["linkedin", "youtube", "instagram", "facebook"]),
        ] + tail(138)
    elif kind == "professional-profile":
        centre = {"text_align": "center"}
        nodes = [
            n("photo", "photo", 230, 0, 100, 100, **centre),
            n("name", "name", 0, 110, W, 30, size=20, color=ink, **centre),
            n("role", "text", 0, 142, W, 22, text="{{job_title}}", size=11, color=accent, bold=True, **caps, **centre),
            n("contact", "contact", 0, 168, W, 24, fields=["phone", "email", "website"], inline=True, label_style="icons", color=ink, **centre),
            n("social", "social", 0, 196, W, 30, style="icons", colors="network", size="small", linkedin_from="person",
              networks=["linkedin", "youtube", "instagram", "facebook"], **centre),
            n("logo", "logo", 210, 236, 140, 54, **centre),
        ] + tail(304)
    elif kind in BEST:
        # Art-directed set (2 Dec, revised from the owner's review): one strong name, a spaced-capitals
        # role line in the brand colour, contact icons, the logo given a deliberate place, 8 px rhythm.
        who = "{{#job_title}}{{job_title}} \u00b7 {{/job_title}}{{company}}"
        spaced = {"text_transform": "uppercase", "letter_spacing": 1}
        mid = {"text_align": "center"}
        hair = "#dfe5ec"

        def social(x: int, y: int, w: int, **extra) -> dict:
            return n("social", "social", x, y, w, 28, style="icons", colors="network", size="small", icon_shape="rounded",
                     linkedin_from="person", networks=["linkedin", "youtube", "instagram", "facebook"], **extra)

        def contact(i: str, x: int, y: int, w: int, fields: list[str], **extra) -> dict:
            return n(i, "contact", x, y, w, 20 * len(fields), fields=fields, label_style="icons", color=ink, **extra)

        def line(i: str, x: int, y: int, w: int, h: int, c: str = hair, t: int = 1) -> dict:
            return n(i, "shape", x, y, w, h, shape="line", color=c, thickness=t)
        if kind == "signature-bar":
            nodes = [
                n("bar", "shape", 0, 0, 4, 124, shape="rect", background=accent),
                n("name", "name", 20, 0, 330, 28, size=21, color=ink),
                n("role", "text", 20, 30, 330, 20, text=who, size=11, color=accent, bold=True, **spaced),
                line("rule", 20, 58, 40, 2, accent, 2),
                contact("contact", 20, 68, 340, ["phone", "email", "website"]),
                n("logo", "logo", 410, 8, 150, 50), social(410, 92, 150, text_align="right"),
            ] + tail(144)
        elif kind == "executive-card":
            nodes = [
                n("card", "shape", 0, 0, W, 140, shape="rect", background="#ffffff", border_width=1, border_color=hair, radius=10),
                n("strip", "shape", 0, 136, W, 4, shape="rect", background=accent),
                n("logo", "logo", 24, 44, 128, 46),
                line("vline", 176, 24, 1, 88),
                n("name", "name", 196, 20, 344, 28, size=20, color=ink),
                n("role", "text", 196, 50, 344, 20, text=who, size=11, color=accent, bold=True, **spaced),
                contact("contact", 196, 76, 210, ["phone", "email", "website"]),
                social(416, 100, 124, text_align="right"),
            ] + tail(156)
        elif kind == "logo-panel":
            # The panel hugs the logo (no empty box) and sits centred on the details.
            nodes = [
                n("panel", "shape", 0, 34, 164, 76, shape="rect", background=_tint(accent, 0.94), radius=8),
                n("logo", "logo", 14, 47, 136, 50),
                line("v", 182, 4, 1, 136),
                n("name", "name", 200, 0, 360, 28, size=21, color=ink),
                n("role", "text", 200, 30, 360, 20, text=who, size=11, color=accent, bold=True, **spaced),
                contact("contact", 200, 58, 360, ["phone", "email", "website"]),
                social(200, 120, 360),
            ] + tail(160)
        elif kind == "brand-header":
            # A slim brand rule with the company and website, not a heavy bar.
            nodes = [
                line("top", 0, 0, W, 3, accent, 3),
                n("co", "text", 0, 8, 300, 20, text="{{company}}", size=11, color=accent, bold=True, letter_spacing=2, text_transform="uppercase"),
                n("site", "text", 320, 8, 240, 20, text="{{website_label}}", size=11, color="#5b6b7c", text_align="right"),
                n("name", "name", 0, 40, 380, 28, size=22, color=ink),
                n("role", "text", 0, 70, 380, 20, text="{{job_title}}", size=12, color="#5b6b7c"),
                contact("c1", 0, 98, 260, ["phone", "mobile"]), contact("c2", 270, 98, 290, ["email", "website"]),
                n("logo", "logo", 420, 40, 140, 48),
                line("bottom", 0, 146, W, 1), social(0, 154, 300),
            ] + tail(192)
        elif kind == "split-columns":
            # Three equal columns (176 px) divided by hairlines; every column centred on the same middle line.
            nodes = [
                line("top", 0, 0, W, 2, accent, 2),
                n("name", "name", 0, 18, 176, 28, size=19, color=ink),
                n("role", "text", 0, 48, 176, 36, text=who, size=10, color=accent, bold=True, **spaced),
                social(0, 90, 176),
                line("v1", 188, 18, 1, 96),
                contact("contact", 200, 36, 176, ["phone", "email", "website"]),
                line("v2", 388, 18, 1, 96),
                n("logo", "logo", 404, 46, 156, 40, **mid),
                line("bottom", 0, 132, W, 1),
            ] + tail(146)
        elif kind == "centred-classic":
            # One connected column: logo, name, role, a short rule, contact and icons, 8 px apart.
            nodes = [
                n("logo", "logo", 215, 0, 130, 46),
                n("name", "name", 0, 52, W, 28, size=21, color=ink, **mid),
                n("role", "text", 0, 80, W, 20, text=who, size=11, color=accent, bold=True, **spaced, **mid),
                line("rule", 260, 106, 40, 2, accent, 2),
                n("contact", "contact", 0, 114, W, 22, fields=["phone", "email", "website"], label_style="icons", inline=True, color=ink, **mid),
                social(0, 140, W, **mid),
            ] + tail(180)
        elif kind == "cta-showcase":
            nodes = [
                n("logo", "logo", 0, 30, 140, 50),
                line("v", 160, 0, 2, 132, accent, 2),
                n("name", "name", 180, 0, 380, 28, size=21, color=ink),
                n("role", "text", 180, 30, 380, 20, text=who, size=11, color=accent, bold=True, **spaced),
                contact("contact", 180, 56, 380, ["phone", "email"]),
                n("cta", "button", 180, 98, 200, 34, label="Visit {{website_label}}", link_to="website", style="outline", arrow=True),
                social(400, 102, 160, text_align="right"),
            ] + tail(152)
        elif kind == "executive-prestige":
            # Serif, quiet and senior: name over a hairline, contact as one refined line, logo signing off.
            serif = {"font_family": "Georgia"}
            nodes = [
                n("name", "name", 0, 0, 400, 32, size=24, color=ink, bold=False, **serif),
                n("role", "text", 0, 34, 400, 20, text=who, size=10, color=accent, letter_spacing=3, text_transform="uppercase"),
                line("rule", 0, 62, W, 1, ink, 1),
                n("contact", "contact", 0, 72, 400, 22, fields=["phone", "email", "website"], inline=True, show_labels=False, color="#4a5868", **serif),
                n("address", "address", 0, 96, 400, 20, color="#6b7785"),
                n("logo", "logo", 440, 0, 120, 44),
                social(440, 88, 120, text_align="right"),
            ] + tail(132)
        elif kind == "monogram-identity":
            # The person's initials in a brand-colour circle, then the details; the logo signs off.
            nodes = [
                n("mono", "shape", 0, 6, 72, 72, shape="circle", background=accent),
                n("initials", "text", 0, 28, 72, 30, text="{{initials}}", size=24, bold=True, color="#ffffff", **mid),
                n("name", "name", 92, 0, 300, 28, size=21, color=ink),
                n("role", "text", 92, 30, 300, 20, text=who, size=11, color=accent, bold=True, **spaced),
                contact("contact", 92, 56, 300, ["phone", "email", "website"]),
                n("logo", "logo", 430, 10, 130, 46), social(430, 90, 130, text_align="right"),
            ] + tail(128)
        elif kind == "asymmetric-modern":
            # Off-centre: a large name on the left, an accent rule set in, contact stacked on the right.
            nodes = [
                n("name", "name", 0, 0, 300, 34, size=26, color=ink),
                n("role", "text", 0, 36, 300, 20, text=who, size=11, color=accent, bold=True, **spaced),
                n("logo", "logo", 0, 72, 120, 42),
                line("v", 318, 0, 3, 120, accent, 3),
                contact("contact", 336, 4, 224, ["phone", "mobile", "email", "website"]),
                social(336, 92, 224),
            ] + tail(136)
        elif kind == "tech-identity":
            # Clean product look: Verdana, a tinted top strip with the logo, contact in two tidy columns.
            tech = {"font_family": "Verdana"}
            nodes = [
                n("strip", "shape", 0, 0, W, 56, shape="rect", background=_tint(accent, 0.94), radius=6),
                n("logo", "logo", 14, 8, 120, 40),
                n("site", "text", 300, 18, 246, 20, text="{{website_label}}", size=11, color=accent, bold=True, text_align="right", **tech),
                n("name", "name", 0, 70, 360, 28, size=19, color=ink, **tech),
                n("role", "text", 0, 98, 360, 20, text=who, size=10, color=accent, bold=True, **spaced, **tech),
                contact("c1", 0, 126, 270, ["phone", "email"]), contact("c2", 280, 126, 280, ["website", "office"]),
                social(0, 172, 300),
            ] + tail(212)
        elif kind == "personal-profile":
            # The person first: round photo, name, role, a pill button to book time, icons.
            nodes = [
                n("photo", "photo", 0, 0, 100, 100, size=100),
                n("name", "name", 120, 4, 300, 28, size=21, color=ink),
                n("role", "text", 120, 34, 300, 20, text=who, size=11, color=accent, bold=True, **spaced),
                contact("contact", 120, 60, 300, ["phone", "email"]),
                n("book", "button", 120, 104, 170, 34, label="Book a meeting", link_to="booking", style="pill"),
                n("logo", "logo", 440, 4, 120, 42), social(440, 108, 120, text_align="right"),
            ] + tail(154)
        elif kind == "campaign-signature":
            # Details, then the campaign banner given pride of place, then a link home.
            nodes = [
                n("logo", "logo", 0, 0, 120, 42),
                n("name", "name", 140, 0, 420, 26, size=19, color=ink),
                n("role", "text", 140, 28, 420, 20, text=who, size=11, color=accent, bold=True, **spaced),
                n("contact", "contact", 140, 54, 420, 22, fields=["phone", "email", "website"], label_style="icons", inline=True, color=ink),
                n("banner", "banner", 0, 92, W, 70),
                n("cta", "button", 0, 172, 200, 34, label="Explore {{website_label}}", link_to="website", style="pill", arrow=True),
                social(400, 176, 160, text_align="right"),
                n("verify", "verification", 0, 220, W, 26), n("legal", "disclaimer", 0, 252, W, 44),
            ]
        elif kind == "footer-band":
            nodes = [
                n("name", "name", 0, 0, 360, 28, size=21, color=ink),
                n("role", "text", 0, 30, 360, 20, text=who, size=11, color=accent, bold=True, **spaced),
                contact("c1", 0, 58, 270, ["phone", "email"]), contact("c2", 280, 58, 280, ["website", "office"]),
                n("band", "shape", 0, 108, W, 60, shape="rect", background=_tint(accent, 0.93), radius=8),
                n("logo", "logo", 16, 118, 116, 40),
                n("site", "text", 150, 126, 200, 22, text="{{website_label}}", size=13, color=accent, bold=True),
                social(388, 124, 156, text_align="right"),
            ] + tail(184)
        elif kind == "photo-spotlight":
            nodes = [
                n("photo", "photo", 0, 4, 92, 92, size=92),
                n("name", "name", 112, 0, 448, 28, size=21, color=ink),
                n("role", "text", 112, 30, 448, 20, text=who, size=11, color=accent, bold=True, **spaced),
                contact("contact", 112, 58, 290, ["phone", "email", "website"]),
                n("logo", "logo", 440, 62, 120, 40),
                line("rule", 0, 128, W, 2, accent, 2),
                social(0, 138, 300),
            ] + tail(176)
        elif kind == "inline-social":
            # WiseStamp "local business": the name and the social icons share the first line.
            nodes = [
                n("photo", "photo", 0, 0, 88, 88, size=88),
                n("name", "name", 106, 2, 250, 28, size=21, color=ink),
                social(360, 4, 200, text_align="right"),
                n("role", "text", 106, 32, 454, 20, text=who, size=11, color=accent, bold=True, **spaced),
                line("rule", 106, 58, 454, 1),
                n("contact", "contact", 106, 66, 454, 22, fields=["phone", "email", "website"], label_style="icons",
                  color=ink, inline=True),
                n("logo", "logo", 0, 104, 170, 56),
            ] + tail(172)
        elif kind == "logo-above":
            # WiseStamp "branded business": the logo leads, the person follows.
            nodes = [
                n("logo", "logo", 0, 0, 180, 62),
                line("rule", 0, 74, 48, 3, accent, 3),
                n("name", "name", 0, 86, 380, 28, size=21, color=ink),
                n("role", "text", 0, 116, 380, 20, text=who, size=11, color=accent, bold=True, **spaced),
                contact("contact", 0, 142, 300, ["phone", "email", "website"]),
                social(360, 186, 200, text_align="right"),
            ] + tail(222)
        elif kind == "schedule-call":
            # WiseStamp "enterprise sales": details first, then one clear call to action across the width.
            nodes = [
                n("photo", "photo", 0, 0, 92, 92, size=92),
                n("name", "name", 112, 0, 280, 28, size=21, color=ink),
                n("role", "text", 112, 30, 280, 20, text=who, size=11, color=accent, bold=True, **spaced),
                contact("contact", 112, 56, 280, ["phone", "email"]),
                n("logo", "logo", 400, 0, 160, 58), social(400, 70, 160, text_align="right"),
                line("rule", 0, 108, W, 1),
                n("book", "button", 0, 118, W, 36, label="Schedule a call", link_to="booking", style="outline", arrow=True),
            ] + tail(166)
        elif kind == "headshot-logo":
            # WiseStamp "promotions": headshot left, logo right, the details between them.
            nodes = [
                n("photo", "photo", 0, 4, 96, 96, size=96),
                n("name", "name", 116, 4, 250, 28, size=21, color=ink),
                n("role", "text", 116, 34, 250, 20, text=who, size=11, color=accent, bold=True, **spaced),
                contact("contact", 116, 60, 250, ["phone", "email", "website"]),
                n("divider", "shape", 382, 6, 2, 108, shape="line", color=hair, thickness=1),
                n("logo", "logo", 400, 8, 160, 58), social(400, 80, 160, text_align="right"),
            ] + tail(132)
        else:  # compact-pro
            nodes = [
                n("logo", "logo", 0, 4, 44, 44, variant="icon"),
                n("name", "name", 58, 0, 330, 24, size=16, color=ink),
                n("role", "text", 58, 24, 330, 18, text=who, size=10, color=accent, bold=True, **spaced),
                n("contact", "contact", 58, 46, 502, 20, fields=["phone", "email", "website"], label_style="icons", inline=True, color=ink),
                social(420, 2, 140, text_align="right"),
            ] + tail(82)
    else:  # brand-campaign
        nodes = [
            n("bar", "shape", 0, 0, W, 4, shape="rect", background=accent),
            n("logo", "logo", 0, 20, 130, 50),
            n("name", "name", 150, 18, 410, 28, size=18, color=ink),
            n("role", "text", 150, 48, 410, 22, text="{{#job_title}}{{job_title}}{{#company}} \u00b7 {{/company}}{{/job_title}}{{company}}", size=12, color="#5b6b7c"),
            n("contact", "contact", 150, 72, 410, 24, fields=["phone", "email", "website"], inline=True, label_style="icons", color=ink),
            n("panel", "shape", 0, 108, W, 84, shape="rect", background=_tint(accent, 0.9), radius=8),
            n("headline", "text", 20, 120, 360, 26, text="{{company}}", size=15, bold=True, color=ink),
            n("sub", "text", 20, 148, 360, 24, text="Discover more at {{website_label}}", size=12, color="#4a5868"),
            n("cta", "button", 396, 126, 144, 40, label="Visit website", link_to="website", color=accent),
            n("social", "social", 0, 204, 300, 30, style="icons", colors="network", size="small", linkedin_from="person",
              networks=["linkedin", "youtube", "instagram", "facebook"]),
        ] + tail(246)
    nodes = _grow_logos(nodes, W)
    # Every premium design uses the platforms' official icons (Brand kit), each in its own look.
    look = ICON_LOOKS.get(kind, {})
    for node in nodes:
        if node["type"] == "social":
            node["props"].update(style="official", **look)
            node["props"].setdefault("align", node["props"].get("text_align") or "left")
            node["h"] = max(node["h"], (look.get("px") or 20) + 8)
    settings = {"width": W, "font": font if font in designer.SAFE_FONTS else designer.SAFE_FONTS[0], "font_size": 13,
                "text_color": ink, "accent": accent, "grid": 8}
    return {"mode": "freeform", "settings": settings, "nodes": nodes}


def _grow_logos(nodes: list[dict], width: int) -> list[dict]:
    """Logos at a size people can read: towards 150-200 px wide (WiseStamp's guidance), as far as each layout
    allows. A logo grows from its own corner (a right-aligned logo keeps its right edge) and only to a size that
    overlaps nothing else, so the design's balance stays as drawn."""
    for logo in [x for x in nodes if x["type"] == "logo" and x["w"] >= 90]:
        right = logo["x"] + logo["w"] >= width - 2
        others = [x for x in nodes if x is not logo and x["type"] not in ("verification", "banner", "disclaimer")]
        x0, y0, w0, h0 = logo["x"], logo["y"], logo["w"], logo["h"]
        for w in (190, 180, 170, 160, 150):
            if w <= w0:
                break
            h = max(h0, round(w / 2.9))
            x = x0 + w0 - w if right else x0
            if x < 0 or x + w > width:
                continue
            clash = any(x < o["x"] + o["w"] and o["x"] < x + w and y0 < o["y"] + o["h"] and o["y"] < y0 + h for o in others
                        if not (o["type"] == "shape" and o["x"] <= x and o["y"] <= y0 and o["x"] + o["w"] >= x + w and o["y"] + o["h"] >= y0 + h))
            if clash:
                continue
            logo.update(x=x, w=w, h=h)
            # Email lays the design out as nested table rows and columns; keep the size only if it still can.
            if not problems({"mode": "freeform", "settings": {"width": width}, "nodes": nodes}):
                break
            logo.update(x=x0, w=w0, h=h0)
    return nodes


# Gallery categories, so people can filter the designs.
CATEGORIES: dict[str, str] = {
    "executive-luxury": "Executive", "executive-prestige": "Executive", "executive-card": "Executive", "monogram-identity": "Executive",
    "modern-corporate": "Corporate", "signature-bar": "Corporate", "logo-panel": "Corporate", "brand-header": "Corporate",
    "split-columns": "Corporate", "footer-band": "Corporate",
    "minimal-elegant": "Minimal", "centred-classic": "Minimal", "compact-pro": "Minimal",
    "creative-studio": "Creative", "asymmetric-modern": "Creative", "photo-spotlight": "Creative",
    "tech-saas": "Technology", "tech-identity": "Technology",
    "sales-marketing": "Sales & campaigns", "brand-campaign": "Sales & campaigns", "cta-showcase": "Sales & campaigns",
    "campaign-signature": "Sales & campaigns",
    "professional-profile": "Personal", "personal-profile": "Personal",
    "inline-social": "Personal", "logo-above": "Corporate", "schedule-call": "Sales & campaigns", "headshot-logo": "Corporate",
}


# The official icon look each premium design uses (version, frame, tile, size). See designer._official_icons.
_SOFT, _ROUND = {"frame": "circle", "tile": "#eef1f5"}, {"frame": "rounded", "tile": "#eef1f5"}
ICON_LOOKS: dict[str, dict] = {
    "executive-luxury": {"variant": "black", "frame": "none", "px": 20},
    "modern-corporate": _ROUND,
    "creative-studio": {"frame": "square", "tile": "#1f2933"},
    "tech-saas": {"frame": "ring"},
    "sales-marketing": {"frame": "none"},
    "professional-profile": _SOFT,
    "brand-campaign": {"frame": "none", "px": 24},
    "signature-bar": {"frame": "none"},
    "executive-card": _ROUND,
    "logo-panel": {"frame": "none"},
    "brand-header": _SOFT,
    "split-columns": {"frame": "none"},
    "centred-classic": {"variant": "black", "frame": "none"},
    "cta-showcase": {"frame": "ring"},
    "executive-prestige": {"frame": "ring"},
    "monogram-identity": _ROUND,
    "asymmetric-modern": {"frame": "none", "px": 24},
    "tech-identity": {"frame": "rounded", "tile": "#1f2933"},
    "personal-profile": _SOFT,
    "campaign-signature": {"frame": "none", "px": 24},
    "footer-band": {"frame": "circle", "tile": "#ffffff"},
    "photo-spotlight": _SOFT,
    "compact-pro": {"frame": "none", "px": 16},
    "inline-social": {"frame": "none"},
    "logo-above": _SOFT,
    "schedule-call": _ROUND,
    "headshot-logo": {"frame": "ring"},
}
