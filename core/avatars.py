from __future__ import annotations

import asyncio
import os
import re
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from discord import Asset

from config import DATA_DIR
from core.imaging import fetch_image_bytes

AVATAR_DIR = DATA_DIR / "avis"

_UNSAFE = re.compile(r"[^A-Za-z0-9._-]+")
_SIGNATURES = (b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff", b"GIF87a", b"GIF89a", b"RIFF")
_inflight: dict[Path, asyncio.Future[bytes | None]] = {}


def avatar_url(asset: Asset, size: int) -> str:
    return asset.replace(size=size, format="png").url


def cache_path(url: str, directory: Path = AVATAR_DIR) -> Path:
    parts = urlsplit(url)
    stem = _UNSAFE.sub("-", "-".join(p for p in parts.path.split("/") if p).rsplit(".", 1)[0]).strip("-")
    size = parse_qs(parts.query).get("size", ["default"])[0]
    return directory / f"{stem}-{_UNSAFE.sub('', size)}.png"


def _looks_like_image(data: bytes) -> bool:
    return data.startswith(_SIGNATURES)


def _write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        tmp.write_bytes(data)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


async def _download(url: str, path: Path, timeout: float) -> bytes | None:
    data = await fetch_image_bytes(url, timeout=timeout)
    if not data or not _looks_like_image(data):
        return None
    try:
        await asyncio.to_thread(_write_atomic, path, data)
    except OSError as exc:
        print(f"[avatars] couldn't cache {path.name}: {exc}")
    return data


async def _fetch(url: str, path: Path, timeout: float) -> bytes | None:
    pending = _inflight.get(path)
    if pending is None:
        pending = _inflight[path] = asyncio.ensure_future(_download(url, path, timeout))
        pending.add_done_callback(lambda _f: _inflight.pop(path, None))
    return await asyncio.shield(pending)


async def avatar_bytes(asset: Asset, size: int, *, timeout: float = 6, directory: Path = AVATAR_DIR) -> bytes | None:
    url = avatar_url(asset, size)
    path = cache_path(url, directory)
    try:
        return await asyncio.to_thread(path.read_bytes)
    except OSError:
        return await _fetch(url, path, timeout)


async def avatar_file(asset: Asset, size: int, *, timeout: float = 6, directory: Path = AVATAR_DIR) -> Path | None:
    url = avatar_url(asset, size)
    path = cache_path(url, directory)
    if path.exists():
        return path
    await _fetch(url, path, timeout)
    return path if path.exists() else None
