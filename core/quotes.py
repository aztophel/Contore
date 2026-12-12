from __future__ import annotations

import functools
import os
import re
from dataclasses import asdict, dataclass, field, fields, replace
from datetime import datetime
from io import BytesIO
from typing import Any

import numpy as np
from discord import PartialEmoji
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps

from core.imaging import get_http_session

THEMES = ("dark", "light", "transparent", "custom")


PALETTES: dict[str, tuple[str, tuple[str, str, str] | None]] = {
    "bw": ("Black/White (default)", None),
    "color": ("Original colors", None),
    "sunset": ("Sunset", ("#1d0b30", "#d4476a", "#ffc178")),
    "chroma": ("Chroma Glow", ("#0b0630", "#7b3df0", "#3ee7ff")),
    "forest": ("Forest", ("#04170a", "#2f8f3f", "#e8f5a0")),
    "crimson": ("Crimson Moon", ("#120000", "#9c1010", "#ffb09a")),
    "ocean": ("Ocean", ("#02101f", "#1763a6", "#bfeaff")),
    "rose": ("Rose Gold", ("#1c0d10", "#b76e79", "#ffe3d6")),
    "mint": ("Mint", ("#031a16", "#22b59a", "#dcfff5")),
    "ember": ("Ember", ("#140400", "#e0501a", "#ffe08a")),
    "violet": ("Ultraviolet", ("#0a0220", "#6a1fd0", "#f0b6ff")),
    "sepia": ("Sepia", ("#1c1208", "#8f6c42", "#f6e8cc")),
    "invert": ("Inverted", None)
}


FONT_LABELS = {
    "mplus": "M PLUS Rounded 1c (mplus)",
    "dela": "Dela Gothic One (dela)",
    "dot": "DotGothic16 (dot)",
    "pop": "Hachi Maru Pop (pop)",
    "rampart": "Rampart One (rampart)",
    "sans": "Sans Serif (sans)",
    "serif": "Serif (serif)",
    "mono": "Monospace (mono)"
}
FONTS = tuple(FONT_LABELS)

GOOGLE_FONTS: dict[str, tuple[str, ...]] = {
    "mplus": ("ofl/mplusrounded1c/MPLUSRounded1c-Regular.ttf", "ofl/mplusrounded1c/MPLUSRounded1c-Bold.ttf"),
    "dela": ("ofl/delagothicone/DelaGothicOne-Regular.ttf",),
    "dot": ("ofl/dotgothic16/DotGothic16-Regular.ttf",),
    "pop": ("ofl/hachimarupop/HachiMaruPop-Regular.ttf",),
    "rampart": ("ofl/rampartone/RampartOne-Regular.ttf",)
}
ALIGNS = ("left", "center", "right")
AVATAR_MODES = ("left", "right", "background", "none")
SIZES: dict[str, tuple[int, int]] = {
    "wide": (1200, 630),
    "square": (1000, 1000),
    "tall": (900, 1200),
    "banner": (1500, 500)
}

LIMITS = {
    "brightness": (0.3, 1.9),
    "contrast": (0.3, 2.0),
    "saturation": (0.0, 2.5),
    "blur": (0, 12),
    "scale": (0.5, 1.6),
    "fade": (0, 100)
}

EMOJI_IDS: dict[str, int] = {
    "wheel": 1581089526250471445,
    "trash": 1581089523796934656,
    "sun": 1581089521599258634,
    "save": 1581089519136936067,
    "pal_violet": 1581089516868083712,
    "pal_sunset": 1581089514200375407,
    "pal_sepia": 1581089512057212929,
    "pal_rose": 1581089509549015241,
    "pal_ocean": 1581089506444976178,
    "pal_mint": 1581089504062603284,
    "pal_invert": 1581089501089112265,
    "pal_forest": 1581089498781978664,
    "pal_ember": 1581089496731090984,
    "pal_crimson": 1581089494273228811,
    "pal_color": 1581089492096262174,
    "pal_chroma": 1581089488606859345,
    "pal_bw": 1581089485980962837,
    "cycle": 1581089482659332177,
    "bold": 1581089480302002246,
    "adjust": 1581089477886091264
}


def icon(name: str) -> PartialEmoji:
    return PartialEmoji(name=name, id=EMOJI_IDS[name])


_HEX = re.compile(r"^#?([0-9a-fA-F]{6})$")


_FONT_DIRS = [
    os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "fonts"),
    "/usr/share/fonts/truetype/dejavu", "/usr/share/fonts/truetype/liberation",
    "/usr/share/fonts/truetype/liberation2", "/usr/share/fonts/truetype/freefont",
    "/usr/share/fonts/truetype/noto", "/usr/share/fonts/dejavu", "/usr/share/fonts/liberation",
    "/usr/share/fonts/TTF", "/Library/Fonts", "C:\\Windows\\Fonts"
]

_FONT_FILES: dict[tuple[str, bool, bool], list[str]] = {
    ("serif", False, False): ["DejaVuSerif.ttf", "LiberationSerif-Regular.ttf", "FreeSerif.ttf", "NotoSerif-Regular.ttf", "georgia.ttf"],
    ("serif", True, False): ["DejaVuSerif-Bold.ttf", "LiberationSerif-Bold.ttf", "FreeSerifBold.ttf", "NotoSerif-Bold.ttf", "georgiab.ttf"],
    ("serif", False, True): ["DejaVuSerif-Italic.ttf", "LiberationSerif-Italic.ttf", "FreeSerifItalic.ttf", "NotoSerif-Italic.ttf", "georgiai.ttf"],
    ("serif", True, True): ["DejaVuSerif-BoldItalic.ttf", "LiberationSerif-BoldItalic.ttf", "FreeSerifBoldItalic.ttf", "NotoSerif-BoldItalic.ttf", "georgiaz.ttf"],
    ("sans", False, False): ["DejaVuSans.ttf", "LiberationSans-Regular.ttf", "FreeSans.ttf", "NotoSans-Regular.ttf", "arial.ttf"],
    ("sans", True, False): ["DejaVuSans-Bold.ttf", "LiberationSans-Bold.ttf", "FreeSansBold.ttf", "NotoSans-Bold.ttf", "arialbd.ttf"],
    ("sans", False, True): ["DejaVuSans-Oblique.ttf", "LiberationSans-Italic.ttf", "FreeSansOblique.ttf", "NotoSans-Italic.ttf", "ariali.ttf"],
    ("sans", True, True): ["DejaVuSans-BoldOblique.ttf", "LiberationSans-BoldItalic.ttf", "FreeSansBoldOblique.ttf", "NotoSans-BoldItalic.ttf", "arialbi.ttf"],
    ("mono", False, False): ["DejaVuSansMono.ttf", "LiberationMono-Regular.ttf", "FreeMono.ttf", "cour.ttf"],
    ("mono", True, False): ["DejaVuSansMono-Bold.ttf", "LiberationMono-Bold.ttf", "FreeMonoBold.ttf", "courbd.ttf"],
    ("mono", False, True): ["DejaVuSansMono-Oblique.ttf", "LiberationMono-Italic.ttf", "FreeMonoOblique.ttf", "couri.ttf"],
    ("mono", True, True): ["DejaVuSansMono-BoldOblique.ttf", "LiberationMono-BoldItalic.ttf", "FreeMonoBoldOblique.ttf", "courbi.ttf"]
}
for _k, _files in GOOGLE_FONTS.items():
    _reg = [os.path.basename(f) for f in _files if "Bold" not in f] or [os.path.basename(_files[0])]
    _bold = [os.path.basename(f) for f in _files if "Bold" in f] or _reg
    for _b in (False, True):
        for _i in (False, True):
            _FONT_FILES[(_k, _b, _i)] = list(_bold if _b else _reg)
_CJK_FILES = {
    False: ["NotoSansCJK-Regular.ttc", "wqy-zenhei.ttc", "DroidSansFallbackFull.ttf"],
    True: ["NotoSansCJK-Bold.ttc", "wqy-zenhei.ttc", "DroidSansFallbackFull.ttf"]
}
_CJK_DIRS = ["/usr/share/fonts/opentype/noto", "/usr/share/fonts/truetype/noto", "/usr/share/fonts/noto-cjk", "/usr/share/fonts/truetype/wqy", "/usr/share/fonts/truetype/droid"] + _FONT_DIRS
_CJK_RE = re.compile(r"[\u1100-\u11FF\u2E80-\u9FFF\uA960-\uA97F\uAC00-\uD7FF\uF900-\uFAFF\uFF00-\uFFEF]")
_HANGUL_RE = re.compile(r"[\u1100-\u11FF\uA960-\uA97F\uAC00-\uD7FF]")
_EMOJI_RE = re.compile(
    "[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\u2190-\u21FF\u2300-\u23FF\u25A0-\u25FF\u2900-\u297F"
    "\u3030\u303D\u3297\u3299\u00A9\u00AE\u2122\uFE0F\u200D\u20E3]|<a?:\\w+:\\d+>"
)


FONT_DIR = _FONT_DIRS[0]
RAW = "https://raw.githubusercontent.com/google/fonts/main/"


@dataclass
class QuoteData:
    text: str
    author: str
    handle: str = ""
    timestamp: datetime | None = None
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class _Block:
    quote_lines: list[str]
    quote_px: int
    attrib: list[tuple[str, int, str]]
    height: int


@dataclass
class QuoteStyle:
    theme: str = "dark"
    bg: str = "#000000"
    fg: str = ""
    palette: str = "bw"
    font: str = "mplus"
    bold: bool = False
    italic: bool = False
    align: str = "center"
    avatar: str = "left"
    fade: int = 70
    brightness: float = 1.0
    contrast: float = 1.0
    saturation: float = 1.0
    blur: int = 0
    scale: float = 1.0
    show_handle: bool = True
    show_time: bool = False
    size: str = "wide"
    watermark: bool = False

    def clamped(self) -> "QuoteStyle":
        s = replace(self)
        if s.theme not in THEMES:
            s.theme = "dark"
        if s.palette not in PALETTES:
            s.palette = "bw"
        if s.font not in FONTS:
            s.font = "mplus"
        if s.align not in ALIGNS:
            s.align = "left"
        if s.avatar not in AVATAR_MODES:
            s.avatar = "left"
        if s.size not in SIZES:
            s.size = "wide"
        for key, (lo, hi) in LIMITS.items():
            v = getattr(s, key)
            v = max(lo, min(hi, v))
            setattr(s, key, int(round(v)) if key in ("blur", "fade") else round(float(v), 2))
        if not _HEX.match(s.bg or ""):
            s.bg = "#000000"
        if s.fg and not _HEX.match(s.fg):
            s.fg = ""
        return s

    def to_json(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_json(cls, data: dict[str, Any] | None) -> "QuoteStyle":
        known = {f.name for f in fields(cls)}
        clean = {k: v for k, v in (data or {}).items() if k in known}
        try:
            return cls(**clean).clamped()
        except TypeError:
            return cls()


@functools.lru_cache(maxsize=64)
def _find(files: tuple[str, ...], dirs: tuple[str, ...]) -> str | None:
    for name in files:
        for d in dirs:
            path = os.path.join(d, name)
            if os.path.isfile(path):
                return path
    return None


class FontSet:
    def __init__(self, family: str, bold: bool, italic: bool):
        self.family = family
        self.bold = bold
        self.synthetic_italic = False
        display = family in GOOGLE_FONTS
        path = None if display else _find(tuple(_FONT_FILES[(family, bold, italic)]), tuple(_FONT_DIRS))
        if path is None and (display or italic):
            path = _find(tuple(_FONT_FILES[(family, bold, False)]), tuple(_FONT_DIRS))
            self.synthetic_italic = italic and path is not None
        if path is None:
            self.family = "sans"
            path = _find(tuple(_FONT_FILES[("sans", bold, italic)]), tuple(_FONT_DIRS))
            if path is None:
                path = _find(tuple(_FONT_FILES[("sans", bold, False)]), tuple(_FONT_DIRS))
                self.synthetic_italic = italic and path is not None
        self.path = path
        self._cjk = _find(tuple(_CJK_FILES[bold]), tuple(_CJK_DIRS))

    @functools.lru_cache(maxsize=256)
    def size(self, px: int, cjk: bool = False) -> Any:
        px = max(6, int(px))
        path = self._cjk if cjk and self._cjk else self.path
        if path:
            try:
                return ImageFont.truetype(path, px)
            except OSError:
                pass
        try:
            return ImageFont.load_default(px)
        except TypeError:
            return ImageFont.load_default()

    def for_text(self, text: str, px: int) -> Any:
        return self.size(px, self.needs_cjk(text))

    def needs_cjk(self, text: str) -> bool:
        if self.family in GOOGLE_FONTS:
            return bool(_HANGUL_RE.search(text))
        return bool(_CJK_RE.search(text))

    def italic_for(self, text: str) -> bool:

        return self.synthetic_italic and not self.needs_cjk(text) and not _CJK_RE.search(text)


def font_available(key: str) -> bool:
    if key not in GOOGLE_FONTS:
        return True
    return _find(tuple(_FONT_FILES[(key, False, False)]), tuple(_FONT_DIRS)) is not None


def refresh_fonts() -> None:
    _find.cache_clear()
    get_fontset.cache_clear()


@functools.lru_cache(maxsize=32)
def get_fontset(family: str, bold: bool, italic: bool) -> FontSet:
    return FontSet(family, bold, italic)


def _rgb(hex_color: str) -> tuple[int, int, int]:
    m = _HEX.match(hex_color)
    h = m.group(1) if m else "000000"
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _luma(c: tuple[int, int, int]) -> float:
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]


def palette(style: QuoteStyle) -> tuple[tuple[int, ...], tuple[int, int, int], tuple[int, int, int]]:
    if style.theme == "light":
        bg, fg = (255, 255, 255, 255), (16, 16, 16)
    elif style.theme == "transparent":
        bg, fg = (0, 0, 0, 0), (255, 255, 255)
    elif style.theme == "custom":
        c = _rgb(style.bg)
        bg = (*c, 255)
        fg = (16, 16, 16) if _luma(c) > 140 else (255, 255, 255)
    else:
        bg, fg = (0, 0, 0, 255), (255, 255, 255)
        stops = PALETTES[style.palette][1]
        if stops is not None:
            bg = (*_rgb(stops[0]), 255)
    if style.fg:
        fg = _rgb(style.fg)
    ref = bg[:3] if bg[3] else (0, 0, 0)
    t = 0.4
    muted = tuple(int(fg[i] * (1 - t) + ref[i] * t) for i in range(3))
    return bg, fg, muted


def _load_avatar(data: bytes | None) -> Image.Image | None:
    if not data:
        return None
    try:
        im = Image.open(BytesIO(data))
        im.seek(0)
        return im.convert("RGBA")
    except Exception:
        return None


def _placeholder_avatar(seed: str) -> Image.Image:
    h = sum(ord(c) for c in seed) % 360
    im = Image.new("RGBA", (512, 512))
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, 512, 512], fill=tuple(int(x * 255) for x in _hsv(h / 360, 0.45, 0.55)) + (255,))
    f = ImageFont.truetype(_find(tuple(_FONT_FILES[("sans", True, False)]), tuple(_FONT_DIRS)) or "", 280) \
        if _find(tuple(_FONT_FILES[("sans", True, False)]), tuple(_FONT_DIRS)) else ImageFont.load_default()
    ch = (seed.strip()[:1] or "?").upper()
    d.text((256, 256), ch, fill=(255, 255, 255, 230), font=f, anchor="mm")
    return im


def _hsv(h: float, s: float, v: float) -> tuple[float, float, float]:
    import colorsys
    return colorsys.hsv_to_rgb(h, s, v)


def _adjust_avatar(im: Image.Image, style: QuoteStyle) -> Image.Image:
    alpha = im.getchannel("A")
    rgb = im.convert("RGB")
    stops = PALETTES[style.palette][1]
    if style.palette == "bw":
        rgb = ImageOps.grayscale(rgb).convert("RGB")
    elif stops is not None:
        rgb = ImageOps.colorize(ImageOps.autocontrast(ImageOps.grayscale(rgb), cutoff=1),
                                black=stops[0], mid=stops[1], white=stops[2])
    elif style.palette == "invert":
        rgb = ImageOps.invert(rgb)
    if style.saturation != 1.0 and style.palette in ("color", "invert"):
        rgb = ImageEnhance.Color(rgb).enhance(style.saturation)
    if style.brightness != 1.0:
        rgb = ImageEnhance.Brightness(rgb).enhance(style.brightness)
    if style.contrast != 1.0:
        rgb = ImageEnhance.Contrast(rgb).enhance(style.contrast)
    if style.blur:
        rgb = rgb.filter(ImageFilter.GaussianBlur(style.blur))
    out = rgb.convert("RGBA")
    out.putalpha(alpha)
    return out


def _fade_mask(w: int, h: int, axis: str, toward_end: bool, fade_pct: int) -> Image.Image:
    length = w if axis == "x" else h
    span = max(1, int(length * fade_pct / 100))
    ramp = np.ones(length, dtype=np.float32)
    start = length - span if toward_end else 0
    t = np.linspace(0.0, 1.0, span, dtype=np.float32)
    t = t * t * (3 - 2 * t)
    if toward_end:
        ramp[start:] = 1.0 - t
    else:
        ramp[:span] = t
    if axis == "x":
        arr = np.broadcast_to(ramp[None, :], (h, w))
    else:
        arr = np.broadcast_to(ramp[:, None], (h, w))
    return Image.fromarray((arr * 255).astype(np.uint8), "L")


def _tlen(font, text: str) -> float:
    return font.getlength(text) if text else 0.0


def _wrap(text: str, fs: FontSet, px: int, max_w: float) -> list[str]:
    lines: list[str] = []
    for para in text.split("\n"):
        if not para.strip():
            lines.append("")
            continue
        font = fs.for_text(para, px)
        spaced = " " in para.strip()
        tokens = re.findall(r"\S+\s*", para) if spaced else list(para)
        cur = ""
        for tok in tokens:
            trial = cur + tok
            if _tlen(font, trial.rstrip()) <= max_w or not cur:
                cur = trial
                if _tlen(font, cur.rstrip()) > max_w:
                    chunk = ""
                    for ch in cur.rstrip():
                        if _tlen(font, chunk + ch) > max_w and chunk:
                            lines.append(chunk)
                            chunk = ch
                        else:
                            chunk += ch
                    cur = chunk
            else:
                lines.append(cur.rstrip())
                cur = tok
        if cur:
            lines.append(cur.rstrip())
    while lines and lines[-1] == "":
        lines.pop()
    return lines


def _line_height(px: int) -> int:
    return int(px * 1.28)


def _ellipsize(lines: list[str], fs: FontSet, px: int, max_w: float, max_lines: int) -> list[str]:
    if len(lines) <= max_lines:
        return lines
    lines = lines[:max_lines]
    last = lines[-1]
    font = fs.for_text(last, px)
    while last and _tlen(font, last + "…") > max_w:
        last = last[:-1]
    lines[-1] = last.rstrip() + "…"
    return lines


def _layout(data: QuoteData, style: QuoteStyle, fs: FontSet, max_w: int, max_h: int, base_cap: int) -> _Block:
    def attribution(q_px: int) -> list[tuple[str, int, str]]:
        a_px = max(16, int(q_px * 0.44))
        items = [(f"— {data.author}".strip(), a_px, "fg")]
        if style.show_handle and data.handle:
            items.append((f"@{data.handle}", max(13, int(a_px * 0.78)), "muted"))
        if style.show_time and data.timestamp:
            items.append((data.timestamp.strftime("%b %d, %Y").replace(" 0", " "), max(12, int(a_px * 0.7)), "muted"))
        return items

    def measure(q_px: int) -> tuple[list[str], list[tuple[str, int, str]], int]:
        lines = _wrap(data.text, fs, q_px, max_w)
        att = attribution(q_px)
        gap = int(q_px * 0.5)
        h = len(lines) * _line_height(q_px) + gap + sum(_line_height(px) for _t, px, _c in att)
        return lines, att, h

    cap = max(14, base_cap)
    lo, hi, best = 12, cap, None

    while lo <= hi:
        mid = (lo + hi) // 2
        lines, att, h = measure(mid)
        if h <= max_h:
            best = (mid, lines, att, h)
            lo = mid + 1
        else:
            hi = mid - 1
    if best is None:
        px = 12
        lines, att, h = measure(px)
        room = max(1, (max_h - (h - len(lines) * _line_height(px))) // _line_height(px))
        lines = _ellipsize(lines, fs, px, max_w, room)
        h = len(lines) * _line_height(px) + int(px * 0.5) + sum(_line_height(p) for _t, p, _c in att)
        return _Block(lines, px, att, h)
    px, lines, att, h = best
    return _Block(lines, px, att, h)


def _split_emoji(line: str) -> bool:
    return bool(_EMOJI_RE.search(line))


def _strip_emoji(line: str) -> str:
    out = re.sub(r"<a?:(\w+):\d+>", r":\1:", line)
    out = _EMOJI_RE.sub("", out)
    return re.sub(r"[ \t]{2,}", " ", out)


def _draw_lines(layer: Image.Image, lines: list[tuple[str, Any, tuple[int, int, int], int]], x0: int, x1: int, y: int, align: str, emoji: bool, shadow: bool) -> None:
    draw = ImageDraw.Draw(layer)
    pilmoji = None
    for text, font, colour, lh in lines:
        if text:
            has_emoji = _split_emoji(text)
            shown = text if (emoji and has_emoji) else _strip_emoji(text) if has_emoji else text
            w = _tlen(font, shown)
            if align == "center":
                x = x0 + (x1 - x0 - w) / 2
            elif align == "right":
                x = x1 - w
            else:
                x = x0
            x = int(x)
            if shadow:
                draw.text((x + 2, y + 2), shown, font=font, fill=(0, 0, 0, 170))
            if emoji and has_emoji:
                try:
                    from pilmoji import Pilmoji
                    with Pilmoji(layer) as p:
                        p.text((x, y), shown, colour, font)
                except Exception:
                    draw.text((x, y), _strip_emoji(text), font=font, fill=(*colour, 255))
            else:
                draw.text((x, y), shown, font=font, fill=(*colour, 255))
        y += lh


def render_quote(data: QuoteData, style: QuoteStyle | None = None, avatar: bytes | None = None, *, emoji: bool = True) -> bytes:
    style = (style or QuoteStyle()).clamped()
    W, H = SIZES[style.size]
    bg, fg, muted = palette(style)
    transparent = style.theme == "transparent"
    canvas = Image.new("RGBA", (W, H), bg)

    horizontal = W >= H * 1.15
    pad = int(min(W, H) * 0.07)
    mode = style.avatar
    if mode in ("left", "right") and not horizontal:
        mode = "top" if mode == "left" else "bottom"

    av = None
    if mode != "none":
        av = _load_avatar(avatar) or _placeholder_avatar(data.author)
        av = _adjust_avatar(av, style)

    tx0, tx1, ty0, ty1 = pad, W - pad, pad, H - pad
    overlap = 0
    if av is not None:
        if mode in ("left", "right"):
            aw, ah = H, H
            portrait = ImageOps.fit(av, (aw, ah), method=Image.Resampling.BICUBIC, centering=(0.5, 0.38))
            fade = style.fade
            mask = _fade_mask(aw, ah, "x", toward_end=(mode == "left"), fade_pct=fade)
            portrait.putalpha(Image.fromarray(
                (np.asarray(portrait.getchannel("A"), dtype=np.float32) * np.asarray(mask, dtype=np.float32) / 255).astype(np.uint8), "L"))
            px = 0 if mode == "left" else W - aw
            canvas.alpha_composite(portrait, (px, 0)) if not transparent else canvas.paste(portrait, (px, 0), portrait)
            overlap = int(aw * 0.18 * fade / 100)
            if mode == "left":
                tx0, tx1 = aw - overlap + int(pad * 0.4), W - pad
            else:
                tx0, tx1 = pad, W - aw + overlap - int(pad * 0.4)
        elif mode in ("top", "bottom"):
            ah = min(H // 2 + int(H * 0.05), W)
            portrait = ImageOps.fit(av, (W, ah), method=Image.Resampling.BICUBIC, centering=(0.5, 0.35))
            mask = _fade_mask(W, ah, "y", toward_end=(mode == "top"), fade_pct=style.fade)
            portrait.putalpha(Image.fromarray(
                (np.asarray(portrait.getchannel("A"), dtype=np.float32) * np.asarray(mask, dtype=np.float32) / 255).astype(np.uint8), "L"))
            py = 0 if mode == "top" else H - ah
            canvas.alpha_composite(portrait, (0, py)) if not transparent else canvas.paste(portrait, (0, py), portrait)
            overlap = int(ah * 0.12 * style.fade / 100)
            if mode == "top":
                ty0, ty1 = ah - overlap, H - pad
            else:
                ty0, ty1 = pad, H - ah + overlap
        else:
            portrait = ImageOps.fit(av, (W, H), method=Image.Resampling.BICUBIC, centering=(0.5, 0.4))
            portrait.putalpha(Image.fromarray(
                (np.asarray(portrait.getchannel("A"), dtype=np.float32) * 0.38).astype(np.uint8), "L"))
            canvas.alpha_composite(portrait) if not transparent else canvas.paste(portrait, (0, 0), portrait)

    fs = get_fontset(style.font, style.bold, style.italic)
    max_w, max_h = max(60, tx1 - tx0), max(60, ty1 - ty0)
    base_cap = int(min(W, H) * 0.115 * style.scale)
    block = _layout(data, style, fs, max_w, max_h, base_cap)

    rows: list[tuple[str, Any, tuple[int, int, int], int]] = []
    lh = _line_height(block.quote_px)
    for line in block.quote_lines:
        rows.append((line, fs.for_text(line, block.quote_px), fg, lh))
    rows.append(("", fs.size(block.quote_px), fg, int(block.quote_px * 0.5)))
    att_fs = get_fontset(style.font, style.bold, False)
    for text, px, which in block.attrib:
        rows.append((text, att_fs.for_text(text, px), fg if which == "fg" else muted, _line_height(px)))

    y = ty0 + max(0, (max_h - block.height) // 2)
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    q_rows = rows[:len(block.quote_lines)]
    rest = rows[len(block.quote_lines):]
    synthetic = fs.italic_for(data.text)
    _draw_lines(layer, q_rows, tx0, tx1, y, style.align, emoji, shadow=transparent)
    if synthetic:
        k = 0.2
        cy = y + len(q_rows) * lh / 2
        layer = layer.transform((W, H), Image.Transform.AFFINE, (1, -k, k * cy, 0, 1, 0), Image.Resampling.BICUBIC)
    y2 = y + sum(r[3] for r in q_rows)
    _draw_lines(layer, rest, tx0, tx1, y2, style.align, emoji, shadow=transparent)
    canvas.alpha_composite(layer)

    if style.watermark:
        wm_font = get_fontset("sans", False, False).size(max(12, int(H * 0.028)))
        ImageDraw.Draw(canvas).text((W - pad // 2, H - pad // 3), "Contore", font=wm_font, fill=(*muted, 200), anchor="rd")

    out = BytesIO()
    (canvas if transparent else canvas.convert("RGB")).save(out, "PNG", compress_level=1)
    return out.getvalue()


async def ensure_fonts() -> int:
    os.makedirs(FONT_DIR, exist_ok=True)
    got = 0
    session = await get_http_session()
    for files in GOOGLE_FONTS.values():
        for rel in files:
            dest = os.path.join(FONT_DIR, os.path.basename(rel))
            if os.path.isfile(dest) and os.path.getsize(dest) > 10_000:
                continue
            try:
                async with session.get(RAW + rel, timeout=60) as resp:
                    if resp.status != 200:
                        print(f"[quote] font {rel}: HTTP {resp.status}")
                        continue
                    data = await resp.read()
            except Exception as exc:
                print(f"[quote] could not download {rel}: {exc!r}")
                continue
            tmp = dest + ".part"
            with open(tmp, "wb") as fh:
                fh.write(data)
            os.replace(tmp, dest)
            got += 1
    if got:
        refresh_fonts()
        print(f"[quote] downloaded {got} font file(s)")
    return got

