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
    body = _table(rows, inner, f"margin:0 auto;" if align == "center" else "") if rows else "&nbsp;"
    if align and rows:
        body = f'<table cellpadding="0" cellspacing="0" border="0" width="100%"><tr><td align="{align}">{body}</td></tr></table>'
    box_h = max(1, h - 2 * margin)
    # The box keeps its drawn height, so what follows stays where it was drawn; longer content grows it.
    cell = f'<td{bg} valign="top" height="{box_h}" style="height:{box_h}px;{look}">{body}</td>'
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

PREMIUM = {
    "executive-luxury": ("Executive Luxury", "Serif type, spaced capitals, a fine rule: quiet and senior"),
    "modern-corporate": ("Modern Corporate", "Logo beside a brand-colour bar, contact icons, clean grid"),
    "minimal-elegant": ("Minimal Elegant", "Light name, short accent rule, one line of contact"),
    "creative-studio": ("Creative Studio", "Square photo, bold name, colour edge and square icons"),
    "tech-saas": ("Technology / SaaS", "Outlined card with logo, contact and a website button"),
    "sales-marketing": ("Sales & Marketing", "Round photo, booking button and a campaign banner"),
    "professional-profile": ("Professional Profile", "Centred: photo, name, contact and logo"),
    "brand-campaign": ("Brand Campaign", "Brand bar, then a tinted panel with a website call to action"),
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
    settings = {"width": W, "font": font if font in designer.SAFE_FONTS else designer.SAFE_FONTS[0], "font_size": 13,
                "text_color": ink, "accent": accent, "grid": 8}
    return {"mode": "freeform", "settings": settings, "nodes": nodes}
