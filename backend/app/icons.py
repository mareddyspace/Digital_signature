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
    ink_hex = f"#{ink}"
    u = big / 16
    if network == "youtube":  # a play button: rounded screen with a triangle (a generic pictogram)
        d.rounded_rectangle((3.6 * u, 5 * u, 12.4 * u, 11 * u), radius=int(u * 1.8), fill=ink_hex)
        d.polygon([(7 * u, 6.6 * u), (7 * u, 9.4 * u), (9.6 * u, 8 * u)], fill=f"#{color}")
        return _save(img, size)
    if network == "instagram":  # a camera outline: rounded square, lens and flash dot
        w = max(2, int(u * 1.05))
        d.rounded_rectangle((4.2 * u, 4.2 * u, 11.8 * u, 11.8 * u), radius=int(u * 2.2), outline=ink_hex, width=w)
        d.ellipse((6.2 * u, 6.2 * u, 9.8 * u, 9.8 * u), outline=ink_hex, width=w)
        d.ellipse((9.9 * u, 5.3 * u, 10.9 * u, 6.3 * u), fill=ink_hex)
        return _save(img, size)
    if network == "website":  # a globe
        w = max(2, int(u * 0.9))
        d.ellipse((4 * u, 4 * u, 12 * u, 12 * u), outline=ink_hex, width=w)
        d.ellipse((6.4 * u, 4 * u, 9.6 * u, 12 * u), outline=ink_hex, width=w)
        d.line((4 * u, 8 * u, 12 * u, 8 * u), fill=ink_hex, width=w)
        return _save(img, size)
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


def _save(img, size: int) -> bytes:
    from PIL import Image
    out = io.BytesIO()
    img.resize((size * SHARP, size * SHARP), Image.LANCZOS).save(out, format="PNG", optimize=True)
    return out.getvalue()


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


# ---------------------------------------------------------------- official icons (uploaded in the Brand kit)

FRAMES = ("none", "circle", "rounded", "square", "ring")
VARIANTS = ("colour", "black", "white")


def _trimmed(data: bytes):
    """The uploaded official icon with empty margins removed. Its pixels are not changed or recoloured."""
    from PIL import Image, ImageChops
    img = Image.open(io.BytesIO(data)).convert("RGBA")
    alpha = img.getchannel("A")
    if alpha.getextrema()[0] < 255:  # transparent margins
        box = alpha.point(lambda a: 255 if a > 8 else 0).getbbox()
    else:  # a flat background (JPEG): trim to where it differs from the corner colour
        bg = Image.new("RGBA", img.size, img.getpixel((0, 0)))
        box = ImageChops.difference(img, bg).convert("L").point(lambda a: 255 if a > 12 else 0).getbbox()
    return img.crop(box) if box else img


@lru_cache(maxsize=256)
def official(data: bytes, frame: str, tile: str, size: int) -> bytes:
    """An official icon placed, unaltered, in a frame: none (the icon alone), a circle, rounded or square tile
    in `tile` colour, or a thin ring in `tile` colour. Drawn at SHARP x `size` so it stays crisp; the HTML shows
    it at `size` px. Tiles are part of the picture, so they stay round in Outlook for Windows."""
    from PIL import Image, ImageDraw
    big = size * SHARP * 4
    canvas = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    d = ImageDraw.Draw(canvas)
    fill = f"#{tile}"
    if frame == "circle":
        d.ellipse((0, 0, big - 1, big - 1), fill=fill)
    elif frame == "rounded":
        d.rounded_rectangle((0, 0, big - 1, big - 1), radius=int(big * 0.24), fill=fill)
    elif frame == "square":
        d.rectangle((0, 0, big - 1, big - 1), fill=fill)
    elif frame == "ring":
        d.ellipse((0, 0, big - 1, big - 1), outline=fill, width=max(2, big // 16))
    # Room for the icon: all of it alone; otherwise clear space around it inside the tile or ring.
    room = big if frame == "none" else int(big * (0.54 if frame == "ring" else 0.58))
    icon = _trimmed(data)
    scale = min(room / icon.width, room / icon.height)
    icon = icon.resize((max(1, round(icon.width * scale)), max(1, round(icon.height * scale))), Image.LANCZOS)
    canvas.alpha_composite(icon, ((big - icon.width) // 2, (big - icon.height) // 2))
    out = io.BytesIO()
    canvas.resize((size * SHARP, size * SHARP), Image.LANCZOS).save(out, format="PNG", optimize=True)
    return out.getvalue()


def fallback(network: str, variant: str, frame: str, tile: str, size: int) -> bytes:
    """No official file uploaded for this network and version: SignGuard's own letter mark, in matching colours."""
    from . import designer
    net = designer.SOCIAL_COLORS.get(network, "#5b6b7c")[1:]
    if frame in ("circle", "rounded", "square"):
        dark_tile = sum(int(tile[i:i + 2], 16) for i in (0, 2, 4)) < 384
        ink = "ffffff" if dark_tile else {"black": "111111", "white": "111111"}.get(variant, net)
        return png(network, tile, size, frame, ink)
    color = {"black": "111111", "white": "ffffff"}.get(variant, net)
    return png(network, color, size, "circle", "111111" if variant == "white" else "ffffff")
