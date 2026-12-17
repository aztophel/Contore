from __future__ import annotations

import math
from random import Random

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

Color = tuple[float, float, float]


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

