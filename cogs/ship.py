from __future__ import annotations

import asyncio
import colorsys
import hashlib
import math
import random
from io import BytesIO
from itertools import count
from random import Random
from traceback import print_exc

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter

from discord import AllowedMentions, Embed, File, Interaction, User, app_commands
from discord.app_commands import allowed_contexts, describe
from discord.ext import commands
from discord.utils import escape_markdown

from core import i18n
from core.imaging import fetch_image_bytes, get_font
from core.ship_names import ship_name


_MAGIC = 549114
TIER_STARTS = (0, 15, 35, 55, 75, 90, 100)


_HEARTS = ("💔", "🩶", "🩷", "💗", "💘", "💞", "💖")
_COLORS = (0x5A6285, 0xA85C88, 0xE2427A, 0xE0245E, 0xFF4D94, 0xFF5C9E, 0xFFC65C)
_VERDICTS = ("disaster", "unlikely", "maybe", "promising", "great", "destined", "perfect")

WIDTH, HEIGHT = 1100, 400
AVATAR = 196
_SS = 3
_SCALE = 1.18

_LIQUID = (
    [(0.0, (84, 92, 122)), (1.0, (128, 136, 166))],
    [(0.0, (168, 92, 136)), (1.0, (212, 140, 176))],
    [(0.0, (226, 66, 118)), (1.0, (255, 130, 172))],
    [(0.0, (206, 30, 80)), (1.0, (255, 98, 132))],
    [(0.0, (196, 20, 84)), (1.0, (255, 96, 154))],
    [(0.0, (160, 10, 90)), (0.7, (255, 64, 140)), (1.0, (255, 176, 120))],
    [(0.0, (150, 8, 84)), (0.5, (255, 60, 126)), (1.0, (255, 214, 120))]
)
_GLOW = (
    (0, 0, 0, 0), (255, 140, 190, 40), (255, 120, 170, 85),
    (255, 92, 142, 120), (255, 110, 170, 160),
    (255, 196, 120, 190), (255, 222, 150, 230)
)
_GOLD = (255, 211, 112)

Color = tuple[float, float, float]


def _heart_points(cx: float, cy: float, width: float, n: int = 360) -> list[tuple[float, float]]:
    k = width / 32
    pts = []
    for i in range(n):
        t = i / n * 2 * math.pi
        x = 16 * math.sin(t) ** 3
        y = 13 * math.cos(t) - 5 * math.cos(2 * t) - 2 * math.cos(3 * t) - math.cos(4 * t)
        pts.append((cx + x * k, cy - (y + 2.5) * k))
    return pts


def _scaled(pts: list[tuple[float, float]], cx: float, cy: float, f: float) -> list[tuple[float, float]]:
    return [(cx + (x - cx) * f, cy + (y - cy) * f) for x, y in pts]


def _star(d: ImageDraw.ImageDraw, x: float, y: float, r: float, fill: tuple[int, ...]) -> None:
    pts = []
    for i in range(8):
        a = i * math.pi / 4 - math.pi / 2
        rr = r if i % 2 == 0 else r * 0.22
        pts.append((x + math.cos(a) * rr, y + math.sin(a) * rr))
    d.polygon(pts, fill=fill)


def _gradient(h: int, w: int, y0: float, y1: float, stops: list[tuple[float, tuple[int, ...]]]) -> np.ndarray:
    ys = np.clip((np.arange(h, dtype=np.float32) - y0) / max(y1 - y0, 1), 0, 1)
    pos = [p for p, _ in stops]
    cols = np.array([c for _, c in stops], np.float32)
    col = np.stack([np.interp(1 - ys, pos, cols[:, k]) for k in range(3)], axis=1)
    return np.repeat(col[:, None, :], w, axis=1)


def _wing(d: ImageDraw.ImageDraw, root: tuple[float, float], side: int, size: float) -> None:
    rx, ry = root
    for row, (scale, base_angle) in enumerate(((1.0, -112), (0.72, -92))):
        for k in range(6 if row == 0 else 5):
            angle = math.radians(base_angle + k * (17 if row == 0 else 19))
            reach = size * scale * (1.0 - k * 0.065)
            dx, dy = math.cos(angle) * side * -1 if False else math.cos(angle), math.sin(angle)
            tip = (rx + side * abs(dx) * reach * 1.15, ry + dy * reach)
            vx, vy = tip[0] - rx, tip[1] - ry
            length = math.hypot(vx, vy)
            nx, ny = -vy / length, vx / length
            wdt = size * 0.1 * scale

            pts = [(rx, ry)]
            for f, wf in ((0.3, 0.7), (0.55, 1.0), (0.8, 0.7), (0.93, 0.35)):
                pts.append((rx + vx * f + nx * wdt * wf, ry + vy * f + ny * wdt * wf))
            pts.append(tip)
            for f, wf in ((0.93, 0.35), (0.8, 0.7), (0.55, 1.0), (0.3, 0.7)):
                pts.append((rx + vx * f - nx * wdt * wf, ry + vy * f - ny * wdt * wf))

            shade = 255 - row * 10
            d.polygon(pts, fill=(shade, shade - 2, shade - 8, 250), outline=(255, 214, 140, 255))
            d.line([(rx + vx * 0.12, ry + vy * 0.12), (rx + vx * 0.88, ry + vy * 0.88)], fill=(255, 226, 170, 150), width=max(1, int(size * 0.012)))

def _draw_heart(percent: int, tier: int, seed: int) -> Image.Image:
    rng = Random(seed ^ 0x5EED)
    hw, hh, s = 440, 400, _SS
    cx, cy, width = hw / 2, hh / 2 + 18, 230.0
    pts = _heart_points(cx * s, cy * s, width * s)
    big = (hw * s, hh * s)
    top, bottom = min(y for _, y in pts), max(y for _, y in pts)
    mask = Image.new("L", big, 0)
    ImageDraw.Draw(mask).polygon(pts, fill=255)
    out = Image.new("RGBA", big, (0, 0, 0, 0))

    if tier == 6:
        wings = Image.new("RGBA", big, (0, 0, 0, 0))
        wd = ImageDraw.Draw(wings)
        for side in (-1, 1):
            _wing(wd, (cx * s + side * 84 * s, cy * s - 34 * s), side, 150 * s)
        out.alpha_composite(wings.filter(ImageFilter.GaussianBlur(9 * s)))
        out.alpha_composite(wings)

    glow = _GLOW[tier]
    if glow[3]:
        halo = Image.new("RGBA", big, glow[:3] + (0,))
        halo.putalpha(mask.filter(ImageFilter.GaussianBlur((10 + tier * 3) * s)).point(lambda v: int(v * glow[3] / 255 * 1.6)))
        out.alpha_composite(halo)

    body = Image.new("RGBA", big, (20, 10, 30, 0))
    body.putalpha(mask.point(lambda v: int(v * 0.62)))
    out.alpha_composite(body)

    frac = percent / 100
    liquid = Image.new("RGBA", big, (0, 0, 0, 0))
    if percent > 0:
        yy, xx = np.mgrid[0:big[1], 0:big[0]].astype(np.float32)
        if percent < 100:
            rows = np.asarray(mask, np.float32).sum(axis=1)[::-1].cumsum()
            level = big[1] - 1 - int(np.searchsorted(rows, frac * rows[-1]))
        else:
            level = top - 30 * s

        amp = 5.0 * s if percent < 100 else 0.0
        ph = rng.uniform(0, 6.28)
        wave = amp * np.sin(xx / (46 * s) * math.pi + ph) + amp * 0.45 * np.sin(xx / (21 * s) * math.pi + ph * 2)
        surface = level + wave
        back = level - 9 * s + (amp * np.sin(xx / (52 * s) * math.pi + ph + 2.2) if amp else 0)
        colour = _gradient(big[1], big[0], top, bottom, [(p, c) for p, c in _LIQUID[tier]])
        fill = 1 - np.clip((surface - yy) / (1.6 * s) + 0.5, 0, 1)
        rim = np.clip(1 - np.abs(yy - surface - 1.5 * s) / (3.5 * s), 0, 1) * (1 if percent < 100 else 0)
        behind = (1 - np.clip((back - yy) / (1.6 * s) + 0.5, 0, 1)) * (1 - fill)
        rgb = colour * fill[..., None] + np.minimum(255, colour * 1.18 + 20) * behind[..., None] * 0.55
        rgb = np.minimum(255, rgb + rim[..., None] * np.array([255, 235, 240], np.float32) * 0.5)
        alpha = np.clip(fill + behind * 0.5, 0, 1) * 235
        liquid = Image.fromarray(np.dstack([np.clip(rgb, 0, 255), alpha]).astype(np.uint8), "RGBA")

        if tier >= 2:
            bd = ImageDraw.Draw(liquid, "RGBA")
            for _ in range(5 + tier * 2):
                bx = rng.uniform(cx - 70, cx + 70) * s
                by = rng.uniform(level / s + 14, bottom / s - 8) * s if level / s + 14 < bottom / s - 8 else bottom - 20 * s
                r = rng.uniform(2, 5.5) * s
                bd.ellipse([bx - r, by - r, bx + r, by + r], outline=(255, 255, 255, 120), width=max(1, s))

        liquid.putalpha(ImageChops.multiply(liquid.getchannel("A"), mask))
        out.alpha_composite(liquid)

    if tier >= 1:
        gloss = Image.new("RGBA", big, (0, 0, 0, 0))
        gd = ImageDraw.Draw(gloss)
        lx, ly = cx * s - 62 * s, top + 34 * s
        gd.ellipse([lx - 30 * s, ly - 16 * s, lx + 22 * s, ly + 22 * s], fill=(255, 255, 255, 105))
        gd.ellipse([lx + 28 * s, ly - 6 * s, lx + 40 * s, ly + 6 * s], fill=(255, 255, 255, 120))
        gloss.putalpha(ImageChops.multiply(gloss.getchannel("A"), mask.filter(ImageFilter.MinFilter(9 * s // 3 * 2 + 1))))
        out.alpha_composite(gloss.filter(ImageFilter.GaussianBlur(1.2 * s)))

    d = ImageDraw.Draw(out, "RGBA")
    if tier == 0:
        x, y = cx * s + 4 * s, top + 36 * s
        path = [(x, y)]
        while y < bottom - 6 * s:
            y += rng.uniform(16, 26) * s
            x += rng.uniform(-15, 15) * s
            path.append((x, y))

        crack = Image.new("RGBA", big, (0, 0, 0, 0))
        cd = ImageDraw.Draw(crack, "RGBA")
        cd.line(path, fill=(12, 6, 18, 250), width=7 * s, joint="curve")
        cd.line([(px - 5 * s, py) for px, py in path], fill=(255, 255, 255, 70), width=2 * s)
        cd.line([(px + 5 * s, py) for px, py in path], fill=(255, 255, 255, 70), width=2 * s)
        crack.putalpha(ImageChops.multiply(crack.getchannel("A"), mask))
        out.alpha_composite(crack)

    ring = (150, 158, 178, 235) if tier == 0 else ((255, 255, 255, 240) if tier < 5 else _GOLD + (255,))
    d.line(pts + pts[:1], fill=ring, width=(5 if tier < 5 else 7) * s, joint="curve")
    if tier >= 4:
        d.line(_scaled(pts, cx * s, cy * s, 0.9) + _scaled(pts, cx * s, cy * s, 0.9)[:1], fill=(255, 220, 232, 190) if tier == 4 else (255, 247, 214, 230), width=2 * s, joint="curve")

    if tier >= 5:
        for i in range(0, len(pts), 9):
            x, y = pts[i]
            r = (5.2 if i % 18 == 0 else 3.4) * s
            d.ellipse([x - r, y - r, x + r, y + r], fill=_GOLD + (255,) if i % 18 else (255, 246, 214, 255), outline=(190, 120, 40, 255), width=max(1, s // 2))

    if tier >= 4:
        for _ in range((7, 12, 18)[tier - 4]):
            a = rng.uniform(0, 2 * math.pi)
            r = rng.uniform(1.0, 1.45)
            x, y = cx * s + math.cos(a) * 126 * s * r, cy * s - 8 * s + math.sin(a) * 104 * s * r
            _star(d, x, y, rng.uniform(5, 14) * s, (255, 250, 226, 235) if rng.random() < 0.6 else _GOLD + (235,))
        for _ in range((4, 6, 9)[tier - 4]):
            a = rng.uniform(0, 2 * math.pi)
            r = rng.uniform(1.12, 1.5)
            x, y = cx * s + math.cos(a) * 118 * s * r, cy * s - 12 * s + math.sin(a) * 100 * s * r
            mini = _heart_points(x, y, rng.uniform(13, 24) * s, 60)
            d.polygon(mini, fill=(255, 140, 180, 215) if tier < 6 else (255, 190, 150, 225))

    if tier == 6:
        hx, hy = cx * s, top - 16 * s
        halo_layer = Image.new("RGBA", big, (0, 0, 0, 0))
        hd = ImageDraw.Draw(halo_layer, "RGBA")
        hd.ellipse([hx - 58 * s, hy - 52 * s, hx + 58 * s, hy - 10 * s], outline=(255, 226, 140, 255), width=5 * s)
        out.alpha_composite(halo_layer.filter(ImageFilter.GaussianBlur(7 * s)))
        out.alpha_composite(halo_layer)

    return out.resize((round(hw * _SCALE), round(hh * _SCALE)), Image.LANCZOS)


def _rainbow(w: int, h: int, shift: float = 0.0) -> Image.Image:
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    hue = ((xx + yy * 0.6) / (w + h * 0.6) + shift) % 1.0
    rgb = np.stack([np.vectorize(lambda v: colorsys.hsv_to_rgb(v, 0.55, 1.0)[k])(hue[::8, ::8]) for k in range(3)], axis=-1)
    small = Image.fromarray((rgb * 255).astype(np.uint8), "RGB")
    return small.resize((w, h), Image.BICUBIC)


def _round_mask(size: tuple[int, int], radius: int) -> Image.Image:
    big = Image.new("L", (size[0] * 3, size[1] * 3), 0)
    ImageDraw.Draw(big).rounded_rectangle([0, 0, big.width - 1, big.height - 1], radius=radius * 3, fill=255)
    return big.resize(size, Image.LANCZOS)


def _avatar(raw: bytes | None, label: str, seed: int) -> Image.Image:
    im = None
    if raw:
        try:
            im = Image.open(BytesIO(raw))
            im.seek(0)
            im = im.convert("RGBA")
        except Exception:
            im = None

    if im is None:
        r, g, b = (int(c * 255) for c in colorsys.hsv_to_rgb((seed % 360) / 360, 0.45, 0.62))
        im = Image.new("RGBA", (256, 256), (r, g, b, 255))
        ImageDraw.Draw(im).text((128, 128), (label.strip()[:1] or "?").upper(), fill=(255, 255, 255, 235), font=get_font("bold", 130), anchor="mm")

    side = min(im.size)
    im = im.crop(((im.width - side) // 2, (im.height - side) // 2, (im.width + side) // 2, (im.height + side) // 2))
    return im.resize((AVATAR, AVATAR), Image.LANCZOS)


def _place_avatar(card: Image.Image, avatar: Image.Image, cx: int, cy: int, tier: int, shift: float) -> None:
    ring = 9
    size = AVATAR + ring * 2
    glow_alpha = (0, 0, 40, 70, 100, 150, 190)[tier]
    if glow_alpha:
        glow = Image.new("RGBA", card.size, (0, 0, 0, 0))
        tint = (255, 255, 255) if tier < 4 else _GOLD
        ImageDraw.Draw(glow).ellipse([cx - size // 2 - 3, cy - size // 2 - 3, cx + size // 2 + 3, cy + size // 2 + 3], fill=tint + (glow_alpha,))
        card.alpha_composite(glow.filter(ImageFilter.GaussianBlur(16)))

    disc = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    if tier == 6:
        disc.paste(_rainbow(size, size, shift), (0, 0))
    else:
        disc.paste(Image.new("RGBA", (size, size), (150, 158, 178, 255) if tier == 0 else (_GOLD + (255,) if tier >= 5 else (255, 255, 255, 255))))

    outer = Image.new("L", (size * 3, size * 3), 0)
    ImageDraw.Draw(outer).ellipse([0, 0, size * 3 - 1, size * 3 - 1], fill=255)
    disc.putalpha(outer.resize((size, size), Image.LANCZOS))
    inner = Image.new("L", (size * 3, size * 3), 0)
    ImageDraw.Draw(inner).ellipse([ring * 3, ring * 3, (size - ring) * 3 - 1, (size - ring) * 3 - 1], fill=255)
    face = avatar.copy()
    face.putalpha(ImageChops.multiply(avatar.getchannel("A"), inner.resize((size, size), Image.LANCZOS).crop((ring, ring, ring + AVATAR, ring + AVATAR))))
    disc.alpha_composite(face, (ring, ring))
    card.alpha_composite(disc, (cx - size // 2, cy - size // 2))


def render_card(percent: int, seed: int, avatar_left: bytes | None = None, avatar_right: bytes | None = None, labels: tuple[str, str] = ("?", "?")) -> bytes:
    tier = tier_of(percent)
    card = render_scene(WIDTH, HEIGHT, tier, seed).convert("RGBA")

    box = (30, 36, WIDTH - 30, HEIGHT - 36)
    size = (box[2] - box[0], box[3] - box[1])
    pmask = _round_mask(size, 40)
    shadow = Image.new("RGBA", card.size, (0, 0, 0, 0))
    shadow.paste((0, 0, 0, 120), (box[0], box[1] + 8), pmask)
    card.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(14)))
    glass = card.crop(box).filter(ImageFilter.GaussianBlur(5))
    glass = Image.blend(glass, Image.new("RGBA", size, (18, 10, 30, 255)), 0.24)
    sheen = Image.new("RGBA", size, (255, 255, 255, 0))
    sheen.putalpha(Image.linear_gradient("L").resize(size).transpose(Image.FLIP_TOP_BOTTOM).point(lambda v: v // 9))
    glass.alpha_composite(sheen)
    card.paste(glass, (box[0], box[1]), pmask)

    edge = Image.new("RGBA", size, (0, 0, 0, 0))
    edge_color = _GOLD + (210,) if tier == 5 else (255, 255, 255, 80)
    if tier == 6:
        edge.paste(_rainbow(size[0], size[1], 0.0).convert("RGBA"), (0, 0))
        stripe = Image.new("L", size, 0)
        ImageDraw.Draw(stripe).rounded_rectangle([0, 0, size[0] - 1, size[1] - 1], radius=40, outline=255, width=4)
        edge.putalpha(stripe)
    else:
        ImageDraw.Draw(edge).rounded_rectangle([0, 0, size[0] - 1, size[1] - 1], radius=40, outline=edge_color, width=2)
    card.alpha_composite(edge, (box[0], box[1]))

    cy = HEIGHT // 2
    if tier >= 5:
        rays = Image.new("RGBA", card.size, (0, 0, 0, 0))
        rd = ImageDraw.Draw(rays)
        rng = Random(seed)
        for k in range(16):
            a = k / 16 * 2 * math.pi + rng.uniform(-0.05, 0.05)
            spread = 0.05
            rd.polygon([
                (WIDTH / 2, cy), (WIDTH / 2 + math.cos(a - spread) * 420, cy + math.sin(a - spread) * 420),
                (WIDTH / 2 + math.cos(a + spread) * 420, cy + math.sin(a + spread) * 420)
            ], fill=(255, 226, 160, 46 if tier == 5 else 64))

        rays = rays.filter(ImageFilter.GaussianBlur(5))
        clip = Image.new("L", card.size, 0)
        clip.paste(pmask, (box[0], box[1]))
        rays.putalpha(ImageChops.multiply(rays.getchannel("A"), clip))
        card.alpha_composite(rays)

    _place_avatar(card, _avatar(avatar_left, labels[0], seed), 188, cy, tier, 0.0)
    _place_avatar(card, _avatar(avatar_right, labels[1], seed >> 8), WIDTH - 188, cy, tier, 0.5)
    heart = _draw_heart(percent, tier, seed)
    card.paste(heart, (WIDTH // 2 - heart.width // 2, cy - heart.height // 2 + (16 if tier == 6 else 4)), heart)

    text = f"{percent}%"
    font = get_font("bold", 58 if percent >= 100 else 72)
    ImageDraw.Draw(card).text((WIDTH // 2, cy + (22 if tier == 6 else 10)), text, font=font, fill=(255, 255, 255, 255), anchor="mm", stroke_width=4, stroke_fill=(48, 8, 34, 235))

    buf = BytesIO()
    card.convert("RGB").save(buf, "PNG", optimize=False, compress_level=4)
    return buf.getvalue()


def _score(magic: int, a: int, b: int) -> int:
    low, high = sorted((a, b))
    digest = hashlib.sha256(f"contore/ship/{magic}:{low}:{high}".encode()).digest()
    return int.from_bytes(digest[:8], "big") % 101


def compatibility(a: int, b: int) -> int:
    return 100 if a == b else _score(_MAGIC, a, b)


def tier_of(percent: int) -> int:
    return sum(percent >= start for start in TIER_STARTS) - 1


def scene_seed(a: int, b: int) -> int:
    low, high = sorted((a, b))
    return int.from_bytes(hashlib.sha256(f"contore/ship/scene:{low}:{high}".encode()).digest()[:8], "big")


def _rgb(*c: float) -> np.ndarray:
    return np.array(c, dtype=np.float32)


def _smooth(edge0: float, edge1: float, x: np.ndarray) -> np.ndarray:
    t = np.clip((x - edge0) / (edge1 - edge0), 0.0, 1.0)
    return t * t * (3 - 2 * t)


def _fbm(w: int, h: int, cell: float, octaves: int, rng: np.random.Generator, stretch: float = 1.0) -> np.ndarray:
    total = np.zeros((h, w), np.float32)
    amp, norm = 1.0, 0.0
    for o in range(octaves):
        gw = max(2, int(w / (cell * stretch) * 2 ** o) + 2)
        gh = max(2, int(h / cell * 2 ** o) + 2)
        grid = Image.fromarray((rng.random((gh, gw)) * 255).astype(np.uint8))
        total += np.asarray(grid.resize((w, h), Image.BICUBIC), np.float32) / 255.0 * amp
        norm += amp
        amp *= 0.5
    return total / norm


def _vertical(w: int, h: int, stops: list[tuple[float, tuple[float, float, float]]]) -> np.ndarray:
    ys = np.linspace(0, 1, h, dtype=np.float32)
    pos = [p for p, _ in stops]
    cols = np.array([c for _, c in stops], np.float32)
    column = np.stack([np.interp(ys, pos, cols[:, k]) for k in range(3)], axis=1)
    return np.repeat(column[:, None, :], w, axis=1)


def _radial(w: int, h: int, cx: float, cy: float, radius: float, power: float = 2.0) -> np.ndarray:
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    d = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2) / radius
    return np.clip(1.0 - d, 0.0, 1.0) ** power


def _over(canvas: np.ndarray, layer_rgb: np.ndarray | tuple, alpha: np.ndarray) -> None:
    canvas *= 1 - alpha[..., None]
    canvas += np.asarray(layer_rgb, np.float32) * alpha[..., None] if np.ndim(layer_rgb) < 3 else layer_rgb * alpha[..., None]


def _paint(img: np.ndarray, draw_fn, blur: float = 0.0, additive: bool = False) -> None:
    h, w = img.shape[:2]
    layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw_fn(ImageDraw.Draw(layer, "RGBA"))
    if blur:
        layer = layer.convert("RGBa").filter(ImageFilter.GaussianBlur(blur)).convert("RGBA")

    arr = np.asarray(layer, np.float32)
    alpha = arr[..., 3] / 255.0
    if additive:
        img += arr[..., :3] * alpha[..., None]
    else:
        img *= 1 - alpha[..., None]
        img += arr[..., :3] * alpha[..., None]


def _clouds(img: np.ndarray, rng: np.random.Generator, y0: float, y1: float, coverage: float, lit: Color, shade: Color, light: tuple[float, float] = (0.6, -0.8), opacity: float = 1.0, cell: float = 70) -> None:
    h, w = img.shape[:2]
    n = _fbm(w, h, cell, 5, rng, stretch=2.4)
    band = _smooth(y0 * h - 40, y0 * h + 30, np.mgrid[0:h, 0:w][0].astype(np.float32)) * (1 - _smooth(y1 * h - 50, y1 * h + 20, np.mgrid[0:h, 0:w][0].astype(np.float32)))
    density = _smooth(1 - coverage - 0.08, 1 - coverage + 0.12, n) * band
    gy, gx = np.gradient(np.asarray(Image.fromarray((n * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(7)), np.float32) / 255.0)
    shade_amount = np.clip(0.5 + (gx * light[0] + gy * light[1]) * 28.0, 0.0, 1.0)  # >0.5 faces the light
    color = np.asarray(shade, np.float32) * (1 - shade_amount[..., None]) + np.asarray(lit, np.float32) * shade_amount[..., None]
    _over(img, color, np.clip(density * opacity, 0, 1))


def _ridge_y(w: int, rng: Random, base: float, amp: float, peaky: float) -> np.ndarray:
    xs = np.arange(w, dtype=np.float32)
    y = np.full(w, base, np.float32)
    for k in range(1, 6):
        freq = rng.uniform(0.6, 1.4) * k * 2 * math.pi / w * 1.7
        wave = np.sin(xs * freq + rng.uniform(0, 6.28))
        y -= amp / k * (peaky * (1 - np.abs(wave)) + (1 - peaky) * wave)
    return y


def _ridge(img: np.ndarray, rng: Random, base: float, amp: float, peaky: float, color: Color, haze: Color, haze_amount: float, snow: bool = False) -> None:
    h, w = img.shape[:2]
    top = _ridge_y(w, rng, base, amp, peaky)
    yy = np.mgrid[0:h, 0:w][0].astype(np.float32)
    alpha = _smooth(0, 1.6, yy - top[None, :])
    depth = np.clip((yy - top[None, :]) / max(amp * 2.5, 1), 0, 1)
    shade = np.asarray(color, np.float32)[None, None, :] * (1 - 0.18 * depth[..., None])
    shade = shade * (1 - haze_amount) + np.asarray(haze, np.float32) * haze_amount * (0.55 + 0.45 * (1 - depth[..., None]))
    if snow:
        cap = _smooth(0, 1.2, (top[None, :] + amp * 0.45) - yy) * alpha
        shade = shade * (1 - cap[..., None] * 0.85) + np.array([244, 246, 255], np.float32) * cap[..., None] * 0.85

    _over(img, shade, alpha)


def _glow(img: np.ndarray, cx: float, cy: float, radius: float, color: Color, strength: float, power: float = 2.2) -> None:
    h, w = img.shape[:2]
    img += _radial(w, h, cx, cy, radius, power)[..., None] * np.asarray(color, np.float32) * strength


def _disc(img: np.ndarray, cx: float, cy: float, r: float, color: Color, crescent: float = 0.0) -> None:
    h, w = img.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    alpha = 1 - _smooth(r - 1.5, r + 1.0, np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2))
    if crescent:
        bite = 1 - _smooth(r * 0.92 - 1.5, r * 0.92 + 1.0, np.sqrt((xx - cx - r * crescent) ** 2 + (yy - cy + r * 0.12) ** 2))
        alpha = alpha * (1 - bite)
    _over(img, color, alpha)


def _stars(img: np.ndarray, rng: Random, count: int, y_max: float, brightness: float = 1.0, tint: Color = (255, 255, 255)) -> None:
    h, w = img.shape[:2]

    def draw(d: ImageDraw.ImageDraw) -> None:
        for _ in range(count):
            x, y = rng.uniform(0, w), rng.uniform(0, h * y_max)
            fade = 1 - y / (h * y_max) * 0.6
            a = int(255 * min(1, rng.uniform(0.25, 1.0) * brightness * fade))
            r = rng.choice((0.7, 0.9, 1.1, 1.3, 1.8))
            d.ellipse([x - r, y - r, x + r, y + r], fill=(*[int(c) for c in tint], a))
            if r > 1.6 and rng.random() < 0.6:  # a few twinkle
                for dx, dy in ((1, 0), (0, 1)):
                    d.line([x - dx * 7, y - dy * 7, x + dx * 7, y + dy * 7], fill=(*[int(c) for c in tint], a // 2), width=1)

    _paint(img, draw)
    _paint(img, draw, blur=2.5, additive=True)


def _reflect(img: np.ndarray, horizon: float, rng: Random, tint: Color, strength: float = 0.8, ripple: float = 3.0) -> None:
    h, w = img.shape[:2]
    hy = int(horizon * h)
    depth = h - hy
    src = img[max(0, hy - depth):hy][::-1]
    if src.shape[0] < depth:
        src = np.concatenate([src, np.repeat(src[-1:], depth - src.shape[0], axis=0)], axis=0)

    rows = np.arange(depth, dtype=np.float32)
    shift = (np.sin(rows * 0.55 + rng.uniform(0, 6)) * ripple * (0.35 + rows / depth)).astype(np.int32)
    out = np.empty_like(src)
    for r in range(depth):
        out[r] = np.roll(src[r], int(shift[r]), axis=0)

    fade = (1 - rows / depth * 0.55)[:, None, None]
    water = out * 0.62 * fade + np.asarray(tint, np.float32) * (1 - 0.62 * fade) * strength
    glints = (np.asarray(Image.fromarray((np.random.default_rng(rng.randint(0, 9999)).random((depth, w // 6 + 2)) * 255).astype(np.uint8)).resize((w, depth), Image.BICUBIC), np.float32) / 255.0)
    water += (_smooth(0.72, 0.95, glints) * 26)[..., None] * (1 - rows / depth)[:, None, None]
    edge = _smooth(0, 3, rows)[:, None, None]
    img[hy:] = img[hy:] * (1 - edge) + water * edge


def _petals(img: np.ndarray, rng: Random, count: int, color: Color, size: tuple[float, float], blur: float = 0.0, alpha: tuple[int, int] = (150, 235)) -> None:
    h, w = img.shape[:2]

    def draw(d: ImageDraw.ImageDraw) -> None:
        for _ in range(count):
            x, y, s = rng.uniform(0, w), rng.uniform(0, h), rng.uniform(*size)
            angle = rng.uniform(0, math.pi)
            tilt = rng.uniform(0.35, 0.65)
            pts = []
            for k in range(14):
                t = k / 14 * 2 * math.pi
                px, py = math.cos(t) * s, math.sin(t) * s * tilt * (1 + 0.35 * math.cos(t))
                pts.append((x + px * math.cos(angle) - py * math.sin(angle), y + px * math.sin(angle) + py * math.cos(angle)))

            shade = rng.uniform(0.85, 1.05)
            d.polygon(pts, fill=(*[int(min(255, c * shade)) for c in color], rng.randint(*alpha)))

    _paint(img, draw, blur=blur)


def _blossoms(img: np.ndarray, rng: Random, anchor: tuple[float, float], direction: float, length: float, petal: Color, heart: Color, branch: Color, count: int) -> None:
    h, w = img.shape[:2]
    twigs: list[tuple[float, float, float, float]] = []

    def grow(x: float, y: float, angle: float, size: float, depth: int, d: ImageDraw.ImageDraw) -> None:
        steps = max(3, int(size / 14))
        for _ in range(steps):
            nx = x + math.cos(angle) * 14
            ny = y + math.sin(angle) * 14
            d.line([x, y, nx, ny], fill=(*[int(c) for c in branch], 255), width=max(1, int(size / 16)))
            x, y = nx, ny
            angle += rng.uniform(-0.18, 0.18)

        twigs.append((x, y, angle, size))
        if depth < 3 and size > 40:
            for turn in (-1, 1):
                grow(x, y, angle + turn * rng.uniform(0.4, 0.8), size * rng.uniform(0.55, 0.72), depth + 1, d)
            if rng.random() < 0.6:
                grow(x, y, angle + rng.uniform(-0.2, 0.2), size * 0.8, depth + 1, d)

    def draw_branch(d: ImageDraw.ImageDraw) -> None:
        grow(anchor[0], anchor[1], direction, length, 0, d)

    _paint(img, draw_branch)

    def draw_flowers(d: ImageDraw.ImageDraw) -> None:
        spots = []
        for x, y, _a, size in twigs:
            for _ in range(int(2 + size / 22)):
                spots.append((x + rng.gauss(0, size * 0.28), y + rng.gauss(0, size * 0.28)))

        rng.shuffle(spots)
        for x, y in spots[:count]:
            r = rng.uniform(7, 14)
            base = rng.uniform(0, math.pi * 2)
            tone = rng.uniform(0.9, 1.04)
            col = (*[int(min(255, c * tone)) for c in petal], 245)
            for k in range(5):
                a = base + k * 2 * math.pi / 5
                px, py = x + math.cos(a) * r * 0.62, y + math.sin(a) * r * 0.62
                d.ellipse([px - r * 0.62, py - r * 0.62, px + r * 0.62, py + r * 0.62], fill=col)

            d.ellipse([x - r * 0.25, y - r * 0.25, x + r * 0.25, y + r * 0.25], fill=(*[int(c) for c in heart], 255))

    _paint(img, draw_flowers)


def _lanterns(img: np.ndarray, rng: Random, count: int, horizon: float) -> None:
    h, w = img.shape[:2]
    items = sorted(((rng.uniform(0.0, 1.0), rng.uniform(0, w), rng.uniform(0.02, 0.92) * h) for _ in range(count)))

    def draw(d: ImageDraw.ImageDraw) -> None:
        for near, x, y in items:
            s = 4 + near * 11
            body = (255, int(170 + 40 * near), int(70 + 40 * near))
            d.rounded_rectangle([x - s * 0.8, y - s, x + s * 0.8, y + s], radius=s * 0.45, fill=(*body, 235))
            d.rectangle([x - s * 0.8, y - s * 0.12, x + s * 0.8, y + s * 0.1], fill=(255, 235, 170, 255))

    _paint(img, draw, blur=0.8)
    _paint(img, draw, blur=9, additive=True)


def _rain(img: np.ndarray, rng: Random, count: int, wind: float, alpha: int, length: tuple[int, int] = (14, 34)) -> None:
    h, w = img.shape[:2]

    def draw(d: ImageDraw.ImageDraw) -> None:
        for _ in range(count):
            x, y, ln = rng.uniform(-40, w), rng.uniform(-30, h), rng.uniform(*length)
            d.line([x, y, x + ln * wind, y + ln], fill=(205, 220, 240, rng.randint(alpha // 2, alpha)), width=1)

    _paint(img, draw)


def _city(img: np.ndarray, rng: Random, base: float, tall: float, color: Color, windows: bool, glow: Color) -> None:
    h, w = img.shape[:2]
    lit: list[tuple[float, float, tuple[int, int, int]]] = []

    def draw(d: ImageDraw.ImageDraw) -> None:
        x = -10.0
        while x < w:
            bw = rng.uniform(26, 78)
            bh = rng.uniform(0.25, 1.0) ** 1.6 * tall * h + 18
            top = base * h - bh
            d.rectangle([x, top, x + bw, base * h + 4], fill=(*[int(c) for c in color], 255))
            if rng.random() < 0.25:
                d.rectangle([x + bw * 0.45, top - 16, x + bw * 0.55, top], fill=(*[int(c) for c in color], 255))
            if windows:
                for wy in np.arange(top + 8, base * h - 6, 11):
                    for wx in np.arange(x + 6, x + bw - 6, 10):
                        if rng.random() < 0.3:
                            lit.append((wx, wy, rng.choice([(255, 214, 130), (255, 190, 110), (170, 220, 255)])))
            x += bw + rng.uniform(-6, 5)

    _paint(img, draw)

    def draw_windows(d: ImageDraw.ImageDraw) -> None:
        for wx, wy, col in lit:
            d.rectangle([wx, wy, wx + 4, wy + 6], fill=(*col, 235))

    _paint(img, draw_windows)
    _paint(img, draw_windows, blur=5, additive=True)


def _bokeh(img: np.ndarray, rng: Random, count: int, colors: list[Color], radius: tuple[float, float], alpha: tuple[int, int], y_range: tuple[float, float] = (0.0, 1.0)) -> None:
    h, w = img.shape[:2]

    def draw(d: ImageDraw.ImageDraw) -> None:
        for _ in range(count):
            x, y, r = rng.uniform(0, w), rng.uniform(y_range[0], y_range[1]) * h, rng.uniform(*radius)
            c = rng.choice(colors)
            d.ellipse([x - r, y - r, x + r, y + r], fill=(*[int(v) for v in c], rng.randint(*alpha)))

    _paint(img, draw, blur=2.0)


def _rays(img: np.ndarray, cx: float, cy: float, color: Color, strength: float, rng: Random, count: int = 9) -> None:
    h, w = img.shape[:2]

    def draw(d: ImageDraw.ImageDraw) -> None:
        for _ in range(count):
            a = rng.uniform(0.2, math.pi - 0.2)
            spread = rng.uniform(0.03, 0.08)
            reach = max(w, h) * 1.4
            d.polygon([
                (cx, cy), (cx + math.cos(a - spread) * reach, cy + math.sin(a - spread) * reach),
                (cx + math.cos(a + spread) * reach, cy + math.sin(a + spread) * reach)
            ], fill=(*[int(c) for c in color], int(255 * strength * rng.uniform(0.4, 1.0))))

    _paint(img, draw, blur=14, additive=True)


def _aurora(img: np.ndarray, rng: Random, colors: list[Color], y0: float, y1: float) -> None:
    h, w = img.shape[:2]
    xs = np.arange(w, dtype=np.float32)
    yy = np.mgrid[0:h, 0:w][0].astype(np.float32)
    for k, color in enumerate(colors):
        phase = rng.uniform(0, 6.28)
        centre = (y0 + (y1 - y0) * (k + 0.5) / len(colors)) * h + np.sin(xs * 0.006 + phase) * 26 + np.sin(xs * 0.017 + phase * 2) * 9
        width = rng.uniform(34, 56)
        band = np.exp(-(((yy - centre[None, :]) / width) ** 2))
        curtain = 0.55 + 0.45 * np.sin(xs * 0.05 + phase * 3)
        img += band[..., None] * curtain[None, :, None] * np.asarray(color, np.float32) * 0.34


def _bloom(img: np.ndarray, threshold: float, amount: float) -> None:
    bright = np.clip(img - threshold, 0, None)
    layer = Image.fromarray(np.clip(bright, 0, 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(16))
    img += np.asarray(layer, np.float32) * amount


def _scene_rain(img, rng, nrng, w, h):
    img[:] = _vertical(w, h, [(0, (12, 16, 32)), (0.45, (34, 44, 70)), (0.75, (88, 100, 124))])
    _clouds(img, nrng, 0.0, 0.7, 0.75, (92, 104, 130), (14, 18, 34), light=(0.2, -1.0), opacity=0.85, cell=90)
    _city(img, Random(rng.random()), 0.72, 0.42, (14, 18, 32), True, (255, 190, 110))
    _city(img, Random(rng.random()), 0.8, 0.3, (8, 10, 20), True, (255, 190, 110))
    img[int(0.8 * h):] = _vertical(w, h - int(0.8 * h), [(0, (14, 18, 30)), (1, (6, 8, 16))])
    _reflect(img, 0.8, rng, (60, 80, 120), strength=0.9, ripple=2.0)
    _bokeh(img, rng, 14, [(255, 170, 90), (110, 190, 255), (255, 110, 150)], (8, 22), (40, 90), (0.55, 0.95))
    _rain(img, rng, 520, 0.18, 120)
    _bloom(img, 150, 0.7)


def _scene_mist(img, rng, nrng, w, h):
    img[:] = _vertical(w, h, [(0, (118, 128, 152)), (0.5, (170, 176, 194)), (0.78, (212, 212, 222))])
    _clouds(img, nrng, 0.0, 0.6, 0.65, (226, 228, 238), (104, 112, 136), light=(0.3, -1.0), opacity=0.9)
    haze = (214, 214, 224)
    _ridge(img, rng, h * 0.55, 60, 0.7, (136, 146, 172), haze, 0.55)
    _ridge(img, rng, h * 0.64, 52, 0.6, (102, 114, 142), haze, 0.4)
    _ridge(img, rng, h * 0.72, 40, 0.4, (70, 84, 112), haze, 0.22)
    _reflect(img, 0.8, rng, (110, 124, 150), strength=0.8)
    mist = _fbm(w, h, 80, 4, nrng, 3.0)
    _over(img, (216, 216, 226), _smooth(0.45, 0.8, mist) * 0.5 * _radial(w, h, w / 2, h * 0.78, h * 0.5, 0.6))
    _rain(img, rng, 150, 0.1, 70, (10, 22))


def _scene_twilight(img, rng, nrng, w, h):
    img[:] = _vertical(w, h, [(0, (16, 20, 58)), (0.45, (66, 58, 128)), (0.72, (170, 122, 164)), (0.8, (236, 168, 160))])
    _stars(img, rng, 140, 0.5, 0.9)
    mx = rng.choice((rng.uniform(0.12, 0.3), rng.uniform(0.7, 0.88))) * w
    _glow(img, mx, h * 0.2, 140, (150, 150, 230), 0.5)
    _disc(img, mx, h * 0.2, 24, (246, 244, 255), crescent=0.5)
    _clouds(img, nrng, 0.15, 0.7, 0.45, (232, 160, 176), (50, 44, 104), light=(0.0, 1.0), opacity=0.8)
    haze = (176, 130, 168)
    _ridge(img, rng, h * 0.62, 64, 0.6, (92, 76, 140), haze, 0.5)
    _ridge(img, rng, h * 0.7, 48, 0.5, (52, 44, 100), haze, 0.3)
    _ridge(img, rng, h * 0.78, 30, 0.3, (24, 22, 58), haze, 0.1)
    _reflect(img, 0.82, rng, (96, 84, 150), strength=0.7)
    _bokeh(img, rng, 18, [(255, 240, 170), (180, 230, 255)], (2, 5), (120, 220), (0.6, 0.98))
    _bloom(img, 170, 0.6)


def _scene_sunset(img, rng, nrng, w, h):
    img[:] = _vertical(w, h, [(0, (58, 50, 126)), (0.3, (170, 82, 138)), (0.55, (250, 128, 112)), (0.74, (255, 196, 124))])
    sx = rng.choice((rng.uniform(0.14, 0.32), rng.uniform(0.68, 0.86))) * w
    sy = h * 0.66
    _glow(img, sx, sy, 520, (255, 150, 80), 0.9, 1.8)
    _clouds(img, nrng, 0.1, 0.72, 0.55, (255, 188, 120), (112, 56, 124), light=(0.0, 1.0), opacity=0.85)
    _disc(img, sx, sy, 46, (255, 240, 196))
    _glow(img, sx, sy, 150, (255, 230, 170), 0.9)
    _rays(img, sx, sy, (255, 190, 120), 0.28, rng)
    haze = (255, 170, 120)
    _ridge(img, rng, h * 0.68, 56, 0.6, (156, 84, 128), haze, 0.45)
    _ridge(img, rng, h * 0.75, 44, 0.5, (96, 54, 110), haze, 0.25)
    _ridge(img, rng, h * 0.83, 26, 0.3, (40, 28, 70), haze, 0.08)
    _reflect(img, 0.86, rng, (230, 120, 100), strength=0.7)
    _bloom(img, 190, 0.7)


def _scene_sakura(img, rng, nrng, w, h):
    img[:] = _vertical(w, h, [(0, (96, 156, 232)), (0.5, (176, 208, 248)), (0.78, (255, 226, 236))])
    sx = rng.choice((rng.uniform(0.2, 0.4), rng.uniform(0.6, 0.8))) * w
    _glow(img, sx, h * 0.2, 420, (255, 244, 210), 0.7, 1.6)
    _clouds(img, nrng, 0.05, 0.62, 0.5, (255, 255, 255), (196, 208, 238), light=(0.3, -1.0), opacity=0.9)
    haze = (232, 224, 246)
    _ridge(img, rng, h * 0.56, 48, 0.8, (150, 168, 210), haze, 0.5, snow=True)
    _ridge(img, rng, h * 0.66, 44, 0.5, (118, 156, 170), haze, 0.35)
    _ridge(img, rng, h * 0.76, 30, 0.3, (88, 132, 120), haze, 0.18)
    _reflect(img, 0.84, rng, (170, 196, 236), strength=0.7)
    _rays(img, sx, h * 0.1, (255, 240, 200), 0.18, rng)
    flip = rng.random() < 0.5
    _blossoms(img, rng, (-10 if not flip else w + 10, h * 0.1), 0.25 if not flip else math.pi - 0.25, 330, (255, 190, 212), (214, 80, 120), (58, 38, 52), 150)
    _petals(img, rng, 90, (255, 198, 216), (4, 9), 0.0)
    _petals(img, rng, 14, (255, 214, 226), (14, 24), 3.0, (110, 170))
    _bloom(img, 200, 0.5)


def _scene_lantern(img, rng, nrng, w, h):
    img[:] = _vertical(w, h, [(0, (6, 8, 34)), (0.5, (30, 32, 100)), (0.78, (112, 82, 160))])
    _stars(img, rng, 260, 0.7, 1.0)
    mx = rng.choice((rng.uniform(0.14, 0.3), rng.uniform(0.7, 0.86))) * w
    my = h * 0.26
    _glow(img, mx, my, 360, (160, 170, 255), 0.55, 1.8)
    _disc(img, mx, my, 54, (250, 248, 255))
    _glow(img, mx, my, 120, (230, 235, 255), 0.7)
    _clouds(img, nrng, 0.1, 0.6, 0.35, (150, 150, 220), (20, 22, 70), light=(0.0, 1.0), opacity=0.5)
    sx, sy = rng.uniform(0.35, 0.65) * w, rng.uniform(0.06, 0.16) * h
    _paint(img, lambda d: d.line([sx, sy, sx + 120, sy + 36], fill=(255, 255, 255, 220), width=2), blur=0.6)
    haze = (120, 96, 168)
    _ridge(img, rng, h * 0.66, 58, 0.6, (46, 44, 104), haze, 0.4)
    _ridge(img, rng, h * 0.74, 40, 0.4, (22, 24, 64), haze, 0.2)
    _reflect(img, 0.8, rng, (50, 56, 130), strength=0.8)
    _lanterns(img, rng, 38, 0.8)
    _bokeh(img, rng, 28, [(255, 230, 150), (170, 255, 220)], (1.5, 4), (140, 240), (0.5, 0.98))
    _bloom(img, 170, 0.7)


def _scene_celestial(img, rng, nrng, w, h):
    img[:] = _vertical(w, h, [(0, (30, 16, 82)), (0.38, (112, 52, 150)), (0.62, (244, 128, 168)), (0.8, (255, 214, 150))])
    _stars(img, rng, 300, 0.6, 1.0, (255, 240, 220))
    _aurora(img, rng, [(60, 255, 190), (130, 140, 255), (255, 110, 200)], 0.08, 0.5)
    cx = rng.choice((rng.uniform(0.16, 0.3), rng.uniform(0.7, 0.84))) * w
    cy = h * 0.5
    _glow(img, cx, cy, 520, (255, 170, 110), 0.5, 1.8)
    _rays(img, cx, cy, (255, 220, 150), 0.16, rng, 14)
    _disc(img, cx, cy, 58, (255, 246, 214))
    _glow(img, cx, cy, 150, (255, 240, 190), 0.45)
    _clouds(img, nrng, 0.35, 0.8, 0.4, (255, 214, 170), (130, 66, 150), light=(0.0, 1.0), opacity=0.75)
    haze = (255, 190, 170)
    _ridge(img, rng, h * 0.7, 52, 0.6, (140, 86, 160), haze, 0.4)
    _ridge(img, rng, h * 0.78, 36, 0.4, (82, 52, 124), haze, 0.2)
    _reflect(img, 0.84, rng, (240, 170, 140), strength=0.8)
    _petals(img, rng, 70, (255, 224, 150), (3, 8), 0.0)
    _bokeh(img, rng, 40, [(255, 240, 180), (255, 190, 230)], (2, 6), (120, 230), (0.0, 1.0))
    _bloom(img, 190, 0.4)


_SCENES = (_scene_rain, _scene_mist, _scene_twilight, _scene_sunset, _scene_sakura, _scene_lantern, _scene_celestial)


def render_scene(width: int, height: int, tier: int, seed: int) -> Image.Image:
    rng, nrng = Random(seed), np.random.default_rng(seed & 0xFFFFFFFF)
    img = np.zeros((height, width, 3), np.float32)
    _SCENES[max(0, min(6, tier))](img, rng, nrng, width, height)
    yy, xx = np.mgrid[0:height, 0:width].astype(np.float32)
    vignette = 1 - 0.32 * (((xx / width - 0.5) * 1.6) ** 2 + ((yy / height - 0.5) * 1.3) ** 2)
    img *= np.clip(vignette, 0.5, 1.0)[..., None]
    img += nrng.normal(0, 1.6, (height, width, 1)).astype(np.float32)
    return Image.fromarray(np.clip(img, 0, 255).astype(np.uint8), "RGB")


async def _fetch_avatar(user: User) -> bytes | None:
    return await fetch_image_bytes(str(user.display_avatar.with_size(256).url), timeout=6)


def _sources(user: User) -> list[str | None]:
    return [user.display_name, user.global_name, user.name]


class ShipCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @app_commands.command(name="ship", description="See how well two people go together, and what their ship name would be")
    @allowed_contexts(guilds=True, dms=True, private_channels=True)
    @describe(
        user="Who to ship you with, or the first half of the pair if you name someone else too",
        other="The second half of the pair (leave out to ship the first person with yourself)"
    )
    async def ship(self, ctx: Interaction, user: User, other: User = None):
        first, second = (user, other) if other else (ctx.user, user)
        lang = await i18n.get_user_language(ctx.user.id)
        await ctx.response.defer()

        same = first.id == second.id
        percent = compatibility(first.id, second.id)
        level = tier_of(percent)
        name = ship_name(_sources(first), _sources(second), seeds=(first.id, second.id))
        heart = _HEARTS[level]

        verdicts = i18n.tr_list(lang, "ship.verdicts.self" if same else f"ship.verdicts.{_VERDICTS[level]}")
        embed = Embed(description=f"**{random.choice(verdicts)}**", color=_COLORS[level])
        content = "\n".join((
            i18n.tr(lang, "ship.name_line", heart=heart, name=escape_markdown(name)),
            i18n.tr(lang, "ship.percent_line", heart=heart, percent=percent)
        ))

        file = None
        try:
            avatars = await asyncio.gather(_fetch_avatar(first), _fetch_avatar(second))
            image = await asyncio.to_thread(
                render_card, percent, scene_seed(first.id, second.id), avatars[0], avatars[1],
                (first.display_name, second.display_name)
            )
            file = File(BytesIO(image), filename="ship.png")
            embed.set_image(url="attachment://ship.png")
        except Exception:
            print_exc()
            embed.set_footer(text=i18n.tr(lang, "ship.failed"))

        kwargs = { "file": file } if file else {}
        await ctx.followup.send(content, embed=embed, allowed_mentions=AllowedMentions.none(), **kwargs)


async def setup(bot: commands.Bot):
    await bot.add_cog(ShipCog(bot))