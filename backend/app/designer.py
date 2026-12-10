"""Turn a designer layout (JSON blocks) into email-safe signature HTML.

The output uses only nested tables and inline styles, which is what Outlook (Word renderer),
Outlook on the web, Gmail and Apple Mail all display the same way. Text typed in the designer
is HTML-escaped; {{placeholders}} pass through and are filled per employee by rendering.render.

A design looks like:
    {"settings": {"font": "...", "text_color": "#..", "accent": "#..", "width": 560, "font_size": 13,
                  "rows": [{"id": "r1", "divider": false,
                            "columns": [{"width": 30, "align": "left", "valign": "top"}, {...}]}]},
     "blocks": [{"id": "b1", "type": "name", "row": "r1", "col": 1, "props": {...}}, ...]}

Rows stack top to bottom; a row's columns sit side by side (tables, so Outlook keeps them).
Blocks are listed in order; a cell shows its blocks in that order. Older designs with
"layout": "stack" | "split" and "col": "left" | "right" are converted by normalize().
"""
from __future__ import annotations

import html
import re
from typing import Any

HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
PLACEHOLDER_URL = re.compile(r"^\{\{\w+\}\}$")
SAFE_FONTS = (
    "Arial, Helvetica, sans-serif",
    "Helvetica, Arial, sans-serif",
    "Verdana, Geneva, sans-serif",
    "Tahoma, Geneva, sans-serif",
    "'Segoe UI', Arial, sans-serif",
    "Georgia, 'Times New Roman', serif",
    "'Times New Roman', Times, serif",
    "'Trebuchet MS', Arial, sans-serif",
    "Calibri, Arial, sans-serif",
)
BLOCK_TYPES = (
    "logo", "photo", "name", "title", "contact", "text", "divider", "spacer",
    "social", "address", "button", "delegation", "verification", "banner", "disclaimer", "emoji",
    "image", "feedback",
)
# Where an element shows: every email, only new ones, or only replies and forwards.
SHOW_ON = {"new": "is_new", "replies": "is_reply"}
FEEDBACK_CHOICES = (("great", "Great"), ("ok", "OK"), ("poor", "Poor"))
# The emoji element offers exactly these three. HTML entities keep the stored HTML plain ASCII.
EMOJIS = {
    "sun": ("Sun", "&#9728;&#65039;"),
    "night": ("Night", "&#127769;"),
    "cloud": ("Cloud", "&#9729;&#65039;"),
}
SOCIAL_NETWORKS = {
    "linkedin": ("LinkedIn", "{{linkedin_url}}"),
    "twitter": ("X", "{{twitter_url}}"),
    "facebook": ("Facebook", "{{facebook_url}}"),
    "instagram": ("Instagram", "{{instagram_url}}"),
    "youtube": ("YouTube", "{{youtube_url}}"),
    # The company website from the Brand kit, as an icon beside the social ones.
    "website": ("Website", "{{website}}"),
    # No Brand kit field: shown only when a link is typed for the signature.
    "github": ("GitHub", ""),
    "whatsapp": ("WhatsApp", ""),
    "tiktok": ("TikTok", ""),
}
# Short marks for the round style, and each network's own colour.
SOCIAL_MARKS = {"linkedin": "in", "twitter": "X", "facebook": "f", "instagram": "IG", "youtube": "YT",
                "github": "GH", "whatsapp": "WA", "tiktok": "TT", "website": "www"}
SOCIAL_COLORS = {"linkedin": "#0a66c2", "twitter": "#000000", "facebook": "#1877f2", "instagram": "#c13584",
                 "youtube": "#ff0000", "github": "#24292f", "whatsapp": "#25d366", "tiktok": "#010101",
                 "website": "#5b6b7c"}
SOCIAL_STYLES = ("buttons", "circles", "text", "icons", "official")
# "official": the platforms' own icon files from the Brand kit (icons.py), unaltered, in an optional frame.
OFFICIAL_VARIANTS = ("colour", "black", "white")
OFFICIAL_FRAMES = ("none", "circle", "rounded", "square", "ring")
OFFICIAL_PX = (16, 20, 24, 28)
ICON_PX = {"small": 20, "medium": 24, "large": 30}
ICON_SHAPES = ("circle", "rounded", "square")
LOGO_VARIANTS = ("stacked", "icon", "mono", "light", "dark")
SOCIAL_SIZES = {"small": -3, "medium": -1, "large": 1}
CONTACT_FIELDS = {
    "phone": ("T", "{{phone}}", "tel:{{phone}}"),
    "mobile": ("M", "{{mobile}}", "tel:{{mobile}}"),
    "email": ("E", "{{email}}", "mailto:{{email}}"),
    "website": ("W", "{{website_label}}", "{{website}}"),
    # Each person's own, shown only when they have one.
    "office": ("A", "{{office}}", ""),
    "booking_url": ("B", "Book a meeting", "{{booking_url}}"),
    "personal_linkedin": ("in", "LinkedIn profile", "{{personal_linkedin}}"),
}
MAX_BLOCKS = 40
MAX_ROWS = 12
MAX_COLUMNS = 4
ALIGN = ("left", "center", "right")
VALIGN = ("top", "middle", "bottom")
MAX_FIXED_TEXT = 200


def fixed(value: Any) -> str:
    """Text typed in the designer to use instead of each person's own value ("" = per person)."""
    return " ".join(str(value or "").split())[:MAX_FIXED_TEXT]


def _contact_fixed(field: str, value: str) -> tuple[str, str]:
    """(shown text, link) for a contact value typed in the designer. Links are rebuilt, never copied."""
    if field in ("phone", "mobile"):
        digits = re.sub(r"[^0-9+]", "", value)
        return esc(value), (f"tel:{digits}" if digits else "")
    if field == "email":
        return esc(value), (f"mailto:{esc(value)}" if re.fullmatch(r"[^@\s<>\"']+@[^@\s<>\"']+", value) else "")
    bare = re.sub(r"^https?://", "", value, flags=re.I)
    if not re.fullmatch(r"[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+(/[^\s<>\"']*)?", bare):
        return esc(value), ""  # not a web address: shown as text, no link
    url = value if value.lower().startswith(("https://", "http://")) else f"https://{value}"
    return esc(bare.rstrip("/")), safe_url(url)


class DesignError(ValueError):
    pass


def esc(value: Any) -> str:
    return html.escape(str(value or ""), quote=True)


def color(value: Any, default: str) -> str:
    return value if isinstance(value, str) and HEX.match(value) else default


def number(value: Any, default: int, lo: int, hi: int) -> int:
    try:
        return max(lo, min(hi, int(value)))
    except (TypeError, ValueError):
        return default


def safe_url(value: Any, allow_mailto: bool = False) -> str:
    """Only http(s) URLs or a single {{placeholder}}; anything else (javascript:, data:) is dropped."""
    v = str(value or "").strip()
    if not v:
        return ""
    if PLACEHOLDER_URL.match(v):
        return v
    lowered = v.lower()
    if lowered.startswith(("https://", "http://")) or (allow_mailto and lowered.startswith(("mailto:", "tel:"))):
        return esc(v)
    return ""


def _row(r: Any, i: int) -> dict:
    r = r if isinstance(r, dict) else {}
    cols = r.get("columns") if isinstance(r.get("columns"), list) else []
    columns = []
    for c in cols[:MAX_COLUMNS] or [{}]:
        c = c if isinstance(c, dict) else {}
        width = number(c.get("width"), 0, 10, 90) if c.get("width") else 0  # percent of the signature; 0 = auto
        columns.append({
            "width": width,
            "align": c.get("align") if c.get("align") in ALIGN else "left",
            "valign": c.get("valign") if c.get("valign") in VALIGN else "top",
            # Added Dec 2026: shrink to its content (a photo or logo), so no gap opens beside it.
            "fit": bool(c.get("fit")) and not width,
            # Added 9 Dec 2026: a tinted panel (background) with its own inner space, e.g. the logo side of a card.
            "background": color(c.get("background"), ""),
            "padding": number(c.get("padding"), 0, 0, 32),
        })
    return {"id": str(r.get("id") or f"r{i + 1}")[:40], "columns": columns, "divider": bool(r.get("divider", False)),
            "background": color(r.get("background"), ""), "padding": number(r.get("padding"), 0, 0, 32),
            # Added Dec 2026: the vertical line's colour and thickness, and a line along the top of the row.
            "divider_color": color(r.get("divider_color"), ""), "divider_px": number(r.get("divider_px"), 2, 1, 6),
            "top_rule": color(r.get("top_rule"), ""), "top_rule_px": number(r.get("top_rule_px"), 3, 1, 8),
            # Added 9 Dec 2026: a card. A thin frame around the row, rounded corners, and a coloured left edge.
            # Classic Outlook for Windows draws the corners square; everything else keeps them.
            "frame": color(r.get("frame"), ""), "radius": number(r.get("radius"), 0, 0, 16),
            "edge": color(r.get("edge"), ""), "edge_px": number(r.get("edge_px"), 4, 1, 8)}


def _legacy_rows(layout: str, divider: bool, blocks: list) -> tuple[list[dict], list[tuple[str, int]]]:
    """Rows and each block's (row, column) for a design made before rows and columns existed."""
    if layout != "split":
        return [_row({"id": "r1"}, 0)], [("r1", 0)] * len(blocks)
    tail = ("banner", "disclaimer")
    rows = [_row({"id": "r1", "columns": [{"width": 0}, {"width": 0}], "divider": divider}, 0)]
    if any(isinstance(b, dict) and b.get("type") in tail for b in blocks):
        rows.append(_row({"id": "r2"}, 1))
    places = []
    for b in blocks:
        b = b if isinstance(b, dict) else {}
        places.append(("r2", 0) if b.get("type") in tail else ("r1", 0 if b.get("col") == "left" else 1))
    return rows, places


def normalize(design: Any) -> dict:
    """Validate and fill defaults. Raises DesignError on structural problems."""
    if not isinstance(design, dict):
        raise DesignError("Design must be an object")
    if design.get("mode") == "freeform":
        from . import freeform  # elements placed anywhere (freeform.py)
        return freeform.normalize(design)
    s = design.get("settings") or {}
    blocks = design.get("blocks") or []
    if not isinstance(blocks, list):
        raise DesignError("blocks must be a list")
    if len(blocks) > MAX_BLOCKS:
        raise DesignError(f"A signature can have at most {MAX_BLOCKS} blocks")
    font = s.get("font") if s.get("font") in SAFE_FONTS else SAFE_FONTS[0]
    if isinstance(s.get("rows"), list) and s["rows"]:
        if len(s["rows"]) > MAX_ROWS:
            raise DesignError(f"A signature can have at most {MAX_ROWS} rows")
        rows, seen = [], set()
        for i, r in enumerate(s["rows"]):
            row = _row(r, i)
            if row["id"] in seen:
                row["id"] = f"r{i + 1}x"
            seen.add(row["id"])
            rows.append(row)
        by_id = {r["id"]: r for r in rows}
        places = []
        for b in blocks:
            b = b if isinstance(b, dict) else {}
            row = by_id.get(str(b.get("row") or "")) or rows[0]
            col = b.get("col") if isinstance(b.get("col"), int) and not isinstance(b.get("col"), bool) else 0
            places.append((row["id"], max(0, min(col, len(row["columns"]) - 1))))
    else:
        rows, places = _legacy_rows(s.get("layout"), bool(s.get("divider", True)), blocks)
    settings = {
        "layout": "grid",
        "font": font,
        "text_color": color(s.get("text_color"), "#1f2933"),
        "accent": color(s.get("accent"), "#2878d0"),
        "muted": color(s.get("muted"), "#5b6b7c"),
        "width": number(s.get("width"), 560, 280, 700),
        "font_size": number(s.get("font_size"), 13, 10, 16),
        "rows": rows,
    }
    out = []
    for i, (b, (row_id, col)) in enumerate(zip(blocks, places)):
        if not isinstance(b, dict) or b.get("type") not in BLOCK_TYPES:
            raise DesignError(f"Block {i + 1} has an unknown type")
        out.append({
            "id": str(b.get("id") or f"b{i + 1}")[:40],
            "type": b["type"],
            "row": row_id,
            "col": col,
            "props": b.get("props") if isinstance(b.get("props"), dict) else {},
        })
    return {"settings": settings, "blocks": out}


def _type_style(p: dict) -> str:
    """Optional typography on text elements (added Dec 2026; older designs simply don't set these):
    upper-case, letter spacing, and a font of its own (from the safe list)."""
    out = ""
    if p.get("transform") == "upper":
        out += "text-transform:uppercase;"
    ls = number(p.get("letter_spacing"), 0, 0, 4)
    if ls:
        out += f"letter-spacing:{ls}px;"
    if p.get("font") in SAFE_FONTS:
        out += f"font-family:{p['font']};"
    if p.get("italic"):
        out += "font-style:italic;"
    return out


def _cell(content: str, style: str = "", pad: str = "2px 0") -> str:
    return f'<tr><td style="padding:{pad};{style}">{content}</td></tr>'



def _official_icons(p: dict, nets: list[str], own_urls: dict, accent: str) -> str:
    """A row (or column) of the platforms' official icons, each linked to its profile.

    Each icon is a PNG from /icons/o/... : the Brand kit's uploaded official file, unaltered, drawn at 3x and
    shown at a fixed size, with descriptive alt text. Laid out in a table so Outlook keeps the spacing."""
    from .config import settings
    variant = p.get("variant") if p.get("variant") in OFFICIAL_VARIANTS else "colour"
    frame = p.get("frame") if p.get("frame") in OFFICIAL_FRAMES else "none"
    tile = color(p.get("tile"), "#eef1f5" if frame != "ring" else accent)[1:].lower()
    # On a dark tile the platforms ask for their white version (LinkedIn, Facebook, X), so use it.
    if frame in ("circle", "rounded", "square") and sum(int(tile[i:i + 2], 16) for i in (0, 2, 4)) < 384:
        variant = "white"
    px = int(p.get("px")) if str(p.get("px")).isdigit() and int(p.get("px")) in OFFICIAL_PX else 20
    gap = number(p.get("gap"), 8, 0, 24)
    vertical = p.get("direction") == "column"
    align = p.get("align") if p.get("align") in ("left", "center", "right") else "left"
    label_color = color(p.get("label_color"), "#5b6b7c")
    labels = bool(p.get("labels"))
    cells = []
    for n in nets:
        label, url = SOCIAL_NETWORKS[n]
        if n == "linkedin" and p.get("linkedin_from") == "person":
            url = "{{linkedin_link}}"
        own = safe_url(fixed(own_urls.get(n)))
        if not own and not url:
            continue
        href = own or url
        src = f"{settings.base_url}/icons/o/{n}/{variant}/{frame}/{tile}/{px}.png?v={{{{icon_v}}}}"
        img = (f'<img src="{src}" width="{px}" height="{px}" alt="{{{{company}}}} on {label}" '
               f'style="display:block;border:0;outline:none;width:{px}px;height:{px}px;">')
        text = (f'<td style="padding-left:6px;vertical-align:middle;font-size:12px;line-height:{px}px;">'
                f'<a href="{href}" style="color:{label_color};text-decoration:none;">{label}</a></td>') if labels else ""
        pad = f"padding:0 0 {gap}px 0;" if vertical else f"padding:0 {gap}px 0 0;"
        cell = (f'<td style="{pad}vertical-align:middle;"><table cellpadding="0" cellspacing="0" border="0"><tr>'
                f'<td style="vertical-align:middle;"><a href="{href}" style="text-decoration:none;">{img}</a></td>{text}'
                f'</tr></table></td>')
        if vertical:
            cell = f"<tr>{cell}</tr>"
        field = url.strip("{}")
        cells.append(cell if own else f"{{{{#{field}}}}}{cell}{{{{/{field}}}}}")
    if not cells:
        return ""
    body = "".join(cells) if vertical else f"<tr>{''.join(cells)}</tr>"
    row = f'<table cellpadding="0" cellspacing="0" border="0" align="{align}">{body}</table>'
    return _cell(row, f"text-align:{align};", "6px 0 2px")


def render_block(b: dict, s: dict) -> str:
    p = b["props"]
    t = b["type"]
    fs = s["font_size"]
    accent = color(p.get("color"), s["accent"])
    s_accent = color(s.get("accent"), "#2878d0")  # the signature's brand colour, whatever this element's own colour
    muted = s["muted"]
    if t == "logo" and not p.get("src") and p.get("variant") in LOGO_VARIANTS:
        # A version of the logo from the Brand kit, or the main logo when that version isn't uploaded.
        v = p["variant"]
        width = number(p.get("width"), 120, 16, 300)
        alt = esc(p.get("alt") or "{{company}}")
        link = safe_url(p.get("link") or "{{website}}")

        def logo_img(src: str) -> str:
            img = (f'<img src="{src}" width="{width}" alt="{alt}" '
                   f'style="display:block;border:0;width:{width}px;max-width:{width}px;height:auto;">')
            return _cell(f'<a href="{link}" style="text-decoration:none;">{img}</a>' if link else img, pad="0 0 8px")
        return (f"{{{{#logo_{v}}}}}{logo_img('{{logo_' + v + '}}')}{{{{/logo_{v}}}}}"
                f"{{{{^logo_{v}}}}}{{{{#logo_url}}}}{logo_img('{{logo_url}}')}{{{{/logo_url}}}}{{{{/logo_{v}}}}}")
    if t == "logo":
        src = safe_url(p.get("src") or "{{logo_url}}")
        width = number(p.get("width"), 120, 40, 300)
        if not src:
            return ""
        img = (f'<img src="{src}" width="{width}" alt="{esc(p.get("alt") or "{{company}}")}" '
               f'style="display:block;border:0;width:{width}px;max-width:{width}px;height:auto;">')
        link = safe_url(p.get("link") or "{{website}}")
        if link:
            img = f'<a href="{link}" style="text-decoration:none;">{img}</a>'
        body = _cell(img, pad="0 0 8px")
        return f"{{{{#logo_url}}}}{body}{{{{/logo_url}}}}" if src == "{{logo_url}}" else body
    if t == "photo":
        size = number(p.get("size"), 72, 40, 140)
        radius = "50%" if p.get("shape", "circle") == "circle" else ("0" if p.get("shape") == "square" else "6px")
        ring = color(p.get("ring"), "")  # an optional thin ring in a colour (Dec 2026)
        edge = f"border:2px solid {ring};" if ring else "border:0;"
        img = (f'<img src="{{{{photo_url}}}}" width="{size}" height="{size}" alt="{{{{name}}}}" '
               f'style="display:block;{edge}width:{size}px;height:{size}px;border-radius:{radius};">')
        return "{{#photo_url}}" + _cell(img, pad="0 0 8px") + "{{/photo_url}}"
    if t == "name":
        size = number(p.get("size"), fs + 4, 12, 26)
        weight = "bold" if p.get("bold", True) else "normal"
        c = color(p.get("color"), s["text_color"])
        own = esc(fixed(p.get("text")))
        text = own or "{{name}}"
        if not own:
            # Each person's credentials ("MBA, PMP") and pronouns, when they have them.
            if p.get("show_credentials", True) is not False:
                text += "{{#credentials}}, {{credentials}}{{/credentials}}"
            if p.get("show_pronouns", True) is not False:
                muted = s.get("muted") or "#6b7785"
                text += (f'{{{{#pronouns}}}} <span style="font-size:{max(10, size - 5)}px;font-weight:normal;'
                         f'color:{muted};">({{{{pronouns}}}})</span>{{{{/pronouns}}}}')
        return _cell(text, f"font-size:{size}px;font-weight:{weight};color:{c};line-height:1.3;{_type_style(p)}", "0 0 2px")
    if t == "title":
        show_dept = p.get("show_department", True)
        show_company = p.get("show_company", False)
        own = esc(fixed(p.get("text")))
        parts = [own or "{{job_title}}"]
        # A separator only after something: someone with no job title gets "Sales | Company", not "| Sales".
        if show_dept and not own:
            parts.append("{{#department}}{{#job_title}} | {{/job_title}}{{department}}{{/department}}")
        if show_company:
            if own:
                parts.append(" | {{company}}")
            else:
                parts.append("{{#job_title}} | {{/job_title}}{{^job_title}}{{#department}} | {{/department}}{{/job_title}}{{company}}")
        size = number(p.get("size"), fs, 9, 18)
        weight = "font-weight:bold;" if p.get("bold") else ""
        return _cell("".join(parts), f"font-size:{size}px;color:{color(p.get('color'), accent)};{weight}{_type_style(p)}", "0 0 6px")
    if t == "contact":
        fields = p.get("fields") or ["phone", "mobile", "email", "website"]
        inline = p.get("inline", False)
        typed = p.get("values") if isinstance(p.get("values"), dict) else {}
        labels = p.get("labels") if isinstance(p.get("labels"), dict) else {}
        show_labels = p.get("show_labels", True) is not False
        ink = color(p.get("color"), s["text_color"])
        items = []
        for f in fields:
            if f not in CONTACT_FIELDS:
                continue
            label, value, href = CONTACT_FIELDS[f]
            own = fixed(typed.get(f))
            if own:
                value, href = _contact_fixed(f, own)
            a = (f'<a href="{href}" style="color:{ink};text-decoration:none;">{value}</a>' if href else value)
            if labels.get(f) is not None:
                label = esc(fixed(labels.get(f))[:20])  # "" hides this label
            if show_labels and p.get("label_style") == "icons":
                # A small round pictogram in the accent colour instead of a letter.
                from .config import settings
                kind = {"booking_url": "website", "personal_linkedin": "website", "office": "address"}.get(f, f)
                px = max(14, fs + 3)
                item = (f'<img src="{settings.base_url}/icons/glyph/{kind}/{s_accent[1:].lower()}/{px}.png" width="{px}" height="{px}" '
                        f'alt="" style="display:inline-block;border:0;width:{px}px;height:{px}px;vertical-align:middle;">&nbsp;&nbsp;{a}')
            else:
                lc = color(p.get("label_color"), accent)
                item = f'<span style="color:{lc};font-weight:bold;">{label}</span>&nbsp;{a}' if show_labels and label else a
            # A typed value is always shown; a per-person one only when that person has it.
            items.append(("" if own else f, item))

        def section(f: str, body: str) -> str:
            return f"{{{{#{f}}}}}{body}{{{{/{f}}}}}" if f else body
        if inline:
            mark = {"bar": "|", "dot": "&bull;", "slash": "/"}.get(p.get("separator"))
            sep = (f'&nbsp;&nbsp;<span style="color:{color(p.get("separator_color"), "#c3ccd6")};">{mark}</span>&nbsp;&nbsp;'
                   if mark else "&nbsp;&nbsp;")
            joined = "".join(section(f, f"{sep if n else ''}{item}") for n, (f, item) in enumerate(items))
            return _cell(joined, f"font-size:{fs - 1}px;color:{ink};")
        return "".join(section(f, _cell(item, f"font-size:{fs - 1}px;color:{ink};", "1px 0")) for f, item in items)
    if t == "text":
        text = esc(p.get("text", "")).replace("\n", "<br>")
        size = number(p.get("size"), fs - 1, 9, 20)
        c = color(p.get("color"), s["text_color"])
        style = (f"font-size:{size}px;color:{c};" + ("font-style:italic;" if p.get("italic") else "")
                 + ("font-weight:bold;" if p.get("bold") else "") + _type_style(p))
        link = safe_url(p.get("link"), allow_mailto=True)
        if text and link:
            deco = "none" if p.get("underline") is False else "underline"
            text = f'<a href="{link}" style="color:{c};text-decoration:{deco};">{text}</a>'
        return _cell(text, style, "4px 0") if text else ""
    if t == "image":
        src = safe_url(p.get("src"))
        if not src:
            return ""  # nothing uploaded yet
        width = number(p.get("width"), 160, 16, 600)
        radius = number(p.get("radius"), 0, 0, 50)
        img = (f'<img src="{src}" width="{width}" alt="{esc(p.get("alt") or "")}" '
               f'style="display:block;border:0;width:{width}px;max-width:100%;height:auto;'
               f'{f"border-radius:{radius}px;" if radius else ""}">')
        link = safe_url(p.get("link"), allow_mailto=True)
        if link:
            img = f'<a href="{link}" style="text-decoration:none;">{img}</a>'
        return _cell(img, "", "4px 0")
    if t == "feedback":
        question = esc(fixed(p.get("question")) or "How did we do?")
        tint = color(p.get("color"), accent)
        labels = p.get("labels") if isinstance(p.get("labels"), dict) else {}
        links = "".join(
            f'<a href="{{{{feedback_url}}}}/{key}" style="display:inline-block;margin:0 6px 0 0;padding:3px 10px;'
            f'border:1px solid {tint};border-radius:3px;color:{tint};font-size:{fs - 2}px;font-weight:bold;'
            f'text-decoration:none;">{esc(fixed(labels.get(key))[:20]) or default}</a>'
            for key, default in FEEDBACK_CHOICES
        )
        return ("{{#feedback_url}}" + _cell(f'<span style="color:{muted};font-size:{fs - 1}px;">{question}</span>&nbsp; {links}',
                                            "", "6px 0 2px") + "{{/feedback_url}}")
    if t == "divider":
        c = color(p.get("color"), "#e1e6ec")
        thick = number(p.get("thickness"), 1, 1, 6)
        return (f'<tr><td style="padding:8px 0;"><table cellpadding="0" cellspacing="0" border="0" width="100%">'
                f'<tr><td style="border-top:{thick}px solid {c};font-size:1px;line-height:1px;">&nbsp;</td></tr>'
                f"</table></td></tr>")
    if t == "emoji":
        choice = p.get("emoji") if p.get("emoji") in EMOJIS else "sun"
        size = number(p.get("size"), 20, 12, 36)
        label, entity = EMOJIS[choice]
        return _cell(f'<span role="img" aria-label="{label}" style="font-size:{size}px;line-height:1;">{entity}</span>', "", "4px 0")
    if t == "spacer":
        h = number(p.get("height"), 8, 2, 40)
        return f'<tr><td style="height:{h}px;font-size:1px;line-height:1px;">&nbsp;</td></tr>'
    if t == "social":
        nets = [n for n in (p.get("networks") or ["linkedin", "twitter"]) if n in SOCIAL_NETWORKS]
        own_urls = p.get("urls") if isinstance(p.get("urls"), dict) else {}
        style = p.get("style") if p.get("style") in SOCIAL_STYLES else "buttons"
        size = fs + SOCIAL_SIZES.get(p.get("size"), SOCIAL_SIZES["small"])
        scheme = p.get("colors") if p.get("colors") in ("accent", "network", "grey", "custom") else "accent"
        if style == "official":
            return _official_icons(p, nets, own_urls, accent)
        links = []
        for n in nets:
            label, url = SOCIAL_NETWORKS[n]
            if n == "linkedin" and p.get("linkedin_from") == "person":
                url = "{{linkedin_link}}"  # each person's profile, else the company page
            field = url.strip("{}")
            own = safe_url(fixed(own_urls.get(n)))  # a link typed for this signature, else the Brand kit's
            if not own and not url:
                continue  # a network the Brand kit has no field for needs a typed link
            tint = {"accent": accent, "network": SOCIAL_COLORS[n], "grey": "#5b6b7c"}.get(scheme, color(p.get("color"), accent))
            if style == "icons":
                # PNG icons, the same in every email app (Outlook included): the icon uploaded for this
                # network in the Brand kit if there is one, otherwise SignGuard's own (icons.py).
                from .config import settings
                px = ICON_PX.get(p.get("size"), ICON_PX["small"])
                shape = p.get("icon_shape") if p.get("icon_shape") in ICON_SHAPES else "circle"
                look = f'width="{px}" height="{px}" alt="{label}" style="display:block;border:0;width:{px}px;height:{px}px;"'
                link = f'<a href="{own or url}" style="display:inline-block;margin-right:7px;text-decoration:none;">'
                own_icon = f"{link}<img src=\"{{{{icon_{n}}}}}\" {look}></a>"
                # White icons (on a coloured band) get their mark in the accent colour so it stays visible.
                query = [f"shape={shape}"] if shape != "circle" else []
                if tint.lower() in ("#ffffff", "#fff"):
                    query.append(f"ink={s_accent[1:].lower()}")
                made = (f'{link}<img src="{settings.base_url}/icons/{n}/{tint[1:].lower()}/{px}.png'
                        f'{("?" + "&amp;".join(query)) if query else ""}" {look}></a>')
                a = f"{{{{#icon_{n}}}}}{own_icon}{{{{/icon_{n}}}}}{{{{^icon_{n}}}}}{made}{{{{/icon_{n}}}}}"
            elif style == "text":
                # Spacing, not separators: a person without one of the links would get a stray "·".
                a = (f'<a href="{own or url}" style="display:inline-block;margin-right:14px;color:{tint};'
                     f'font-size:{size}px;font-weight:bold;text-decoration:none;">{label}</a>')
            elif style == "circles":
                box = size * 2 + 2
                a = (f'<a href="{own or url}" title="{label}" style="display:inline-block;margin-right:6px;width:{box}px;'
                     f'height:{box}px;line-height:{box}px;text-align:center;background:{tint};color:#ffffff;'
                     f'border-radius:50%;font-size:{size}px;font-weight:bold;text-decoration:none;">{SOCIAL_MARKS[n]}</a>')
            else:
                a = (f'<a href="{own or url}" style="display:inline-block;margin-right:6px;padding:3px 8px;'
                     f'background:{tint};color:#ffffff;border-radius:3px;font-size:{size}px;text-decoration:none;'
                     f'font-weight:bold;">{label}</a>')
            links.append(a if own else f"{{{{#{field}}}}}{a}{{{{/{field}}}}}")
        return _cell("".join(links), "", "6px 0 2px") if links else ""
    if t == "address":
        own = esc(fixed(p.get("text")))
        style = f"font-size:{fs - 2}px;color:{color(p.get('color'), muted)};"
        pin = ""
        if p.get("icon"):
            from .config import settings
            px = max(14, fs + 3)
            pin = (f'<img src="{settings.base_url}/icons/glyph/address/{s_accent[1:].lower()}/{px}.png" width="{px}" height="{px}" '
                   f'alt="" style="display:inline-block;border:0;width:{px}px;height:{px}px;vertical-align:middle;">&nbsp;&nbsp;')
        return _cell(pin + own, style, "2px 0") if own else "{{#address}}" + _cell(pin + "{{address}}", style, "2px 0") + "{{/address}}"
    if t == "button":
        # "booking": each person's own booking link, and no button for anyone without one.
        per_person = p.get("link_to") == "booking"
        to_site = p.get("link_to") == "website"
        url = "{{booking_url}}" if per_person else "{{website}}" if to_site else safe_url(p.get("url"))
        label = esc(p.get("label") or "Book a meeting")
        if not url:
            return ""
        bg = color(p.get("color"), accent)
        if p.get("arrow"):
            label += "&nbsp;&rarr;"
        # Filled, outlined or pill-shaped (round ends; square in older Outlook for Windows).
        look = p.get("style") if p.get("style") in ("outline", "pill") else "filled"
        if look == "outline":
            paint = f"background:#ffffff;color:{bg};border:1.5px solid {bg};border-radius:4px;"
        elif look == "pill":
            paint = f"background:{bg};color:#ffffff;border:1.5px solid {bg};border-radius:18px;"
        else:
            paint = f"background:{bg};color:#ffffff;border:1.5px solid {bg};border-radius:4px;"
        cell = _cell(
            f'<a href="{url}" style="display:inline-block;padding:7px 16px;{paint}'
            f'font-size:{fs - 1}px;font-weight:bold;letter-spacing:0.3px;text-decoration:none;">{label}</a>',
            "", "8px 0 2px",
        )
        if to_site:
            return "{{#website}}" + cell + "{{/website}}"
        return "{{#booking_url}}" + cell + "{{/booking_url}}" if per_person else cell
    if t == "delegation":
        prefix = esc(fixed(p.get("prefix"))[:60]) or "on behalf of"
        return ("{{#on_behalf_of}}" + _cell(
            f"{prefix} <b>{{{{on_behalf_of}}}}</b>{{{{#on_behalf_title}}}}, {{{{on_behalf_title}}}}{{{{/on_behalf_title}}}}",
            f"font-size:{fs - 1}px;color:{muted};", "0 0 4px") + "{{/on_behalf_of}}")
    if t == "verification":
        prefix = esc(fixed(p.get("prefix"))[:120]) or "Verify this email at {{verify_url}} with code"
        return ("{{#verification_code}}" + _cell(
            f'<span style="color:{muted};">{prefix}</span> '
            f'<b style="color:{s["text_color"]};letter-spacing:1px;">{{{{verification_code}}}}</b>',
            f"font-size:{fs - 3}px;", "8px 0 0") + "{{/verification_code}}")
    if t == "banner":
        return "<!--sg:banner-->"
    if t == "disclaimer":
        return "<!--sg:disclaimer-->"
    return ""


# Editor mode only: each block's rows sit in one marked row so the canvas can find, select and
# drag the block. Never stored, published or sent; strip_editor_marks() gives back the normal HTML.
EDITOR_OPEN = re.compile(r'<tr data-sg-block="[^"]*" data-sg-type="\w+"><td><table cellpadding="0" cellspacing="0" border="0" width="100%">')
EDITOR_CLOSE = "</table></td></tr><!--/sg-block-->"


def strip_editor_marks(editor_html: str) -> str:
    return EDITOR_OPEN.sub("", editor_html).replace(EDITOR_CLOSE, "")


def _gap(px: int) -> str:
    return f'<tr><td style="height:{px}px;font-size:1px;line-height:1px;">&nbsp;</td></tr>'


def _rows(blocks: list[dict], s: dict, marks: bool = False) -> str:
    out = []
    for b in blocks:
        r = render_block(b, s)
        p = b["props"]
        if r.startswith("<!--sg:"):
            # Markers sit in their own row so the inserted banner/disclaimer gets full width.
            r = f"<tr><td>{r}</td></tr>"
        elif r:
            above, below = number(p.get("space_above"), 0, 0, 40), number(p.get("space_below"), 0, 0, 40)
            r = (_gap(above) if above else "") + r + (_gap(below) if below else "")
            if p.get("align") in ("center", "right"):
                # A nested table with align is what keeps a picture or text at the right in Outlook too.
                a = p["align"]
                r = (f'<tr><td align="{a}" style="text-align:{a};"><table cellpadding="0" cellspacing="0" border="0" '
                     f'align="{a}">{r}</table></td></tr>')
            # Banner and disclaimer always show: without their marker SignGuard would add them at the end.
            flag = SHOW_ON.get(p.get("show_on"))
            if flag:
                r = f"{{{{#{flag}}}}}{r}{{{{/{flag}}}}}"
        if marks:
            # Kept even when empty, so the editor can show "hidden in email" for it.
            r = (f'<tr data-sg-block="{esc(b["id"])}" data-sg-type="{b["type"]}"><td>'
                 f'<table cellpadding="0" cellspacing="0" border="0" width="100%">{r}{EDITOR_CLOSE}')
        if r:
            out.append(r)
    return "\n".join(out)


def _cell_td(blocks: list[dict], s: dict, row: dict, i: int, first: bool, last: bool, marks: bool) -> str:
    col = row["columns"][i]
    style = f"padding:0 {0 if last else 16}px 0 {0 if first else 16}px;"
    if col.get("padding") or col.get("background"):
        p = col.get("padding") or 12
        style = f"padding:{p}px {p + 4}px;"
    bg_attr = ""
    if col.get("background"):
        bg_attr = f' bgcolor="{col["background"]}"'
        style += f'background:{col["background"]};'
        r = max(0, row.get("radius", 0) - 1)
        if r:
            style += f"border-radius:{r if first else 0}px {r if last else 0}px {r if last else 0}px {r if first else 0}px;"
    if row["divider"] and not last:
        style += f'border-right:{row["divider_px"]}px solid {row["divider_color"] or s["accent"]};'
    if col["align"] != "left":
        style += f'text-align:{col["align"]};'
    width = ""
    if col.get("fit"):
        width = ' width="1"'
        style += "width:1px;white-space:nowrap;"
    elif col["width"]:
        px = round(s["width"] * col["width"] / 100)
        width = f' width="{px}"'
        style += f"width:{px}px;"
    inner_align = f' align="{col["align"]}"' if col["align"] != "left" else ""
    return (f'<td valign="{col["valign"]}"{width}{bg_attr} style="{style}">'
            f'<table cellpadding="0" cellspacing="0" border="0"{inner_align}>{_rows(blocks, s, marks)}</table></td>')


def compile_design(design: Any, marks: bool = False) -> str:
    if isinstance(design, dict) and design.get("mode") == "freeform":
        from . import freeform
        return freeform.compile_design(design)
    d = normalize(design)
    s, blocks = d["settings"], d["blocks"]
    base = (f'font-family:{s["font"]};font-size:{s["font_size"]}px;line-height:1.45;'
            f'color:{s["text_color"]};max-width:{s["width"]}px;')
    table = f'<table cellpadding="0" cellspacing="0" border="0" style="{base}">'
    parts = []
    for row in s["rows"]:
        cells = [[b for b in blocks if b["row"] == row["id"] and b["col"] == i] for i in range(len(row["columns"]))]
        simple = (len(cells) == 1 and row["columns"][0]["align"] == "left" and not row["background"] and not row["padding"]
                  and not row["top_rule"] and not row.get("frame") and not row.get("edge") and not row["columns"][0].get("background"))
        if simple:
            # One plain column: its blocks are rows of the signature itself.
            body = _rows(cells[0], s, marks)
            if body:
                parts.append(body)
            continue
        filled = [i for i, c in enumerate(cells) if c]  # an empty column takes no room in email
        if not filled:
            continue
        tds = "".join(_cell_td(cells[i], s, row, i, k == 0, k == len(filled) - 1, marks) for k, i in enumerate(filled))
        bg = f' bgcolor="{row["background"]}"' if row["background"] else ""
        box = (f'padding:{row["padding"]}px;' if row["padding"] else "") + (f'background:{row["background"]};' if row["background"] else "")
        if row["top_rule"]:
            box += f'border-top:{row["top_rule_px"]}px solid {row["top_rule"]};'
            if not row["padding"]:
                box += "padding-top:10px;"
        if row.get("frame"):
            box += f'border:1px solid {row["frame"]};'
        if row.get("edge"):
            box += f'border-left:{row["edge_px"]}px solid {row["edge"]};'
        if row.get("radius") and (row.get("frame") or row.get("edge") or row["background"]):
            box += f'border-radius:{row["radius"]}px;'
        width = ' width="100%"' if row["background"] else ""
        parts.append(f'<tr><td{bg} style="{box}"><table cellpadding="0" cellspacing="0" border="0"{width}><tr>{tds}</tr></table></td></tr>')
    return f"{table}\n" + "\n".join(parts) + "\n</table>"


# ---------- rebuilding a signature written in HTML before the designer existed ----------

_PIECE = re.compile(r"<tr\b[^>]*>(.*?)</tr>|<!--sg:(banner|disclaimer)-->", re.S | re.I)
_TABLE_STYLE = re.compile(r'<table\b[^>]*\bstyle="([^"]*)"', re.I)
_FONT_FAMILY = re.compile(r"font-family\s*:\s*([^;\"]+)", re.I)
_FONT_SIZE = re.compile(r"font-size\s*:\s*(\d+)px", re.I)
_TEXT_COLOR = re.compile(r"(?<![-\w])color\s*:\s*(#[0-9a-fA-F]{6})", re.I)
_VARIABLE = re.compile(r"\{\{(\w+)\}\}")
_SECTION = re.compile(r"\{\{[#/]\w+\}\}")
_TAG = re.compile(r"<[^>]+>")
# Placeholders a text element may keep as they are (everything else maps to an element).
_TEXT_ONLY = {"company", "brand_color"}


def from_html(source: str, brand: dict | None = None) -> dict:
    """Rebuild an older HTML signature as a design: the same fields in the same order, with its font,
    text size and colours. Labels such as "Phone:" become the designer's own; text lines are kept."""
    brand = brand or {}
    source = source or ""
    m = _TABLE_STYLE.search(source)
    table_style = m.group(1) if m else ""
    font = SAFE_FONTS[0]
    fam = _FONT_FAMILY.search(table_style)
    if fam:
        first = fam.group(1).split(",")[0].strip(" '\"").lower()
        font = next((f for f in SAFE_FONTS if f.split(",")[0].strip(" '").lower() == first), font)
    size = _FONT_SIZE.search(table_style)
    text_color = _TEXT_COLOR.search(table_style)
    settings = {
        "layout": "stack", "font": font,
        "font_size": number(size.group(1) if size else 13, 13, 10, 16),
        "text_color": text_color.group(1) if text_color else color(brand.get("secondary_color"), "#1f2933"),
        "accent": color(brand.get("primary_color"), "#2878d0"),
        "width": 560,
    }
    blocks: list[dict] = []
    contact: list[str] = []

    def add(kind: str, **props: Any) -> None:
        blocks.append({"id": f"b{len(blocks) + 1}", "type": kind, "col": "right", "props": props})

    def flush() -> None:
        if contact:
            add("contact", fields=list(contact))
            contact.clear()

    for piece in _PIECE.finditer(source):
        if piece.group(2):
            flush()
            add(piece.group(2).lower())
            continue
        row = piece.group(1)
        names = set(_VARIABLE.findall(row))
        px = _FONT_SIZE.search(row)
        tint = _TEXT_COLOR.search(row)
        style: dict[str, Any] = {}
        if px:
            style["size"] = int(px.group(1))
        if tint:
            style["color"] = tint.group(1)
        found = False
        if "logo_url" in names:
            flush(); add("logo"); found = True
        if "photo_url" in names:
            flush(); add("photo"); found = True
        if "name" in names:
            flush()
            add("name", bold=("bold" in row.lower() or "<b>" in row.lower()), **style)
            found = True
        if "on_behalf_of" in names:
            flush(); add("delegation"); found = True
            if "color" in style:
                settings["muted"] = style["color"]  # delegation and verification lines use it
        if "job_title" in names:
            flush()
            add("title", show_department="department" in names, show_company="company" in names,
                **({"color": style["color"]} if "color" in style and "name" not in names else {}))
            found = True
        for f in ("phone", "mobile", "email", "website"):
            if (f in names or (f == "website" and "website_label" in names)) and f not in contact:
                contact.append(f)
                found = True
        if "address" in names:
            flush(); add("address"); found = True
        nets = [n for n, (_, url) in SOCIAL_NETWORKS.items() if url.strip("{}") in names]
        if nets:
            flush(); add("social", networks=nets); found = True
        if "verification_code" in names:
            flush(); add("verification"); found = True
        if not found and names <= _TEXT_ONLY:
            text = html.unescape(_TAG.sub("", _SECTION.sub("", row.replace("<br>", "\n")))).strip()
            if text:
                flush()
                add("text", text=text, **style)
            elif "border-top" in row.lower() or "<hr" in row.lower():
                flush(); add("divider")
    flush()
    if not any(b["type"] in ("name", "title", "contact") for b in blocks):
        return normalize(starter("corporate", brand))
    # Without markers, SignGuard added the banner and disclaimers at the end; the elements keep that.
    for kind in ("banner", "disclaimer"):
        if not any(b["type"] == kind for b in blocks):
            add(kind)
    return normalize({"settings": settings, "blocks": blocks})


# ---------- starter layouts used by the designer and the AI generator ----------

def starter(kind: str, brand: dict | None = None) -> dict:
    made = premium(kind, brand)
    if made is not None:
        return made
    brand = brand or {}
    accent = brand.get("primary_color") or "#2878d0"
    text = brand.get("secondary_color") or "#1f2933"
    font = brand.get("font_family") if brand.get("font_family") in SAFE_FONTS else SAFE_FONTS[0]
    base = {"font": font, "text_color": text, "accent": accent, "width": 560, "font_size": 13}

    def blk(n: int, t: str, col: str = "right", **props) -> dict:
        return {"id": f"b{n}", "type": t, "col": col, "props": props}

    def grid(rows: list[dict], blocks: list[tuple[str, int, str, dict]], **extra) -> dict:
        return {"settings": {**base, **extra, "rows": rows},
                "blocks": [{"id": f"b{n + 1}", "type": t, "row": r, "col": c, "props": props}
                           for n, (r, c, t, props) in enumerate(blocks)]}

    def tint(hex_: str, amount: float) -> str:
        """The colour mixed with white (amount 0.9 = 90% white): light backgrounds that follow the brand."""
        h = hex_.lstrip("#")
        r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
        return "#" + "".join(f"{round(c + (255 - c) * amount):02x}" for c in (r, g, b))

    tail = [("verification", {}), ("banner", {}), ("disclaimer", {})]

    def rows(*spec: tuple[dict, list[tuple[int, str, dict]]], **extra) -> dict:
        """Rows given as (row settings, [(column, element, props), ...])."""
        out_rows, out_blocks = [], []
        for n, (row, items) in enumerate(spec, 1):
            out_rows.append({"id": f"r{n}", **row})
            out_blocks += [(f"r{n}", c, t, props) for c, t, props in items]
        return grid(out_rows, out_blocks, **extra)

    # ---- the gallery (2 Dec 2026): designs following the Brand kit's colours and font
    if kind == "official":
        # The full company signature: logo, name and every detail with round contact icons, then a band
        # in the brand colour with the website and the social icons, then the legal line.
        return rows(
            ({"divider": True, "padding": 4, "columns": [{"width": 32, "valign": "middle", "align": "center"}, {"valign": "middle"}]},
             [(0, "logo", {"width": 150}),
              (1, "name", {"size": 20, "color": text}), (1, "title", {"show_company": True}), (1, "delegation", {}),
              (1, "spacer", {"height": 4}),
              (1, "contact", {"fields": ["phone", "mobile", "email", "website"], "label_style": "icons"}),
              (1, "address", {"icon": True})]),
            ({"background": accent, "padding": 8, "columns": [{"valign": "middle"}, {"width": 46, "align": "right", "valign": "middle"}]},
             [(0, "text", {"text": "{{website_label}}", "color": "#ffffff", "bold": True, "size": 13}),
              (1, "social", {"style": "official", "variant": "white", "px": 24, "icon_shape": "circle",
                             "linkedin_from": "person",
                             "networks": ["linkedin", "youtube", "instagram", "facebook", "twitter"]})]),
            ({}, [(0, t, p) for t, p in tail]))
    if kind == "headshot-logo":
        # The most common premium layout: round headshot, details with contact icons, logo on the right,
        # then the brand band with the website and social icons.
        return rows(
            ({"padding": 4, "columns": [{"width": 22, "valign": "middle", "align": "center"}, {"valign": "middle"},
                                         {"width": 26, "valign": "middle", "align": "right"}]},
             [(0, "photo", {"size": 96}),
              (1, "name", {"size": 20, "color": text}), (1, "title", {"show_company": True}), (1, "delegation", {}),
              (1, "spacer", {"height": 4}),
              (1, "contact", {"fields": ["phone", "mobile", "email", "website"], "label_style": "icons"}),
              (2, "logo", {"width": 120})]),
            ({"background": accent, "padding": 8, "columns": [{"valign": "middle"}, {"width": 46, "align": "right", "valign": "middle"}]},
             [(0, "address", {"color": "#ffffff"}),
              (1, "social", {"style": "official", "variant": "white", "px": 24,
                             "linkedin_from": "person", "networks": ["linkedin", "youtube", "instagram", "facebook", "twitter"]})]),
            ({}, [(0, t, p) for t, p in tail]))
    if kind == "basic":
        # A short signature: who you are and how to reach you.
        return rows(
            ({}, [(0, "name", {"size": 14, "color": text}), (0, "title", {"show_company": True}), (0, "delegation", {}),
                  (0, "contact", {"fields": ["phone", "email"], "inline": True}), (0, "verification", {}),
                  (0, "disclaimer", {})]))
    if kind == "executive":
        return rows(
            ({"divider": True, "columns": [{"width": 24, "valign": "middle", "align": "center"}, {}]},
             [(0, "photo", {"size": 84}), (1, "name", {"size": 18}), (1, "title", {"show_company": True}),
              (1, "delegation", {}), (1, "contact", {"fields": ["phone", "mobile", "email", "website"]}),
              (1, "social", {"style": "official", "frame": "circle", "tile": "#eef1f5", "networks": ["linkedin", "twitter"]})]),
            ({}, [(0, t, p) for t, p in tail]))
    if kind == "header-band":
        return rows(
            ({"background": accent, "padding": 10, "columns": [{}]},
             [(0, "name", {"size": 18, "color": "#ffffff"}), (0, "title", {"color": "#ffffff"})]),
            ({"columns": [{"valign": "middle"}, {"width": 30, "align": "right", "valign": "middle"}]},
             [(0, "delegation", {}), (0, "contact", {"fields": ["phone", "email", "website"]}), (1, "logo", {})]),
            ({}, [(0, "social", {"style": "official"})] + [(0, t, p) for t, p in tail]))
    if kind == "sales":
        return rows(
            ({"columns": [{"width": 22, "valign": "top"}, {}]},
             [(0, "photo", {"size": 80}), (1, "name", {}), (1, "title", {"show_company": True}), (1, "delegation", {}),
              (1, "contact", {"fields": ["phone", "mobile", "email"], "inline": True}),
              (1, "button", {"link_to": "booking", "label": "Book a meeting"})]),
            ({}, [(0, "social", {"style": "official"})] + [(0, t, p) for t, p in tail]))
    if kind == "reply-compact":
        return rows(
            ({}, [(0, "name", {"size": 13}), (0, "title", {"show_department": False}), (0, "delegation", {}),
                  (0, "contact", {"fields": ["phone", "email"], "inline": True}), (0, "verification", {}),
                  (0, "disclaimer", {})]), font_size=12)
    if kind == "accent-rule":
        return rows(
            ({}, [(0, "name", {"size": 18}), (0, "title", {"show_company": True}), (0, "delegation", {}),
                  (0, "divider", {"color": accent, "thickness": 3}),
                  (0, "contact", {"fields": ["phone", "email", "website"], "inline": True}), (0, "address", {}),
                  (0, "social", {"style": "official", "frame": "circle", "tile": "#eef1f5"})] + [(0, t, p) for t, p in tail]))
    if kind == "two-tone":
        return rows(
            ({"background": tint(accent, 0.88), "padding": 12, "columns": [{"width": 20, "valign": "middle"}, {"valign": "middle"}]},
             [(0, "photo", {"size": 76}), (1, "name", {"size": 17}), (1, "title", {"show_company": True}), (1, "delegation", {})]),
            ({"background": tint(accent, 0.96), "padding": 8, "columns": [{"valign": "middle"}, {"width": 34, "align": "right", "valign": "middle"}]},
             [(0, "contact", {"fields": ["phone", "email"], "inline": True}), (1, "social", {"style": "official", "frame": "circle", "tile": "#eef1f5"})]),
            ({}, [(0, t, p) for t, p in tail]))
    if kind == "logo-top":
        return rows(
            ({}, [(0, "logo", {}), (0, "divider", {})]),
            ({"divider": True, "columns": [{}, {}]},
             [(0, "name", {}), (0, "title", {}), (0, "delegation", {}),
              (1, "contact", {"fields": ["phone", "mobile", "email", "website"]})]),
            ({}, [(0, "social", {"style": "official"})] + [(0, t, p) for t, p in tail]))
    if kind == "three-column":
        return rows(
            ({"divider": True, "columns": [{"width": 24, "valign": "middle"}, {"width": 38, "valign": "middle"}, {"valign": "middle"}]},
             [(0, "logo", {}), (1, "name", {}), (1, "title", {}), (1, "delegation", {}),
              (2, "contact", {"fields": ["phone", "email", "website"]})]),
            ({}, [(0, "social", {"style": "official", "frame": "circle", "tile": "#eef1f5"})] + [(0, t, p) for t, p in tail]))
    if kind == "formal":
        return rows(
            ({}, [(0, "name", {"size": 16}), (0, "title", {"show_company": True}), (0, "delegation", {}),
                  (0, "divider", {}), (0, "contact", {"fields": ["phone", "mobile", "email", "website"]}),
                  (0, "address", {})] + [(0, t, p) for t, p in tail]),
            font="Georgia, 'Times New Roman', serif")
    if kind == "modern-icons":
        return rows(
            ({"columns": [{"width": 24, "valign": "middle"}, {"valign": "middle"}]},
             [(0, "logo", {}), (1, "name", {"size": 20}), (1, "title", {}), (1, "delegation", {})]),
            ({}, [(0, "contact", {"fields": ["phone", "email", "website"], "inline": True}),
                  (0, "social", {"style": "official", "px": 28,
                                 "networks": ["linkedin", "twitter", "youtube", "instagram"]})] + [(0, t, p) for t, p in tail]),
            font="'Segoe UI', Arial, sans-serif")
    if kind == "photo-forward":
        return rows(
            ({"columns": [{"width": 30, "valign": "middle"}, {"valign": "middle"}]},
             [(0, "photo", {"size": 120, "shape": "square"}), (1, "name", {"size": 20}), (1, "title", {"show_company": True}),
              (1, "delegation", {}), (1, "contact", {"fields": ["phone", "email"]}),
              (1, "social", {"style": "official"})]),
            ({}, [(0, t, p) for t, p in tail]))
    if kind == "consultant":
        return rows(
            ({"columns": [{"valign": "top"}, {"width": 26, "align": "right", "valign": "top"}]},
             [(0, "name", {}), (0, "title", {}), (0, "delegation", {}),
              (0, "contact", {"fields": ["phone", "email", "office", "booking_url", "personal_linkedin"]}), (1, "logo", {})]),
            ({}, [(0, t, p) for t, p in tail]))
    if kind == "beside":
        return grid(
            [{"id": "r1", "divider": True, "columns": [{"width": 26, "valign": "middle"}, {}]}, {"id": "r2"}],
            [("r1", 0, "logo", {}), ("r1", 1, "name", {}), ("r1", 1, "title", {}), ("r1", 1, "delegation", {}),
             ("r1", 1, "contact", {}), ("r1", 1, "social", {"style": "circles", "colors": "network"}),
             ("r2", 0, "verification", {}), ("r2", 0, "banner", {}), ("r2", 0, "disclaimer", {})])
    if kind == "centered":
        return grid(
            [{"id": "r1", "columns": [{"align": "center"}]}, {"id": "r2"}],
            [("r1", 0, "logo", {}), ("r1", 0, "name", {}), ("r1", 0, "title", {}), ("r1", 0, "delegation", {}),
             ("r1", 0, "contact", {"inline": True}), ("r1", 0, "social", {"style": "text"}),
             ("r2", 0, "verification", {}), ("r2", 0, "banner", {}), ("r2", 0, "disclaimer", {})])
    if kind == "card":
        return grid(
            [{"id": "r1", "background": "#f4f7fb", "padding": 14, "columns": [{"width": 22, "valign": "middle"}, {}]},
             {"id": "r2"}],
            [("r1", 0, "photo", {}), ("r1", 1, "name", {}), ("r1", 1, "title", {"show_company": True}),
             ("r1", 1, "delegation", {}), ("r1", 1, "contact", {"inline": True}),
             ("r1", 1, "social", {"style": "buttons", "colors": "network"}),
             ("r2", 0, "verification", {"space_above": 4}), ("r2", 0, "feedback", {"show_on": "replies"}),
             ("r2", 0, "banner", {}), ("r2", 0, "disclaimer", {})])
    if kind == "split":
        return {"settings": {**base, "layout": "split"}, "blocks": [
            blk(1, "logo", "left"), blk(2, "photo", "left"),
            blk(3, "name"), blk(4, "title"), blk(5, "delegation"), blk(6, "contact"),
            blk(7, "social", networks=["linkedin", "twitter"]), blk(8, "verification"),
            blk(9, "banner"), blk(10, "disclaimer"),
        ]}
    if kind == "minimal":
        return {"settings": {**base, "layout": "stack", "font_size": 12}, "blocks": [
            blk(1, "name", size=14), blk(2, "title", show_department=False),
            blk(3, "delegation"), blk(4, "contact", fields=["phone", "email"], inline=True),
            blk(5, "verification"), blk(6, "disclaimer"),
        ]}
    # corporate
    return {"settings": {**base, "layout": "stack"}, "blocks": [
        blk(1, "logo"), blk(2, "name"), blk(3, "title", show_company=True), blk(4, "delegation"),
        blk(5, "divider"), blk(6, "contact"), blk(7, "address"),
        blk(8, "social", networks=["linkedin", "twitter", "youtube"]), blk(9, "verification"),
        blk(10, "banner"), blk(11, "disclaimer"),
    ]}


# ---------------------------------------------------------------- premium library (Dec 2026 redesign)
# 24 designs in seven groups. Principles: one clear hierarchy (name, then role, then details), columns that
# size to their content (no fixed-width gaps), the department shown only where it adds something, brand colour
# used as an accent rather than on every line, and every design built from email-safe tables.

PREMIUM = (
    # (id, name, group, what it suits)
    ("exec-classic", "Executive Classic", "Executive", "Ringed headshot, spaced-caps title, icons and a logo strip"),
    ("exec-serif", "Executive Serif", "Executive", "Georgia type and a fine brand rule, for boards and partners"),
    ("exec-letterhead", "Letterhead", "Executive", "Large logo beside your details, address line below"),
    ("corp-band", "Corporate Band", "Corporate", "Logo and details above a brand-colour band with icons"),
    ("corp-headshot", "Corporate Headshot", "Corporate", "Photo, details and logo with a slim footer band"),
    ("corp-split", "Corporate Split", "Corporate", "Who you are on the left, how to reach you on the right"),
    ("corp-logo-top", "Logo Above", "Corporate", "Logo on top, a hairline, then a two-column body"),
    ("min-line", "Minimal Line", "Minimal", "Three quiet lines with dot separators"),
    ("min-mono", "Monochrome", "Minimal", "Spaced capitals in one ink colour, no icons"),
    ("min-reply", "Reply Compact", "Minimal", "Two lines for replies and forwards"),
    ("mod-accent-bar", "Accent Bar", "Modern", "A bold brand bar beside a large name"),
    ("mod-card", "Soft Card", "Modern", "Tinted card with a square photo and a pill button"),
    ("mod-header", "Colour Header", "Modern", "Name on a brand band, details and logo below"),
    ("mod-bold", "Bold Name", "Modern", "Large capitals over a short brand rule"),
    ("cre-dark", "Midnight", "Creative", "Dark card with white type and a brand-colour role"),
    ("cre-block", "Colour Block", "Creative", "Your photo on a block of brand colour"),
    ("cre-centered", "Centred", "Creative", "Everything centred under the logo"),
    ("lay-horizontal", "Horizontal Strip", "Compact and layout", "Logo, name, contact and icons in one line"),
    ("lay-vertical", "Vertical Stack", "Compact and layout", "Narrow and tall, for mobile-heavy teams"),
    ("lay-compact", "Compact Card", "Compact and layout", "Small logo mark beside two tight lines"),
    ("dept-sales", "Sales", "Department", "Photo, contact line and each person's booking button"),
    ("dept-support", "Customer Support", "Department", "Support hours and a help-desk button"),
    ("dept-hr", "HR and Recruiting", "Department", "LinkedIn first and a 'We're hiring' button"),
    ("dept-legal", "Legal and Finance", "Department", "Formal serif with full address and legal line"),
    # Chosen by the owner on 9 Dec 2026 from the "Split card" concepts.
    ("card-mirror", "Mirror Card", "Cards", "Your details beside a tinted logo panel, with a booking button"),
    ("card-photo", "Photo Split", "Cards", "Your photo in a tinted panel, details and a small logo beside it"),
    ("card-edge", "Edge Card", "Cards", "A brand-colour edge, spaced-caps title, logo and icons on the right"),
    ("card-reply", "Reply Card", "Cards", "A slim one-line card for replies and forwards"),
    # The four signature profiles (10 Dec 2026). Their Template.kind is set from PROFILE_KIND when created.
    ("profile-plain", "Plain Text", "Profiles", "Only text: name, designation, company and contact details"),
    ("profile-basic", "Basic Corporate", "Profiles", "Company logo and essential details, no social icons"),
    ("profile-full", "Full Professional", "Profiles", "Logo, details, contact, social icons and branding"),
    ("profile-client", "Client-Specific", "Profiles", "Client logo and approved client designation, for that client only"),
)
# Which signature profile each starter makes (everything else is "full").
PROFILE_KIND = {"profile-plain": "plain", "profile-basic": "basic", "profile-full": "full", "profile-client": "client"}


def premium(kind: str, brand: dict | None = None) -> dict | None:
    """A design from the premium library, or None when `kind` isn't one of them."""
    if kind not in {k for k, *_ in PREMIUM}:
        return None
    brand = brand or {}
    A = brand.get("primary_color") if HEX.match(str(brand.get("primary_color") or "")) else "#0b5cab"
    INK = brand.get("secondary_color") if HEX.match(str(brand.get("secondary_color") or "")) else "#1b2430"
    FONT = brand.get("font_family") if brand.get("font_family") in SAFE_FONTS else SAFE_FONTS[0]
    SERIF = "Georgia, 'Times New Roman', serif"
    MUTED, LINE = "#6b7785", "#dde3ea"

    def tint(hex_: str, amount: float) -> str:
        h = hex_.lstrip("#")
        r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
        return "#" + "".join(f"{round(c + (255 - c) * amount):02x}" for c in (r, g, b))

    def design(*spec, width: int = 560, font: str = FONT, size: int = 13, text: str = INK) -> dict:
        rows, blocks, n = [], [], 0
        for i, (row, items) in enumerate(spec, 1):
            rows.append({"id": f"r{i}", **row})
            for col, t, props in items:
                n += 1
                blocks.append({"id": f"b{n}", "type": t, "row": f"r{i}", "col": col, "props": props})
        for r in rows:
            for ci, c in enumerate(r.get("columns") or []):
                kinds = {b["type"] for b in blocks if b["row"] == r["id"] and b["col"] == ci}
                if kinds and kinds <= {"photo", "logo", "spacer", "social"} and len(r["columns"]) > 1:
                    c["fit"] = True
        return {"settings": {"font": font, "text_color": text, "accent": A, "muted": MUTED, "width": width,
                             "font_size": size, "rows": rows}, "blocks": blocks}

    tail = ({}, [(0, "verification", {}), (0, "banner", {}), (0, "disclaimer", {})])
    icons_all = ["linkedin", "twitter", "instagram", "youtube"]
    caps = {"transform": "upper", "letter_spacing": 1, "size": 11, "bold": True}
    glyphs = {"label_style": "icons", "color": INK}
    soft_icons = {"style": "official", "frame": "circle", "tile": tint(A, 0.88), "variant": "colour", "px": 22,
                  "linkedin_from": "person"}

    if kind == "exec-classic":
        return design(
            ({"columns": [{"valign": "middle"}, {"valign": "middle"}], "divider": True, "divider_color": LINE, "divider_px": 1},
             [(0, "photo", {"size": 92, "ring": A}),
              (1, "name", {"size": 20}), (1, "title", {**caps, "show_department": False}),
              (1, "text", {"text": "{{company}}", "color": MUTED, "size": 12}), (1, "delegation", {}),
              (1, "spacer", {"height": 6}),
              (1, "contact", {**glyphs, "fields": ["phone", "mobile", "email", "website"]})]),
            ({"top_rule": LINE, "top_rule_px": 1, "columns": [{"valign": "middle"}, {"valign": "middle", "align": "right"}]},
             [(0, "logo", {"width": 120}), (1, "social", {**soft_icons, "networks": icons_all})]),
            tail)
    if kind == "exec-serif":
        return design(
            ({"top_rule": A, "top_rule_px": 2},
             [(0, "name", {"size": 20, "bold": False, "letter_spacing": 0}),
              (0, "title", {"italic": True, "show_department": False, "show_company": True, "color": MUTED}),
              (0, "contact", {"fields": ["phone", "mobile", "email"], "inline": True, "separator": "bar",
                              "label_color": A}),
              (0, "address", {}), (0, "social", {"style": "text", "colors": "accent", "networks": ["linkedin", "twitter"]})]),
            tail, font=SERIF)
    if kind == "exec-letterhead":
        return design(
            ({"columns": [{"valign": "middle"}, {"valign": "middle"}], "divider": True, "divider_color": LINE, "divider_px": 1},
             [(0, "logo", {"width": 150}),
              (1, "name", {"size": 18}), (1, "title", {"show_department": False, "color": A}), (1, "delegation", {}),
              (1, "spacer", {"height": 4}),
              (1, "contact", {"fields": ["phone", "email"], "label_color": MUTED})]),
            ({"top_rule": A, "top_rule_px": 2, "columns": [{"valign": "middle"}, {"valign": "middle", "align": "right"}]},
             [(0, "address", {}), (1, "text", {"text": "{{website_label}}", "link": "{{website}}", "color": A, "bold": True, "size": 12, "underline": False})]),
            tail)
    if kind == "corp-band":
        return design(
            ({"columns": [{"valign": "middle"}, {"valign": "middle"}], "divider": True, "divider_color": A, "divider_px": 2, "padding": 2},
             [(0, "logo", {"width": 140}),
              (1, "name", {"size": 19}), (1, "title", {"show_department": False, "show_company": True}),
              (1, "delegation", {}), (1, "spacer", {"height": 4}),
              (1, "contact", {**glyphs, "fields": ["phone", "mobile", "email"]}), (1, "address", {"icon": True})]),
            ({"background": A, "padding": 8, "columns": [{"valign": "middle"}, {"valign": "middle", "align": "right"}]},
             [(0, "text", {"text": "{{website_label}}", "link": "{{website}}", "color": "#ffffff", "bold": True, "size": 13, "underline": False}),
              (1, "social", {"style": "official", "variant": "white", "px": 22, "linkedin_from": "person", "networks": icons_all})]),
            tail)
    if kind == "corp-headshot":
        return design(
            ({"padding": 2, "columns": [{"valign": "middle"}, {"valign": "middle"}, {"valign": "middle", "align": "right"}]},
             [(0, "photo", {"size": 84}),
              (1, "name", {"size": 19}), (1, "title", {"show_department": False, "show_company": True}),
              (1, "delegation", {}), (1, "spacer", {"height": 4}),
              (1, "contact", {**glyphs, "fields": ["phone", "email", "website"]}),
              (2, "logo", {"width": 110})]),
            ({"background": A, "padding": 7, "columns": [{"valign": "middle"}, {"valign": "middle", "align": "right"}]},
             [(0, "address", {"color": "#ffffff"}),
              (1, "social", {"style": "official", "variant": "white", "px": 20, "linkedin_from": "person", "networks": icons_all})]),
            tail)
    if kind == "corp-split":
        return design(
            ({"columns": [{"valign": "top"}, {"valign": "top"}], "divider": True, "divider_color": A, "divider_px": 2},
             [(0, "name", {"size": 18}), (0, "title", {"show_department": False}), (0, "delegation", {}),
              (0, "logo", {"width": 110, "space_above": 6}),
              (1, "contact", {"fields": ["phone", "mobile", "email", "website"], "label_color": A}),
              (1, "address", {}), (1, "social", {**soft_icons, "networks": ["linkedin", "twitter", "youtube"]})]),
            tail)
    if kind == "corp-logo-top":
        return design(
            ({}, [(0, "logo", {"width": 130})]),
            ({"top_rule": LINE, "top_rule_px": 1, "columns": [{"valign": "top"}, {"valign": "top"}]},
             [(0, "name", {"size": 18}), (0, "title", {"show_department": False, "show_company": True}),
              (0, "delegation", {}), (0, "social", {**soft_icons, "networks": ["linkedin", "twitter", "youtube"]}),
              (1, "contact", {**glyphs, "fields": ["phone", "mobile", "email", "website"]})]),
            tail)
    if kind == "min-line":
        return design(
            ({}, [(0, "name", {"size": 15}), (0, "title", {"show_department": False, "show_company": True, "color": MUTED}),
                  (0, "delegation", {}),
                  (0, "contact", {"fields": ["phone", "email", "website"], "inline": True, "separator": "dot", "show_labels": False})]),
            tail, size=12)
    if kind == "min-mono":
        return design(
            ({}, [(0, "name", {"size": 14, "transform": "upper", "letter_spacing": 2}),
                  (0, "title", {"show_department": False, "show_company": True, "color": MUTED, "size": 11,
                                "transform": "upper", "letter_spacing": 1}),
                  (0, "delegation", {}), (0, "spacer", {"height": 4}),
                  (0, "contact", {"fields": ["phone", "email", "website"], "inline": True, "separator": "slash",
                                  "show_labels": False, "color": INK})]),
            tail, size=12)
    if kind == "min-reply":
        return design(
            ({}, [(0, "name", {"size": 13, "show_credentials": False, "show_pronouns": False}),
                  (0, "contact", {"fields": ["phone", "email"], "inline": True, "separator": "bar", "show_labels": False,
                                  "color": MUTED})]),
            ({}, [(0, "verification", {}), (0, "disclaimer", {})]), size=12)
    if kind == "mod-accent-bar":
        return design(
            ({"columns": [{"valign": "top"}, {"valign": "top"}], "divider": True, "divider_color": A, "divider_px": 4},
             [(0, "spacer", {"height": 40}),
              (1, "name", {"size": 22, "color": INK}), (1, "title", {**caps, "show_department": False}),
              (1, "delegation", {}), (1, "spacer", {"height": 4}),
              (1, "contact", {"fields": ["phone", "email", "website"], "inline": True, "separator": "bar", "label_color": A}),
              (1, "social", {**soft_icons, "networks": icons_all}),
              (1, "logo", {"width": 110, "space_above": 4})]),
            tail)
    if kind == "mod-card":
        return design(
            ({"background": tint(A, 0.93), "padding": 14, "columns": [{"valign": "middle"}, {"valign": "middle"}]},
             [(0, "photo", {"size": 88, "shape": "rounded"}),
              (1, "name", {"size": 19}), (1, "title", {"show_department": False, "show_company": True}),
              (1, "delegation", {}),
              (1, "contact", {"fields": ["phone", "email"], "inline": True, "separator": "dot", "label_color": A}),
              (1, "button", {"label": "Visit our website", "link_to": "website", "style": "pill", "arrow": True})]),
            tail)
    if kind == "mod-header":
        return design(
            ({"background": A, "padding": 12},
             [(0, "name", {"size": 19, "color": "#ffffff"}),
              (0, "title", {"show_department": False, "show_company": True, "color": tint(A, 0.75)})]),
            ({"padding": 10, "columns": [{"valign": "middle"}, {"valign": "middle", "align": "right"}]},
             [(0, "delegation", {}), (0, "contact", {**glyphs, "fields": ["phone", "email", "website"]}),
              (1, "logo", {"width": 110}), (1, "social", {**soft_icons, "networks": ["linkedin", "twitter", "youtube"]})]),
            tail)
    if kind == "mod-bold":
        return design(
            ({}, [(0, "name", {"size": 22, "transform": "upper", "letter_spacing": 1}),
                  (0, "title", {"show_department": False, "show_company": True, "color": MUTED}),
                  (0, "delegation", {}),
                  (0, "divider", {"color": A, "thickness": 3}),
                  (0, "contact", {**glyphs, "fields": ["phone", "email", "website"]}),
                  (0, "social", {**soft_icons, "networks": icons_all})]),
            tail, width=480)
    if kind == "cre-dark":
        return design(
            ({"background": "#111827", "padding": 16, "columns": [{"valign": "middle"}, {"valign": "middle"}]},
             [(0, "photo", {"size": 80, "ring": A}),
              (1, "name", {"size": 19, "color": "#ffffff"}),
              (1, "title", {**caps, "show_department": False, "color": tint(A, 0.45)}),
              (1, "delegation", {}), (1, "spacer", {"height": 4}),
              (1, "contact", {"fields": ["phone", "email", "website"], "color": "#e5e7eb", "label_color": tint(A, 0.45)}),
              (1, "social", {"style": "official", "variant": "white", "px": 20, "linkedin_from": "person", "networks": icons_all})]),
            tail)
    if kind == "cre-block":
        return design(
            ({"background": A, "padding": 12, "columns": [{"valign": "middle"}, {"valign": "middle"}]},
             [(0, "photo", {"size": 84, "shape": "square"}),
              (1, "name", {"size": 20, "color": "#ffffff"}),
              (1, "title", {**caps, "show_department": False, "color": tint(A, 0.7)}),
              (1, "text", {"text": "{{company}}", "color": "#ffffff", "size": 12})]),
            ({"padding": 10, "columns": [{"valign": "middle"}, {"valign": "middle", "align": "right"}]},
             [(0, "delegation", {}), (0, "contact", {**glyphs, "fields": ["phone", "email", "website"]}),
              (1, "social", {**soft_icons, "networks": icons_all})]),
            tail)
    if kind == "cre-centered":
        return design(
            ({"columns": [{"align": "center"}]},
             [(0, "logo", {"width": 120, "align": "center"}), (0, "name", {"size": 18, "align": "center"}),
              (0, "title", {"show_department": False, "show_company": True, "align": "center"}),
              (0, "delegation", {"align": "center"}),
              (0, "contact", {"fields": ["phone", "email", "website"], "inline": True, "separator": "dot",
                              "show_labels": False, "align": "center"}),
              (0, "social", {**soft_icons, "networks": icons_all, "align": "center"})]),
            tail, width=480)
    if kind == "lay-horizontal":
        return design(
            ({"columns": [{"valign": "middle"}, {"valign": "middle"}, {"valign": "middle"}, {"valign": "middle"}],
              "divider": True, "divider_color": LINE, "divider_px": 1},
             [(0, "logo", {"width": 96}),
              (1, "name", {"size": 15}), (1, "title", {"show_department": False, "size": 12}),
              (2, "contact", {"fields": ["phone", "email"], "label_color": A, "show_labels": True}),
              (3, "social", {**soft_icons, "px": 20, "networks": ["linkedin", "twitter"]})]),
            ({}, [(0, "delegation", {})]), tail, width=640, size=12)
    if kind == "lay-vertical":
        return design(
            ({}, [(0, "photo", {"size": 72}), (0, "name", {"size": 17}),
                  (0, "title", {"show_department": False, "show_company": True}), (0, "delegation", {}),
                  (0, "divider", {"color": LINE}),
                  (0, "contact", {**glyphs, "fields": ["phone", "mobile", "email"]}),
                  (0, "social", {**soft_icons, "networks": icons_all}), (0, "logo", {"width": 100, "space_above": 6})]),
            tail, width=320)
    if kind == "lay-compact":
        return design(
            ({"columns": [{"valign": "middle"}, {"valign": "middle"}], "divider": True, "divider_color": A, "divider_px": 2},
             [(0, "logo", {"width": 84}),
              (1, "name", {"size": 14}), (1, "title", {"show_department": False, "show_company": True, "size": 12}),
              (1, "contact", {"fields": ["phone", "email"], "inline": True, "separator": "bar", "show_labels": False,
                              "color": MUTED})]),
            tail, size=12)
    # ---- Cards (9 Dec 2026): a thin frame with rounded corners, often with a tinted panel.
    panel = tint(A, 0.92)
    card = {"frame": LINE, "radius": 10}
    labels = {"fields": ["phone", "email", "website"], "label_color": A}
    if kind == "card-mirror":
        return design(
            ({**card, "columns": [{"valign": "top", "padding": 18},
                                  {"valign": "middle", "align": "center", "background": panel, "padding": 18, "width": 32}]},
             [(0, "name", {"size": 19}), (0, "title", {"show_department": False, "color": A}), (0, "delegation", {}),
              (0, "spacer", {"height": 6}), (0, "contact", labels),
              (0, "button", {"label": "Book a meeting", "link_to": "booking", "style": "pill", "space_above": 10}),
              (1, "logo", {"width": 140}),
              (1, "social", {**soft_icons, "tile": "#ffffff", "networks": icons_all, "space_above": 12})]),
            tail)
    if kind == "card-photo":
        return design(
            ({**card, "columns": [{"valign": "middle", "align": "center", "background": panel, "padding": 18, "width": 28},
                                  {"valign": "top", "padding": 18}]},
             [(0, "photo", {"size": 92, "ring": A}),
              (0, "text", {"text": "{{company}}", **caps, "size": 10, "color": A, "space_above": 10}),
              (1, "name", {"size": 19}), (1, "title", {"show_department": False, "color": A}), (1, "delegation", {}),
              (1, "spacer", {"height": 6}), (1, "contact", labels),
              (1, "logo", {"width": 104, "space_above": 12}),
              (1, "social", {**soft_icons, "px": 20, "networks": icons_all, "space_above": 8})]),
            tail)
    if kind == "card-edge":
        return design(
            ({**card, "edge": A, "edge_px": 5, "divider": True, "divider_color": LINE, "divider_px": 1,
              "columns": [{"valign": "top", "padding": 18}, {"valign": "middle", "align": "center", "padding": 16, "width": 32}]},
             [(0, "name", {"size": 19}), (0, "title", {**caps, "show_department": False, "color": A}), (0, "delegation", {}),
              (0, "spacer", {"height": 6}), (0, "contact", labels),
              (1, "logo", {"width": 140}),
              (1, "social", {**soft_icons, "networks": icons_all, "space_above": 12})]),
            tail)
    if kind == "card-reply":
        return design(
            ({"frame": LINE, "radius": 8,
              "columns": [{"valign": "middle", "background": panel, "padding": 10, "fit": True}, {"valign": "middle", "padding": 10}]},
             [(0, "logo", {"width": 92}),
              (1, "name", {"size": 14}), (1, "title", {"show_department": False, "color": MUTED, "size": 12}), (1, "delegation", {}),
              (1, "contact", {"fields": ["phone", "email"], "inline": True, "separator": "dot", "label_color": A})]),
            tail)
    # ---- The four profiles (10 Dec 2026).
    if kind == "profile-plain":
        # Text only, so it stays editable text everywhere: no logo, pictures or icons.
        return design(
            ({}, [(0, "name", {"size": 16}), (0, "title", {"show_department": False, "show_company": True, "color": MUTED}),
                  (0, "delegation", {}),
                  (0, "contact", {"fields": ["phone", "mobile", "email", "website"], "inline": True, "separator": "bar", "label_color": A})]),
            ({}, [(0, "verification", {}), (0, "disclaimer", {})]))
    if kind == "profile-basic":
        return design(
            ({"columns": [{"valign": "middle"}, {"valign": "middle"}], "divider": True, "divider_color": LINE, "divider_px": 1},
             [(0, "logo", {"width": 130}),
              (1, "name", {"size": 18}), (1, "title", {"show_department": False, "show_company": True, "color": A}),
              (1, "delegation", {}), (1, "spacer", {"height": 4}),
              (1, "contact", {"fields": ["phone", "email", "website"], "label_color": A})]),
            tail)
    if kind == "profile-full":
        return design(
            ({"columns": [{"valign": "middle"}, {"valign": "middle"}], "divider": True, "divider_color": A, "divider_px": 2},
             [(0, "logo", {"width": 140}),
              (1, "name", {"size": 19}), (1, "title", {**caps, "show_department": False, "color": A}),
              (1, "text", {"text": "{{company}}", "color": MUTED, "size": 12}), (1, "delegation", {}),
              (1, "spacer", {"height": 4}),
              (1, "contact", {**glyphs, "fields": ["phone", "mobile", "email", "website"]}), (1, "address", {"icon": True})]),
            ({"top_rule": LINE, "top_rule_px": 1, "columns": [{"valign": "middle"}, {"valign": "middle", "align": "right"}]},
             [(0, "button", {"label": "Book a meeting", "link_to": "booking", "style": "pill"}),
              (1, "social", {**soft_icons, "networks": icons_all})]),
            tail)
    if kind == "profile-client":
        # The client's logo and the designation approved for this client. The employer is always named
        # ("On assignment from …"), so the client designation can't be mistaken for employment at the client.
        return design(
            ({"frame": LINE, "radius": 8, "columns": [{"valign": "middle", "align": "center", "padding": 16, "width": 30},
                                                      {"valign": "middle", "padding": 16}],
              "divider": True, "divider_color": LINE, "divider_px": 1},
             [(0, "image", {"src": "{{client_logo_url}}", "alt": "{{client_name}}", "width": 130}),
              (1, "name", {"size": 18}), (1, "title", {"show_department": False, "color": A}),
              (1, "text", {"text": "{{client_name}}{{#project}} · {{project}}{{/project}}", "color": MUTED, "size": 12}),
              (1, "spacer", {"height": 4}),
              (1, "contact", {"fields": ["phone", "email"], "label_color": A}),
              (1, "text", {"text": "On assignment from {{company}}", "color": MUTED, "size": 11, "italic": True, "space_above": 6})]),
            ({}, [(0, "verification", {}), (0, "disclaimer", {})]))
    if kind == "dept-sales":
        return design(
            ({"columns": [{"valign": "middle"}, {"valign": "middle"}]},
             [(0, "photo", {"size": 86, "ring": A}),
              (1, "name", {"size": 19}), (1, "title", {"show_department": False, "show_company": True}),
              (1, "delegation", {}),
              (1, "contact", {"fields": ["phone", "email"], "inline": True, "separator": "bar", "label_color": A}),
              (1, "button", {"label": "Book a meeting", "link_to": "booking", "style": "filled", "arrow": True}),
              (1, "social", {**soft_icons, "networks": ["linkedin", "twitter"]})]),
            ({"top_rule": LINE, "top_rule_px": 1}, [(0, "logo", {"width": 110})]),
            tail)
    if kind == "dept-support":
        return design(
            ({"columns": [{"valign": "top"}, {"valign": "top"}], "divider": True, "divider_color": LINE, "divider_px": 1},
             [(0, "name", {"size": 17}), (0, "title", {"show_department": False}), (0, "delegation", {}),
              (0, "contact", {**glyphs, "fields": ["phone", "email"]}),
              (1, "text", {"text": "Support hours", "color": MUTED, "size": 11, "transform": "upper", "letter_spacing": 1, "bold": True}),
              (1, "text", {"text": "Monday to Friday, 9:00 to 18:00 IST", "size": 12}),
              (1, "button", {"label": "Get help", "link_to": "website", "style": "outline", "arrow": True}),
              (1, "logo", {"width": 100, "space_above": 6})]),
            tail)
    if kind == "dept-hr":
        return design(
            ({"columns": [{"valign": "middle"}, {"valign": "middle"}]},
             [(0, "photo", {"size": 80}),
              (1, "name", {"size": 18}), (1, "title", {"show_department": False}), (1, "delegation", {}),
              (1, "contact", {"fields": ["email", "phone"], "inline": True, "separator": "dot", "label_color": A}),
              (1, "social", {"style": "icons", "colors": "network", "size": "small", "linkedin_from": "person",
                             "networks": ["linkedin"]}),
              (1, "button", {"label": "We're hiring: see open roles", "link_to": "website", "style": "pill"})]),
            tail)
    if kind == "dept-legal":
        return design(
            ({}, [(0, "name", {"size": 17}), (0, "title", {"show_department": False, "show_company": True, "color": MUTED}),
                  (0, "delegation", {}), (0, "divider", {"color": A, "thickness": 1}),
                  (0, "contact", {"fields": ["phone", "mobile", "email", "website"], "label_color": A}),
                  (0, "address", {}), (0, "logo", {"width": 120, "space_above": 6})]),
            tail, font=SERIF)
    return None


# The gallery shown when making a new signature: (id, name, what it suits).
GALLERY = (
    ("official", "Official (full)", "Logo, every contact detail, address and clickable icons"),
    ("headshot-logo", "Headshot and logo", "Round photo, contact icons, logo on the right, brand band"),
    ("basic", "Basic", "Name, title, phone and email: short and clean"),
    ("executive", "Executive", "Round photo beside your details, with a divider line"),
    ("header-band", "Colour header", "Name on a band of your brand colour, logo on the right"),
    ("sales", "Sales with meeting button", "Photo, contact line and each person's own booking button"),
    ("two-tone", "Two-tone card", "Tinted card with photo, contact strip below"),
    ("logo-top", "Logo on top", "Logo above two columns: who you are, how to reach you"),
    ("three-column", "Three columns", "Logo, name and contact side by side"),
    ("accent-rule", "Accent line", "Clean stack with a bold line in your brand colour"),
    ("modern-icons", "Modern with icons", "Large name, logo and round social icons"),
    ("photo-forward", "Photo first", "Large square photo for client-facing roles"),
    ("consultant", "Consultant", "Credentials, office, booking and LinkedIn links"),
    ("formal", "Formal", "Serif type and full address, for legal and finance"),
    ("reply-compact", "Compact (replies)", "Two short lines, ideal for replies and forwards"),
)
