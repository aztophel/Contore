from __future__ import annotations

import math
from random import Random

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter

GOLD = (255, 211, 112)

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


def draw_heart(percent: int, tier: int, seed: int) -> Image.Image:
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

    ring = (150, 158, 178, 235) if tier == 0 else ((255, 255, 255, 240) if tier < 5 else GOLD + (255,))
    d.line(pts + pts[:1], fill=ring, width=(5 if tier < 5 else 7) * s, joint="curve")
    if tier >= 4:
        d.line(_scaled(pts, cx * s, cy * s, 0.9) + _scaled(pts, cx * s, cy * s, 0.9)[:1], fill=(255, 220, 232, 190) if tier == 4 else (255, 247, 214, 230), width=2 * s, joint="curve")

    if tier >= 5:
        for i in range(0, len(pts), 9):
            x, y = pts[i]
            r = (5.2 if i % 18 == 0 else 3.4) * s
            d.ellipse([x - r, y - r, x + r, y + r], fill=GOLD + (255,) if i % 18 else (255, 246, 214, 255), outline=(190, 120, 40, 255), width=max(1, s // 2))

    if tier >= 4:
        for _ in range((7, 12, 18)[tier - 4]):
            a = rng.uniform(0, 2 * math.pi)
            r = rng.uniform(1.0, 1.45)
            x, y = cx * s + math.cos(a) * 126 * s * r, cy * s - 8 * s + math.sin(a) * 104 * s * r
            _star(d, x, y, rng.uniform(5, 14) * s, (255, 250, 226, 235) if rng.random() < 0.6 else GOLD + (235,))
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
