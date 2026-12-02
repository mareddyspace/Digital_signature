"""Round social icons as PNG images (email apps don't show SVG, and Outlook for Windows ignores
rounded corners). Each is a circle in the chosen colour with the network's short mark ("in", "f").
They are generic marks drawn by SignGuard, not the networks' logos."""
import io
from functools import lru_cache

from . import designer


@lru_cache(maxsize=256)
def png(network: str, color: str, size: int, shape: str = "circle") -> bytes:
    from PIL import Image, ImageDraw, ImageFont  # Pillow; in requirements.txt
    mark = designer.SOCIAL_MARKS[network]
    big = size * 4  # drawn large, then scaled down for smooth edges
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
           fill="#ffffff", stroke_width=stroke, stroke_fill="#ffffff")
    out = io.BytesIO()
    img.resize((size, size), Image.LANCZOS).save(out, format="PNG", optimize=True)
    return out.getvalue()
