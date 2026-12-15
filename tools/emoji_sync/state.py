from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path


def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def save_manifest(path: Path, emojis: dict[str, dict]) -> None:
    _write_json(path, { "generated_at": now(), "emojis": emojis })


def load_manifest(path: Path) -> dict[str, dict]:
    return json.loads(path.read_text(encoding="utf-8"))["emojis"]
