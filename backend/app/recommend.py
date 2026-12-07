"""Design recommendations learned from the company's approved signatures. Read-only: it ranks gallery designs
and explains why; it never changes or assigns anything (the person picks a design, edits a copy, and that copy
still goes through approval).

How it learns: each live (approved) signature's design is reduced to its features (which elements it has,
freeform or rows, wide or narrow, light or dark). Signatures that rules actually use count more, and those
used for the department and kind of email asked about count most. Each gallery design is scored on how
closely it matches that weighted picture, plus how well it does against the Brand kit checks.
"""
from __future__ import annotations

from typing import Any

from . import compliance

STRUCTURAL = {"group", "container", "shape", "verification", "banner", "disclaimer"}
FEATURE_WORDS = {
    "photo": "a photo", "logo": "the logo", "social": "social icons", "button": "a button", "qr": "a QR code",
    "address": "the address", "contact": "contact details", "table": "a table", "emoji": "an emoji",
    "feedback": "a feedback link", "image": "a picture", "delegation": "on-behalf-of line",
    "layout:freeform": "a freeform layout", "layout:rows": "a rows-and-columns layout",
    "width:wide": "a wide layout", "width:narrow": "a narrow layout", "tone:dark": "a dark background",
}


def features(design: dict) -> set[str]:
    out: set[str] = set()

    def walk(nodes: list) -> None:
        for n in nodes or []:
            if isinstance(n, dict):
                if n.get("type") and n["type"] not in STRUCTURAL:
                    out.add(n["type"])
                walk(n.get("children") or [])
    walk(design.get("nodes") or [])
    walk(design.get("blocks") or [])
    s = design.get("settings") or {}
    out.add("layout:freeform" if design.get("mode") == "freeform" else "layout:rows")
    out.add("width:wide" if int(s.get("width") or 560) >= 520 else "width:narrow")
    bg = s.get("background") or ""
    if isinstance(bg, str) and bg.startswith("#") and len(bg) in (4, 7) and compliance._lum(bg) < 0.2:
        out.add("tone:dark")
    return out


def _jaccard(a: set[str], b: set[str]) -> float:
    return len(a & b) / len(a | b) if a | b else 0.0


def _words(items: set[str]) -> str:
    named = [FEATURE_WORDS.get(f, f) for f in sorted(items) if not f.startswith("width:")]
    return ", ".join(named[:4])


def recommend(gallery: list[dict], approved: list[dict], brand: dict, *, limit: int = 6) -> dict[str, Any]:
    """gallery: [{"id","name","design","html"}]. approved: [{"name","design","weight"}] (weight > 0).
    Returns the top designs with a score from 0 to 100 and the reasons."""
    learned = [(a["name"], features(a["design"]), float(a["weight"])) for a in approved if a.get("design")]
    total = sum(w for _, _, w in learned) or 1.0
    out = []
    for g in gallery:
        f = features(g["design"])
        report = compliance.check(g.get("html") or "", brand)
        reasons = []
        if learned:
            sims = [(name, _jaccard(f, lf), w, lf) for name, lf, w in learned]
            match = sum(sim * w for _, sim, w, _ in sims) / total
            best = max(sims, key=lambda x: x[1] * x[2])
            shared = f & best[3]
            if best[1] > 0:
                reasons.append(f"Like your approved \"{best[0]}\"" + (f": {_words(shared)}" if _words(shared) else ""))
            score = round(70 * match + 30 * report["score"] / 100)
        else:
            score = round(report["score"])
        reasons.append(f"Brand checks {report['grade']} ({report['score']})")
        if report["blocking"]:
            reasons.append("Has a problem that blocks approval until fixed")
            score = max(0, score - 30)
        out.append({"id": g["id"], "name": g["name"], "group": g.get("group"), "score": score, "reasons": reasons,
                    "grade": report["grade"], "design": g["design"]})
    out.sort(key=lambda x: (-x["score"], x["name"]))
    return {"learned_from": [{"name": n, "weight": w, "features": sorted(f)} for n, f, w in learned],
            "basis": "approved" if learned else "brand_only", "items": out[:limit]}
