"""Greeting banners for occasion messages, drawn by SignGuard in the brand colour.

PNG (email apps don't show SVG), 600 x 150 shown, drawn at 2x so it stays sharp. Abstract shapes and words
only: no stock photos, people or logos, so nothing to license and nothing that breaks in Outlook.
"""
import io
from functools import lru_cache

# Headline and a short line under it, per occasion (occasions.OCCASIONS keys).
WORDS: dict[str, tuple[str, str]] = {
    "birthday": ("Happy Birthday", "Wishing you a wonderful year ahead"),
    "work_anniversary": ("Happy Work Anniversary", "Thank you for all you do"),
    "wedding_anniversary": ("Happy Anniversary", "Warm wishes to you both"),
    "festival": ("Festive Greetings", "Joy and light to you and your family"),
    "onboarding": ("Welcome Aboard", "We're glad you're here"),
    "promotion": ("Congratulations", "On your well-earned promotion"),
    "achievement": ("Well Done", "A great achievement"),
    "farewell": ("Farewell & Best Wishes", "Thank you, and good luck"),
    "retirement": ("Happy Retirement", "Thank you for everything"),
    "congratulations": ("Congratulations", "Great news, well deserved"),
    "customer_appreciation": ("Thank You", "We appreciate your partnership"),
    "announcement": ("Company Update", "News from the team"),
}
# Shapes: confetti for celebrations, rays for festivals, calm rings for the rest.
STYLE: dict[str, str] = {
    "birthday": "confetti", "work_anniversary": "rings", "wedding_anniversary": "rings", "festival": "rays",
    "onboarding": "confetti", "promotion": "confetti", "achievement": "confetti", "farewell": "rings",
    "retirement": "rings", "congratulations": "confetti", "customer_appreciation": "rings", "announcement": "bars",
}
W, H, SCALE = 600, 150, 2


def _rgb(hex_: str) -> tuple[int, int, int]:
    return tuple(int(hex_[i:i + 2], 16) for i in (0, 2, 4))


def _mix(a: tuple[int, int, int], b: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    return tuple(round(x + (y - x) * t) for x, y in zip(a, b))


def _font(size: int):
    from PIL import ImageFont
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # older Pillow
        return ImageFont.load_default()


@lru_cache(maxsize=128)
def banner(occasion: str, color: str) -> bytes:
    from PIL import Image, ImageDraw
    w, h = W * SCALE, H * SCALE
    brand = _rgb(color)
    white = (255, 255, 255)
    bg = _mix(brand, white, 0.92)
    img = Image.new("RGB", (w, h), bg)
    d = ImageDraw.Draw(img, "RGBA")
    accent2 = _mix((245, 176, 46), brand, 0.12)  # a warm gold partner colour, lightly tied to the brand
    accent3 = _mix(brand, white, 0.55)
    style = STYLE.get(occasion, "rings")
    # Decoration on the right third, clear of the words.
    x0 = int(w * 0.62)
    if style == "confetti":
        pts = [(0.66, .18, 9, brand), (.72, .62, 7, accent2), (.79, .30, 11, accent3), (.86, .74, 8, brand),
               (.92, .22, 6, accent2), (.95, .55, 10, accent3), (.70, .86, 5, accent2), (.83, .12, 5, brand),
               (.89, .44, 4, brand), (.76, .47, 4, accent2)]
        for fx, fy, r, c in pts:
            cx, cy, rr = int(w * fx), int(h * fy), r * SCALE
            d.ellipse((cx - rr, cy - rr, cx + rr, cy + rr), fill=c + (230,))
        for fx, fy, c in ((.69, .40, brand), (.81, .55, accent2), (.93, .82, brand), (.87, .30, accent3)):
            cx, cy = int(w * fx), int(h * fy)
            d.rounded_rectangle((cx, cy, cx + 26 * SCALE, cy + 7 * SCALE), radius=3 * SCALE, fill=c + (210,))
    elif style == "rays":
        cx, cy = int(w * 0.84), int(h * 0.5)
        for i, rr in enumerate((50, 38, 26)):
            r = rr * SCALE
            d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(accent3, accent2, brand)[i] + (255,))
        import math
        for k in range(16):
            a = k * math.pi / 8
            r1, r2 = 57 * SCALE, 68 * SCALE
            d.line((cx + r1 * math.cos(a), cy + r1 * math.sin(a), cx + r2 * math.cos(a), cy + r2 * math.sin(a)),
                   fill=accent2 + (255,), width=4 * SCALE)
    elif style == "bars":
        for i, (fh, c) in enumerate(((.55, accent3), (.75, brand), (.40, accent2), (.65, accent3), (.85, brand))):
            bx = x0 + int(w * 0.06) * i + 30 * SCALE
            d.rounded_rectangle((bx, int(h * (1 - fh)), bx + 26 * SCALE, h + 10), radius=6 * SCALE, fill=c + (235,))
    else:  # rings
        cx, cy = int(w * 0.85), int(h * 0.52)
        for i, rr in enumerate((62, 46, 30)):
            r = rr * SCALE
            d.ellipse((cx - r, cy - r, cx + r, cy + r), outline=(brand, accent2, accent3)[i] + (255,), width=6 * SCALE)
        d.ellipse((cx - 11 * SCALE, cy - 11 * SCALE, cx + 11 * SCALE, cy + 11 * SCALE), fill=brand + (255,))
    # A brand-colour edge on the left, then the words.
    d.rectangle((0, 0, 8 * SCALE, h), fill=brand)
    title, sub = WORDS.get(occasion, WORDS["congratulations"])
    ink = _mix(brand, (0, 0, 0), 0.55)
    tf = _font(34 * SCALE)
    while d.textlength(title, font=tf) > w * 0.56 and tf.size > 18 * SCALE:
        tf = _font(tf.size - 2 * SCALE)
    d.text((36 * SCALE, 40 * SCALE), title, font=tf, fill=ink, stroke_width=1 * SCALE, stroke_fill=ink)
    sf = _font(15 * SCALE)
    d.text((36 * SCALE, 40 * SCALE + tf.size + 14 * SCALE), sub, font=sf, fill=_mix(ink, white, 0.25))
    out = io.BytesIO()
    img.save(out, format="PNG", optimize=True)
    return out.getvalue()
