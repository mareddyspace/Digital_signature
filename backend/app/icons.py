"""Round social icons as PNG images (email apps don't show SVG, and Outlook for Windows ignores
rounded corners). Each is a circle in the chosen colour with the network's short mark ("in", "f").
They are generic marks drawn by SignGuard, not the networks' logos."""
import io
from functools import lru_cache

from . import designer


@lru_cache(maxsize=256)
def png(network: str, color: str, size: int, shape: str = "circle", ink: str = "ffffff") -> bytes:
    from PIL import Image, ImageDraw, ImageFont  # Pillow; in requirements.txt
    mark = designer.SOCIAL_MARKS[network]
    big = size * 4 * SHARP  # drawn large, then scaled down for smooth edges
    img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    if shape == "rounded":
        d.rounded_rectangle((0, 0, big - 1, big - 1), radius=int(big * 0.22), fill=f"#{color}")
    elif shape == "square":
        d.rectangle((0, 0, big - 1, big - 1), fill=f"#{color}")
    else:
        d.ellipse((0, 0, big - 1, big - 1), fill=f"#{color}")
    try:
        font = ImageFont.load_default(size=int(big * {1: 0.42, 2: 0.36}.get(len(mark), 0.27)))
    except TypeError:  # older Pillow without sizes
        font = ImageFont.load_default()
    box = d.textbbox((0, 0), mark, font=font)
    # A white outline on the letters makes them bold, so they read at 20 px.
    stroke = max(1, big // 40)
    box = d.textbbox((0, 0), mark, font=font, stroke_width=stroke)
    d.text(((big - (box[2] - box[0])) / 2 - box[0], (big - (box[3] - box[1])) / 2 - box[1]), mark, font=font,
           fill=f"#{ink}", stroke_width=stroke, stroke_fill=f"#{ink}")
    out = io.BytesIO()
    # 3x the size asked for: the HTML shows it at `size` px, so it stays sharp on laptop screens set to 125-200 %.
    img.resize((size * SHARP, size * SHARP), Image.LANCZOS).save(out, format="PNG", optimize=True)
    return out.getvalue()


SHARP = 3
GLYPHS = ("phone", "mobile", "email", "website", "address")


@lru_cache(maxsize=256)
def glyph(kind: str, color: str, size: int) -> bytes:
    """Small round contact icons (phone, mobile, email, website, address): a white pictogram on a circle
    of the given colour, drawn with simple shapes. Used instead of "T", "E", "W" in contact details."""
    from PIL import Image, ImageDraw
    big = size * 8 * SHARP
    img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse((0, 0, big - 1, big - 1), fill=f"#{color}")
    w, c = "#ffffff", f"#{color}"
    u = big / 16  # drawing unit
    line = max(2, int(u * 0.9))
    if kind == "email":
        box = (4 * u, 5 * u, 12 * u, 11 * u)
        d.rectangle(box, fill=w)
        d.line((4 * u, 5.2 * u, 8 * u, 8.4 * u, 12 * u, 5.2 * u), fill=c, width=line, joint="curve")
    elif kind == "website":
        d.ellipse((3.5 * u, 3.5 * u, 12.5 * u, 12.5 * u), outline=w, width=line)
        d.ellipse((6 * u, 3.5 * u, 10 * u, 12.5 * u), outline=w, width=line)
        d.line((3.5 * u, 8 * u, 12.5 * u, 8 * u), fill=w, width=line)
    elif kind == "address":
        d.ellipse((5 * u, 3.5 * u, 11 * u, 9.5 * u), fill=w)
        d.polygon([(5.4 * u, 7.6 * u), (10.6 * u, 7.6 * u), (8 * u, 12.8 * u)], fill=w)
        d.ellipse((6.9 * u, 5.4 * u, 9.1 * u, 7.6 * u), fill=c)
    elif kind == "mobile":
        d.rounded_rectangle((5.6 * u, 3.4 * u, 10.4 * u, 12.6 * u), radius=u, fill=w)
        d.rectangle((6.4 * u, 4.6 * u, 9.6 * u, 10.6 * u), fill=c)
    else:  # phone: a handset
        d.rounded_rectangle((4 * u, 4 * u, 7.2 * u, 7.4 * u), radius=u * 0.9, fill=w)
        d.rounded_rectangle((8.8 * u, 8.6 * u, 12 * u, 12 * u), radius=u * 0.9, fill=w)
        d.line((5.4 * u, 6.6 * u, 6.2 * u, 9 * u, 8 * u, 10.6 * u, 10.2 * u, 11.2 * u), fill=w, width=int(u * 2.2), joint="curve")
    out = io.BytesIO()
    img.resize((size * SHARP, size * SHARP), Image.LANCZOS).save(out, format="PNG", optimize=True)
    return out.getvalue()
