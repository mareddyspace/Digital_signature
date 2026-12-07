"""Signature quality: turns the brand/email checks (compliance.py) into specific corrections, and applies the
ones that can be made safely to a design.

suggest_fixes() and apply_fixes() work on the design JSON (designer rows or freeform nodes), never on HTML, so
the result is still an editable design. Nothing here saves anything: the editor shows the corrected design as
an unsaved change that the person reviews, can undo, and submits for approval as usual.
"""
from __future__ import annotations

import copy
import re
from typing import Any, Iterator

from . import compliance

HEX = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")
TEXT_TYPES = {"text", "name", "title", "address", "contact", "button", "delegation", "verification", "feedback", "table"}
PICTURE_ALT = {"logo": "{{company}} logo", "photo": "{{name}}", "image": "Image", "qr": "QR code"}
MIN_TEXT = 9
MIN_CONTRAST = 4.5

# ---------------------------------------------------------------- walking a design

def _elements(design: dict) -> Iterator[dict]:
    """Every element with props: freeform nodes (nested) and designer blocks."""
    def walk(nodes: list) -> Iterator[dict]:
        for n in nodes or []:
            if isinstance(n, dict):
                yield n
                yield from walk(n.get("children") or [])
    yield from walk(design.get("nodes") or [])
    yield from (b for b in design.get("blocks") or [] if isinstance(b, dict))


def _label(el: dict) -> str:
    t = el.get("type", "element")
    return {"qr": "QR code", "shape": "Shape", "container": "Container", "group": "Group"}.get(t, t.replace("_", " ").capitalize())


def _nearest(colour: str, palette: list[str]) -> str:
    r, g, b = compliance._rgb(colour)
    return min(palette, key=lambda p: sum((x - y) ** 2 for x, y in zip((r, g, b), compliance._rgb(p))))


def _readable_on(background: str, palette: list[str], current: str) -> str:
    """A text colour with enough contrast on this background: the closest brand colour that passes,
    otherwise dark grey or white."""
    passing = [p for p in palette if compliance.contrast(p, background) >= MIN_CONTRAST]
    if passing:
        return _nearest(current, passing)
    return "#1f2933" if compliance.contrast("#1f2933", background) >= MIN_CONTRAST else "#ffffff"


# ---------------------------------------------------------------- corrections

def suggest_fixes(design: dict, brand: dict) -> list[dict[str, Any]]:
    """Specific corrections for this design: what to change, from what, to what, and why.
    Each has an "id" so the editor can apply all or some of them."""
    fixes: list[dict[str, Any]] = []
    palette = compliance.brand_palette(brand)
    settings = design.get("settings") or {}
    page_bg = settings.get("background") if isinstance(settings.get("background"), str) and HEX.match(settings.get("background") or "") else "#ffffff"

    def add(el_id: str, where: str, key: str, before: Any, after: Any, rule: str, why: str) -> None:
        fixes.append({"id": f"{el_id}:{key}", "element": el_id, "where": where, "key": key,
                      "before": before, "after": after, "rule": rule, "why": why})

    # Signature-wide settings.
    for key in ("text_color", "accent", "muted"):
        v = settings.get(key)
        if palette and isinstance(v, str) and HEX.match(v) and not compliance.is_neutral(v) \
                and not any(compliance._close(v, p) for p in palette):
            add("settings", "Signature settings", key, v, _nearest(v, palette), "brand_colors", f"{v} isn't a brand colour")
    if brand.get("font_family") and settings.get("font") and \
            compliance._family_root(settings["font"]) != compliance._family_root(brand["font_family"]):
        add("settings", "Signature settings", "font", settings["font"], brand["font_family"], "brand_font", "Not the brand font")

    for el in _elements(design):
        p = el.get("props") if isinstance(el.get("props"), dict) else {}
        el_id, where = str(el.get("id", "")), _label(el)
        bg = p.get("background") if isinstance(p.get("background"), str) and HEX.match(p.get("background") or "") else page_bg
        for key, v in p.items():
            if not isinstance(v, str):
                continue
            if HEX.match(v):
                if key == "color" and compliance.contrast(v, bg) < MIN_CONTRAST and el.get("type") in TEXT_TYPES:
                    after = _readable_on(bg, palette, v)
                    add(el_id, where, key, v, after, "accessibility",
                        f"Contrast {compliance.contrast(v, bg):.1f}:1 on {bg}; at least {MIN_CONTRAST}:1 is needed")
                elif palette and not compliance.is_neutral(v) and not any(compliance._close(v, c) for c in palette):
                    add(el_id, where, key, v, _nearest(v, palette), "brand_colors", f"{v} isn't a brand colour")
            elif v.lower().startswith("http://"):
                add(el_id, where, key, v, "https://" + v[7:], "links", "Plain http:// links are blocked or flagged by email apps")
        if el.get("type") in TEXT_TYPES:
            size = p.get("size")
            if isinstance(size, (int, float)) and 2 < size < MIN_TEXT:
                add(el_id, where, "size", size, MIN_TEXT, "readability", f"{size} px text is hard to read")
        if el.get("type") in PICTURE_ALT and not str(p.get("alt") or "").strip():
            add(el_id, where, "alt", "", PICTURE_ALT[el["type"]], "images", "No alt text: shown as a blank box when pictures are off")
    return fixes


def apply_fixes(design: dict, fixes: list[dict], only: set[str] | None = None) -> dict:
    """A copy of the design with the chosen fixes (all when only is None) applied."""
    out = copy.deepcopy(design)
    chosen = [f for f in fixes if only is None or f["id"] in only]
    by_el: dict[str, list[dict]] = {}
    for f in chosen:
        by_el.setdefault(f["element"], []).append(f)
    for f in by_el.get("settings", []):
        out.setdefault("settings", {})[f["key"]] = f["after"]
    for el in _elements(out):
        for f in by_el.get(str(el.get("id", "")), []):
            el.setdefault("props", {})[f["key"]] = f["after"]
    return out


# ---------------------------------------------------------------- comparing two versions

GEOMETRY = ("x", "y", "w", "h", "rot")


def _flat(design: dict) -> dict[str, dict]:
    return {str(el.get("id")): el for el in _elements(design) if el.get("id") is not None}


def _show(v: Any) -> str:
    s = v if isinstance(v, str) else str(v)
    return (s[:60] + "…") if len(s) > 60 else s


def diff_designs(old: dict, new: dict) -> list[dict[str, str]]:
    """What changed between two designs, element by element: [{"kind": added|removed|changed|moved, "text"}]."""
    out: list[dict[str, str]] = []
    a, b = _flat(old), _flat(new)
    if old.get("mode") != new.get("mode"):
        out.append({"kind": "changed", "text": f"Layout changed from {old.get('mode') or 'rows'} to {new.get('mode') or 'rows'}"})
    sa, sb = old.get("settings") or {}, new.get("settings") or {}
    for k in sorted(set(sa) | set(sb)):
        if k not in ("rows",) and sa.get(k) != sb.get(k) and not isinstance(sb.get(k, sa.get(k)), (list, dict)):
            out.append({"kind": "changed", "text": f"Signature {k.replace('_', ' ')}: {_show(sa.get(k, '–'))} → {_show(sb.get(k, '–'))}"})
    for i in b.keys() - a.keys():
        out.append({"kind": "added", "text": f"Added {_label(b[i]).lower()}"})
    for i in a.keys() - b.keys():
        out.append({"kind": "removed", "text": f"Removed {_label(a[i]).lower()}"})
    for i in sorted(a.keys() & b.keys()):
        x, y = a[i], b[i]
        pa, pb = x.get("props") or {}, y.get("props") or {}
        changed = [k for k in sorted(set(pa) | set(pb)) if pa.get(k) != pb.get(k)]
        for k in changed[:6]:
            va, vb = pa.get(k, "–"), pb.get(k, "–")
            if isinstance(va, (list, dict)) or isinstance(vb, (list, dict)):
                out.append({"kind": "changed", "text": f"{_label(y)}: {k.replace('_', ' ')} changed"})
            else:
                out.append({"kind": "changed", "text": f"{_label(y)}: {k.replace('_', ' ')} {_show(va)} → {_show(vb)}"})
        if len(changed) > 6:
            out.append({"kind": "changed", "text": f"{_label(y)}: {len(changed) - 6} more settings changed"})
        if any(x.get(k) != y.get(k) for k in GEOMETRY if k in x or k in y):
            out.append({"kind": "moved", "text": f"{_label(y)} moved or resized"})
    return out
