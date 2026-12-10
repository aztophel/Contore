from __future__ import annotations

import math
from functools import lru_cache

from PIL import Image, ImageDraw

_S = 8
_INK = (20, 20, 20)
_WHITE = (248, 248, 246)
_RED = (214, 64, 58)

BALL_DESIGNS: dict[str, dict] = {
    "Poké Ball":    {"top": _RED, "bottom": _WHITE, "band": _INK, "button": _WHITE},
    "Great Ball":   {"top": (52, 108, 204), "bottom": _WHITE, "band": _INK, "button": _WHITE, "marks": [("side_stripes", (220, 60, 60))]},
    "Ultra Ball":   {"top": (52, 52, 58), "bottom": _WHITE, "band": _INK, "button": _WHITE, "marks": [("side_stripes", (250, 210, 50))]},
    "Master Ball":  {"top": (118, 70, 170), "bottom": _WHITE, "band": _INK, "button": _WHITE, "marks": [("bumps", (236, 120, 190))]},
    "Safari Ball":  {"top": (104, 140, 52), "bottom": (196, 180, 130), "band": (70, 60, 40), "button": _WHITE, "marks": [("camo", (62, 88, 36))]},
    "Fast Ball":    {"top": (240, 196, 44), "bottom": _WHITE, "band": _INK, "button": _WHITE, "marks": [("side_stripes", (214, 64, 58))]},
    "Friend Ball":  {"top": (92, 178, 84), "bottom": _WHITE, "band": _INK, "button": (250, 226, 90), "marks": [("side_stripes", (196, 236, 150))]},
    "Heavy Ball":   {"top": (92, 98, 110), "bottom": (170, 176, 188), "band": _INK, "button": _WHITE, "marks": [("rivets", (210, 214, 222))]},
    "Level Ball":   {"top": _RED, "bottom": _WHITE, "band": _INK, "button": _WHITE, "marks": [("side_stripes", _WHITE), ("arrow", _WHITE)]},
    "Love Ball":    {"top": (240, 130, 170), "bottom": _WHITE, "band": _INK, "button": _WHITE, "marks": [("heart", (255, 245, 248))]},
    "Lure Ball":    {"top": (60, 130, 206), "bottom": _WHITE, "band": _INK, "button": _WHITE, "marks": [("side_stripes", (220, 60, 60))]},
    "Moon Ball":    {"top": (40, 54, 132), "bottom": (240, 232, 190), "band": _INK, "button": _WHITE, "marks": [("moon", (250, 226, 110))]},
    "Net Ball":     {"top": (58, 178, 166), "bottom": (58, 178, 166), "band": _INK, "button": _WHITE, "marks": [("mesh", (20, 40, 40))]},
    "Dive Ball":    {"top": (40, 110, 214), "bottom": (150, 200, 245), "band": _INK, "button": _WHITE, "marks": [("bubbles", (236, 246, 255))]},
    "Nest Ball":    {"top": (140, 196, 70), "bottom": (240, 214, 120), "band": (110, 80, 40), "button": _WHITE, "marks": [("side_stripes", (250, 226, 110))]},
    "Repeat Ball":  {"top": (244, 204, 48), "bottom": _WHITE, "band": _INK, "button": _WHITE, "marks": [("side_stripes", (210, 50, 50)), ("cross", (210, 50, 50))]},
    "Timer Ball":   {"top": _WHITE, "bottom": _WHITE, "band": _INK, "button": _WHITE, "marks": [("checker", (214, 64, 58))]},
    "Luxury Ball":  {"top": (38, 38, 42), "bottom": (38, 38, 42), "band": (236, 190, 60), "button": (236, 190, 60), "marks": [("side_stripes", (214, 64, 58))]},
    "Premier Ball": {"top": _WHITE, "bottom": _WHITE, "band": (214, 64, 58), "button": (214, 64, 58), "marks": []},
    "Dusk Ball":    {"top": (52, 134, 66), "bottom": (36, 36, 42), "band": _INK, "button": (170, 236, 90), "marks": [("side_stripes", (170, 236, 90))]},
    "Heal Ball":    {"top": (240, 134, 176), "bottom": _WHITE, "band": _INK, "button": _WHITE, "marks": [("cross", (255, 250, 250))]},
    "Quick Ball":   {"top": (66, 164, 234), "bottom": _WHITE, "band": _INK, "button": _WHITE, "marks": [("side_stripes", (250, 214, 60))]},
    "Dream Ball":   {"top": (240, 150, 204), "bottom": (186, 224, 255), "band": _WHITE, "button": _WHITE, "marks": [("sparkle", (255, 255, 255))]},
    "Cherish Ball": {"top": (210, 40, 52), "bottom": (36, 36, 42), "band": (240, 196, 70), "button": (240, 196, 70), "marks": [("side_stripes", (240, 196, 70))]},
}


def _mark(draw: ImageDraw.ImageDraw, kind: str, color: tuple, c: float, r: float, top: tuple) -> None:
    fill = color + (255,)
    if kind == "side_stripes":
        for a0, a1 in ((196, 232), (308, 344)):
            draw.arc([c - r * 0.9, c - r * 0.9, c + r * 0.9, c + r * 0.9], a0, a1, fill=fill, width=max(2, int(r * 0.22)))
    elif kind == "bumps":
        for dx in (-0.62, 0.62):
            x, y, br = c + r * dx, c - r * 0.5, r * 0.3
            draw.ellipse([x - br, y - br, x + br, y + br], fill=fill)
    elif kind == "cross":
        x, y, arm, w = c, c - r * 0.52, r * 0.22, r * 0.07
        draw.rectangle([x - arm, y - w, x + arm, y + w], fill=fill)
        draw.rectangle([x - w, y - arm, x + w, y + arm], fill=fill)
    elif kind == "heart":
        x, y, hr = c, c - r * 0.5, r * 0.2
        draw.ellipse([x - hr * 1.7, y - hr * 1.3, x - hr * 0.1, y + hr * 0.3], fill=fill)
        draw.ellipse([x + hr * 0.1, y - hr * 1.3, x + hr * 1.7, y + hr * 0.3], fill=fill)
        draw.polygon([(x - hr * 1.75, y - hr * 0.1), (x + hr * 1.75, y - hr * 0.1), (x, y + hr * 1.7)], fill=fill)
    elif kind == "moon":
        x, y, mr = c, c - r * 0.5, r * 0.3
        draw.ellipse([x - mr, y - mr, x + mr, y + mr], fill=fill)
        draw.ellipse([x - mr * 0.45, y - mr * 1.15, x + mr * 1.45, y + mr * 0.75], fill=top + (255,))
    elif kind == "mesh":
        for i in range(-3, 4):
            off = i * r * 0.3
            draw.line([c - r, c + off - r * 0.5, c + r, c + off + r * 0.5], fill=fill, width=max(1, int(r * 0.05)))
            draw.line([c - r, c + off + r * 0.5, c + r, c + off - r * 0.5], fill=fill, width=max(1, int(r * 0.05)))
    elif kind == "checker":
        cell = r * 0.3
        for row in range(3):
            for col in range(-3, 3):
                if (row + col) % 2 == 0:
                    x, y = c + col * cell, c - r + row * cell
                    draw.rectangle([x, y, x + cell, y + cell], fill=fill)
    elif kind == "bubbles":
        for dx, dy, br in ((-0.4, -0.55, 0.16), (0.1, -0.35, 0.22), (0.5, -0.6, 0.12)):
            x, y = c + r * dx, c + r * dy
            draw.ellipse([x - r * br, y - r * br, x + r * br, y + r * br], outline=fill, width=max(2, int(r * 0.05)))
    elif kind == "sparkle":
        x, y, sr = c, c - r * 0.52, r * 0.3
        draw.polygon([(x, y - sr), (x + sr * 0.28, y - sr * 0.28), (x + sr, y), (x + sr * 0.28, y + sr * 0.28),
                      (x, y + sr), (x - sr * 0.28, y + sr * 0.28), (x - sr, y), (x - sr * 0.28, y - sr * 0.28)], fill=fill)
    elif kind == "rivets":
        for dx in (-0.55, 0.55):
            x, y, br = c + r * dx, c - r * 0.45, r * 0.09
            draw.ellipse([x - br, y - br, x + br, y + br], fill=fill)
    elif kind == "arrow":
        x, y, ar = c, c - r * 0.5, r * 0.25
        draw.polygon([(x, y - ar), (x + ar, y + ar * 0.5), (x - ar, y + ar * 0.5)], fill=fill)
    elif kind == "camo":
        for ang, dist, br in ((0.3, 0.55, 0.28), (1.9, 0.6, 0.22), (3.4, 0.5, 0.3), (4.6, 0.65, 0.2), (5.5, 0.4, 0.25), (2.6, 0.2, 0.18)):
            x, y = c + math.cos(ang) * r * dist, c + math.sin(ang) * r * dist
            draw.ellipse([x - r * br, y - r * br, x + r * br, y + r * br], fill=fill)


def draw_ball(ball: str | None, radius: int, status_tint: tuple[int, int, int] | None = None, pad: int = 1) -> Image.Image:
    """RGBA tile (2*radius + 2*pad square) of the ball's icon. A status tint replaces the top colour (the status read-out)."""
    return _ball_tile(ball if ball in BALL_DESIGNS else "Poké Ball", radius, status_tint, pad).copy()


@lru_cache(maxsize=512)
def _ball_tile(ball: str, radius: int, tint: tuple[int, int, int] | None, pad: int) -> Image.Image:
    d = BALL_DESIGNS[ball]
    size = (radius * 2 + pad * 2) * _S
    c, r = size / 2, radius * _S
    box = [c - r, c - r, c + r, c + r]

    layer = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    draw.pieslice(box, 180, 360, fill=(tint or d["top"]) + (255,))
    draw.pieslice(box, 0, 180, fill=d["bottom"] + (255,))
    for kind, color in d.get("marks", []):
        _mark(draw, kind, color, c, r, tint or d["top"])

    band = max(_S, int(r * 0.17))
    draw.rectangle([c - r, c - band / 2, c + r, c + band / 2], fill=d["band"] + (255,))

    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).ellipse(box, fill=255)
    layer.putalpha(Image.composite(layer.getchannel("A"), Image.new("L", (size, size), 0), mask))

    draw = ImageDraw.Draw(layer)
    draw.ellipse(box, outline=_INK + (255,), width=max(_S // 2, int(r * 0.09)))
    br = r * 0.3
    draw.ellipse([c - br, c - br, c + br, c + br], fill=d["button"] + (255,), outline=_INK + (255,), width=max(_S // 2, int(r * 0.07)))
    return layer.resize((radius * 2 + pad * 2,) * 2, Image.LANCZOS)
