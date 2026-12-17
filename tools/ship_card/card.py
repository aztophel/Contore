from __future__ import annotations

import colorsys
import hashlib
import math
import os
from pathlib import Path
from random import Random

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter

from core.imaging import get_font

from .heart import GOLD, draw_heart
from .scene import render_scene

WIDTH, HEIGHT = 1100, 400
TIER_STARTS = (0, 15, 35, 55, 75, 90, 100)
MAX_PERCENT = 100

CARD_DIR = Path(__file__).resolve().parents[2] / "data" / "shipping"


def tier_of(percent: int) -> int:
    return sum(percent >= start for start in TIER_STARTS) - 1


def card_seed(percent: int) -> int:
    return int.from_bytes(hashlib.sha256(f"contore/ship/card:{percent}".encode()).digest()[:8], "big")


def card_path(percent: int, directory: Path = CARD_DIR) -> Path:
    return directory / f"{_checked(percent)}.png"


def _checked(percent: int) -> int:
    if not isinstance(percent, int) or isinstance(percent, bool) or not 0 <= percent <= MAX_PERCENT:
        raise ValueError(f"ship percent must be an integer from 0 to {MAX_PERCENT}, got {percent!r}")
    return percent


def rainbow(w: int, h: int, shift: float = 0.0) -> Image.Image:
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    hue = ((xx + yy * 0.6) / (w + h * 0.6) + shift) % 1.0
    rgb = np.stack([np.vectorize(lambda v: colorsys.hsv_to_rgb(v, 0.55, 1.0)[k])(hue[::8, ::8]) for k in range(3)], axis=-1)
    small = Image.fromarray((rgb * 255).astype(np.uint8), "RGB")
    return small.resize((w, h), Image.BICUBIC)


def _round_mask(size: tuple[int, int], radius: int) -> Image.Image:
    big = Image.new("L", (size[0] * 3, size[1] * 3), 0)
    ImageDraw.Draw(big).rounded_rectangle([0, 0, big.width - 1, big.height - 1], radius=radius * 3, fill=255)
    return big.resize(size, Image.LANCZOS)


def render_base_card(percent: int, seed: int | None = None) -> Image.Image:
    _checked(percent)
    seed = card_seed(percent) if seed is None else seed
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
    edge_color = GOLD + (210,) if tier == 5 else (255, 255, 255, 80)
    if tier == 6:
        edge.paste(rainbow(size[0], size[1], 0.0).convert("RGBA"), (0, 0))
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

    heart = draw_heart(percent, tier, seed)
    card.paste(heart, (WIDTH // 2 - heart.width // 2, cy - heart.height // 2 + (16 if tier == 6 else 4)), heart)

    text = f"{percent}%"
    font = get_font("bold", 58 if percent >= 100 else 72)
    ImageDraw.Draw(card).text((WIDTH // 2, cy + (22 if tier == 6 else 10)), text, font=font, fill=(255, 255, 255, 255), anchor="mm", stroke_width=4, stroke_fill=(48, 8, 34, 235))
    return card.convert("RGB")


def write_card(percent: int, directory: Path = CARD_DIR) -> Path:
    path = card_path(percent, directory)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        render_base_card(percent).save(tmp, "PNG", optimize=True, compress_level=9)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
    return path


def ensure_card(percent: int, directory: Path = CARD_DIR) -> Path:
    path = card_path(percent, directory)
    return path if path.exists() else write_card(percent, directory)


def load_card(percent: int, directory: Path = CARD_DIR) -> Image.Image:
    with Image.open(ensure_card(percent, directory)) as im:
        return im.convert("RGBA")
