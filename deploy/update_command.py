from __future__ import annotations

import asyncio
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


async def _run(*args: str, cwd: Path = REPO_ROOT) -> tuple[int, str, str]:
    proc = await asyncio.create_subprocess_exec(
        *args, cwd=str(cwd),
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    out, err = await proc.communicate()
    return proc.returncode, out.decode(errors="ignore"), err.decode(errors="ignore")


async def check_for_updates(branch: str = "master") -> tuple[bool, str]:
    rc, _, err = await _run("git", "fetch", "origin", branch)
    if rc != 0:
        return False, f"git fetch failed:\n{err}"
    rc, out, _ = await _run("git", "rev-list", f"HEAD..origin/{branch}", "--count")
    behind = int(out.strip() or "0")
    return behind > 0, f"{behind} commit(s) behind origin/{branch}"


async def deploy(branch: str = "master") -> tuple[bool, str]:
    rc, _, err = await _run("git", "fetch", "origin", branch)
    if rc != 0:
        return False, f"❌ `git fetch` failed:\n```\n{err.strip()}\n```"

    rc, out, err = await _run("git", "reset", "--hard", f"origin/{branch}")
    if rc != 0:
        return False, f"❌ `git reset` failed:\n```\n{err.strip()}\n```"

    rc, head, _ = await _run("git", "rev-parse", "--short", "HEAD")
    return True, f"✅ Deployed `{head.strip()}` on `{branch}`.\n```\n{out.strip()[:1500]}\n```"


async def rollback(commit: str) -> tuple[bool, str]:
    rc, _, err = await _run("git", "reset", "--hard", commit)
    if rc != 0:
        return False, f"❌ Rollback failed:\n```\n{err.strip()}\n```"
    return True, f"✅ Rolled back to `{commit}`."


def respawn() -> None:
    subprocess.Popen([sys.executable, str(REPO_ROOT / "bot.py")])
    sys.exit(0)
