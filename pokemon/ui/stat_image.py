# TODO: this does not need to be its own file (should go in core.imaging)
from __future__ import annotations

from functools import lru_cache
from io import BytesIO

from discord import File
from PIL import Image, ImageDraw, ImageFont

from pokemon.dex.natures import NATURE_MODS
from pokemon.dex.stat_keys import STAT_KEYS

_FONTS = {
    "bold": [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"
    ],
    "reg": [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"
    ]
}
_LABELS = { "hp": "HP", "attack": "Atk", "defense": "Def", "special-attack": "SpA", "special-defense": "SpD", "speed": "Spe" }
_MAX_STAT = 255
_GRADIENT = [
    (0.00, (226, 70, 70)), (0.18, (240, 140, 50)), (0.33, (244, 204, 60)), (0.47, (166, 216, 72)),
    (0.65, (62, 196, 112)), (0.82, (60, 184, 224)), (1.00, (158, 112, 242)),
]
_PANEL, _TRACK = (30, 31, 36, 255), (52, 54, 62, 255)
_BOOST, _HINDER, _TEXT, _DIM = (110, 220, 130), (240, 104, 104), (236, 238, 242), (150, 154, 166)


@lru_cache(maxsize=16)
def _font(style: str, size: int):
    for path in _FONTS[style]:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return ImageFont.load_default()


def stat_color(position: float) -> tuple[int, int, int]:
    position = max(0.0, min(1.0, position))
    for (p0, c0), (p1, c1) in zip(_GRADIENT, _GRADIENT[1:]):
        if position <= p1:
            t = (position - p0) / (p1 - p0)
            return tuple(round(a + (b - a) * t) for a, b in zip(c0, c1))
    return _GRADIENT[-1][1]


def _label_color(stat: str, nature: str | None) -> tuple[int, int, int]:
    if nature == "Perfect":
        return _BOOST
    if nature == "Wretch":
        return _HINDER
    mods = NATURE_MODS.get(nature) if nature else None
    if mods and stat in mods:
        return _BOOST if mods[0] == stat else _HINDER
    return _TEXT


def render_base_stats(base_stats: dict, bst: int, nature: str | None = None, filename: str = "base_stats.png") -> File:
    s = 2
    width, row, pad, label_w, value_w = 560 * s, 32 * s, 16 * s, 58 * s, 52 * s
    header = 34 * s
    height = header + row * len(STAT_KEYS) + pad
    img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle([0, 0, width - 1, height - 1], radius=14 * s, fill=_PANEL)

    f_head, f_label, f_val = _font("bold", 15 * s), _font("bold", 14 * s), _font("bold", 14 * s)
    draw.text((pad, 10 * s), "Base Stats", font=f_head, fill=_TEXT)
    total = f"BST {bst:,}"
    draw.text((width - pad - draw.textlength(total, font=f_head), 10 * s), total, font=f_head, fill=stat_color(bst / (_MAX_STAT * 6) * 1.6))

    bar_x0, bar_x1 = pad + label_w + value_w, width - pad
    bar_w, bar_h = bar_x1 - bar_x0, 14 * s
    for i, key in enumerate(STAT_KEYS):
        y = header + i * row
        value = base_stats.get(key, 0)
        mid = y + row // 2
        draw.text((pad, mid), _LABELS[key], font=f_label, fill=_label_color(key, nature), anchor="lm")
        draw.text((pad + label_w + value_w - 10 * s, mid), str(value), font=f_val, fill=_TEXT, anchor="rm")

        track = [bar_x0, mid - bar_h // 2, bar_x1, mid + bar_h // 2]
        draw.rounded_rectangle(track, radius=bar_h // 2, fill=_TRACK)
        fill_w = max(bar_h, round(bar_w * min(value, _MAX_STAT) / _MAX_STAT)) if value > 0 else 0
        if fill_w:
            strip = Image.new("RGBA", (fill_w, bar_h), (0, 0, 0, 0))
            sd = ImageDraw.Draw(strip)
            for x in range(fill_w):
                sd.line([(x, 0), (x, bar_h)], fill=stat_color(x / bar_w) + (255,))
            mask = Image.new("L", (fill_w, bar_h), 0)
            ImageDraw.Draw(mask).rounded_rectangle([0, 0, fill_w - 1, bar_h - 1], radius=bar_h // 2, fill=255)
            img.paste(strip, (bar_x0, mid - bar_h // 2), mask)

    img = img.resize((width // s, height // s), Image.LANCZOS)
    buf = BytesIO()
    img.save(buf, "PNG")
    buf.seek(0)
    return File(buf, filename=filename)
