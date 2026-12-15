from __future__ import annotations

from io import BytesIO
from math import ceil

from PIL import Image, ImageSequence

SIZE = 128
MAX_BYTES = 256 * 1024
ALLOWED_PASSTHROUGH = { "PNG", "JPEG", "GIF" }


class ImageError(Exception):
    pass


def _png(img: Image.Image) -> bytes:
    buf = BytesIO()
    img.save(buf, "PNG", optimize=True)
    data = buf.getvalue()
    if len(data) > MAX_BYTES:
        raise ImageError(f"encoded PNG is {len(data) // 1024} KiB, over the 256 KiB emoji limit")
    return data


def _open(raw: bytes) -> Image.Image:
    try:
        img = Image.open(BytesIO(raw))
        img.load()
    except Exception as exc:
        raise ImageError(f"unreadable image: {exc}") from exc
    return img


def pixel_art_to_emoji(raw: bytes, size: int = SIZE, *, crop: bool = False) -> bytes:
    img = _open(raw).convert("RGBA")
    if crop and (box := img.getchannel("A").getbbox()):
        img = img.crop(box)
    w, h = img.size
    longest = max(w, h)
    target = (max(1, round(w * size / longest)), max(1, round(h * size / longest)))
    if longest >= size:
        scaled = img.resize(target, Image.Resampling.LANCZOS) if img.size != target else img
    else:
        k = ceil(size / longest)
        scaled = img.resize((w * k, h * k), Image.Resampling.NEAREST)
        if scaled.size != target:
            scaled = scaled.resize(target, Image.Resampling.LANCZOS)
    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    canvas.paste(scaled, ((size - scaled.width) // 2, (size - scaled.height) // 2))
    return _png(canvas)


def disk_to_emoji(raw: bytes, size: int = SIZE) -> tuple[bytes, bool]:
    img = _open(raw)
    animated = bool(getattr(img, "is_animated", False)) and img.n_frames > 1
    if animated:
        if img.format != "GIF":
            raise ImageError(f"animated {img.format} is not supported; use a GIF")
        if max(img.size) > size or len(raw) > MAX_BYTES:
            raise ImageError(f"animated GIF is {img.size[0]}x{img.size[1]}, {len(raw) // 1024} KiB; it must be at most {size}x{size} and 256 KiB")
        return raw, True
    if img.format in ALLOWED_PASSTHROUGH and max(img.size) <= size and len(raw) <= MAX_BYTES:
        return raw, False
    frame = next(ImageSequence.Iterator(img)).convert("RGBA")
    if max(frame.size) > size:
        frame.thumbnail((size, size), Image.Resampling.LANCZOS)
    return _png(frame), False
