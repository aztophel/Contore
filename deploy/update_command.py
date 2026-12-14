from __future__ import annotations

import asyncio
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from tempfile import mkdtemp

from core import i18n

REPO_ROOT = Path(__file__).resolve().parents[1]
LOG_DIR = REPO_ROOT / "logs"

READY_ENV = "DEPLOY_READY_FILE"
READY_TIMEOUT = 180.0
STABLE_SECONDS = 5.0
PIP_TIMEOUT = 900.0

PRESERVED_DIRS = ("data/pokemon", "data/avis")

_BRANCH_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]*$")
_COMMIT_RE = re.compile(r"^[0-9a-fA-F]{4,40}$")

_lock = asyncio.Lock()


@dataclass
class DeployOutcome:
    ok: bool
    summary: str
    error_log: str = ""
    restart: bool = False


async def _run(*args: str, cwd: Path | None = None, timeout: float | None = 120) -> tuple[int, str, str]:
    proc = await asyncio.create_subprocess_exec(
        *args, cwd=str(cwd or REPO_ROOT),
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
    )
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        return 124, "", f"`{args[0]}` timed out after {timeout:.0f}s"
    return proc.returncode, out.decode(errors="replace"), err.decode(errors="replace")


async def _git(*args: str) -> tuple[int, str, str]:
    return await _run("git", *args)


def _stash_preserved(stash: Path) -> None:
    for rel in PRESERVED_DIRS:
        source = REPO_ROOT / rel
        if source.is_dir():
            shutil.copytree(source, stash / rel)


def _unstash_preserved(stash: Path) -> None:
    for rel in PRESERVED_DIRS:
        saved = stash / rel
        if saved.is_dir():
            shutil.copytree(saved, REPO_ROOT / rel, dirs_exist_ok=True)


async def _reset_hard(ref: str) -> tuple[int, str, str]:
    stash = Path(mkdtemp(prefix="contore-preserve-"))
    try:
        await asyncio.to_thread(_stash_preserved, stash)
    except OSError as exc:
        shutil.rmtree(stash, ignore_errors=True)
        return 1, "", f"could not back up {', '.join(PRESERVED_DIRS)}, so nothing was reset: {exc}"

    result = await _git("reset", "--hard", ref)
    try:
        await asyncio.to_thread(_unstash_preserved, stash)
    except OSError as exc:
        return 1, "", f"reset ran, but restoring the preserved folders failed; a copy is in {stash}: {exc}"
    shutil.rmtree(stash, ignore_errors=True)
    return result


async def check_for_updates(branch: str = "master", *, lang: str = i18n.DEFAULT_LANGUAGE) -> tuple[bool, str]:
    if not _BRANCH_RE.match(branch):
        return False, i18n.tr(lang, "deploy.check.invalid_branch", branch=branch)
    rc, _, err = await _git("fetch", "origin", branch)
    if rc != 0:
        return False, i18n.tr(lang, "deploy.check.fetch_failed", error=err)
    rc, out, _ = await _git("rev-list", f"HEAD..origin/{branch}", "--count")
    behind = int(out.strip() or "0")
    if behind == 0:
        return False, i18n.tr(lang, "deploy.check.up_to_date", branch=branch)
    key = "deploy.check.behind.one" if behind == 1 else "deploy.check.behind.other"
    return True, i18n.tr(lang, key, count=behind, branch=branch)


async def _short(ref: str) -> str:
    _, out, _ = await _git("rev-parse", "--short", ref)
    return out.strip() or ref


async def _requirements_changed(old: str, new: str) -> bool:
    rc, out, _ = await _git("diff", "--name-only", old, new, "--", "requirements.txt")
    return rc == 0 and bool(out.strip())


async def _install_requirements() -> tuple[bool, str]:
    rc, out, err = await _run(
        sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "-r", "requirements.txt",
        timeout=PIP_TIMEOUT)
    return rc == 0, (out + ("\n" + err if err.strip() else "")).strip()


def _read_text(path: Path, limit: int = 2_000_000) -> str:
    try:
        data = path.read_bytes()
    except OSError:
        return ""
    return data[-limit:].decode(errors="replace").strip()


def _stop(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()


async def _start_and_verify(lang: str = i18n.DEFAULT_LANGUAGE) -> tuple[bool, str]:
    LOG_DIR.mkdir(exist_ok=True)
    workdir = Path(mkdtemp(prefix="contore-deploy-"))
    ready = workdir / "ready"
    log_path = LOG_DIR / f"bot-{time.strftime('%Y%m%d-%H%M%S', time.gmtime())}.log"
    env = {**os.environ, READY_ENV: str(ready), "PYTHONUNBUFFERED": "1"}
    with open(log_path, "ab") as log_file:
        proc = subprocess.Popen(
            [sys.executable, str(REPO_ROOT / "bot.py")], cwd=str(REPO_ROOT), env=env,
            stdin=subprocess.DEVNULL, stdout=log_file, stderr=subprocess.STDOUT, start_new_session=True)

    reason = ""
    deadline = time.monotonic() + READY_TIMEOUT
    while time.monotonic() < deadline:
        if ready.exists():
            await asyncio.sleep(STABLE_SECONDS)
            if proc.poll() is None:
                return True, ""
            reason = i18n.tr(lang, "deploy.start.exited_after_ready", code=proc.returncode, seconds=STABLE_SECONDS)
            break
        if proc.poll() is not None:
            reason = i18n.tr(lang, "deploy.start.exited_early", code=proc.returncode)
            break
        await asyncio.sleep(0.5)
    else:
        reason = i18n.tr(lang, "deploy.start.timed_out", seconds=READY_TIMEOUT)
        await asyncio.to_thread(_stop, proc)

    output = _read_text(log_path)
    return False, f"{reason}\n\n{output or i18n.tr(lang, 'deploy.start.no_output')}"


async def _restore(previous: str, target: str, lang: str = i18n.DEFAULT_LANGUAGE) -> str:
    rc, _, err = await _reset_hard(previous)
    if rc != 0:
        return i18n.tr(lang, "deploy.restore.failed", previous=previous, error=err.strip()[:1200])
    note = ""
    if await _requirements_changed(target, previous):
        ok, out = await _install_requirements()
        note = " " + (i18n.tr(lang, "deploy.restore.dependencies_restored") if ok
                      else i18n.tr(lang, "deploy.restore.dependencies_failed", error=out[-1200:]))
    return i18n.tr(lang, "deploy.restore.done", commit=await _short(previous)) + note


async def _describe_changes(previous: str, target: str, lang: str = i18n.DEFAULT_LANGUAGE) -> str:
    rc, log, _ = await _git("log", "--no-decorate", "--oneline", "-n", "10", f"{previous}..{target}")
    _, stat, _ = await _git("diff", "--shortstat", previous, target)
    lines = log.strip().splitlines()
    text = "\n".join(lines)
    _, total, _ = await _git("rev-list", "--count", f"{previous}..{target}")
    extra = int(total.strip() or "0") - len(lines)
    if extra > 0:
        text += "\n" + i18n.tr(lang, "deploy.apply.more_commits", count=extra)
    return (text + ("\n" + stat.strip() if stat.strip() else "")).strip()


async def _apply(
    target: str, label: str, *, auto_rollback: bool, force: bool = False, lang: str = i18n.DEFAULT_LANGUAGE
) -> DeployOutcome:
    rc, head, err = await _git("rev-parse", "HEAD")
    if rc != 0:
        return DeployOutcome(False, i18n.tr(lang, "deploy.apply.no_head"), err)
    previous = head.strip()
    target = target.strip()

    if previous == target and not force:
        return DeployOutcome(True, i18n.tr(lang, "deploy.apply.up_to_date", commit=await _short(previous), label=label))

    _, dirty, _ = await _git("status", "--porcelain", "--untracked-files=no")
    preserved = tuple(f"{rel}/" for rel in PRESERVED_DIRS)
    discarded = [line[3:] for line in dirty.splitlines() if line.strip() and not line[3:].startswith(preserved)]

    changes = await _describe_changes(previous, target, lang) if previous != target else ""
    rc, _, err = await _reset_hard(target)
    if rc != 0:
        return DeployOutcome(False, i18n.tr(lang, "deploy.apply.reset_failed", label=label), err)

    short_prev, short_new = await _short(previous), await _short(target)
    header = (
        f"`{short_prev}` → " + i18n.tr(lang, "deploy.apply.on", commit=short_new, label=label) if previous != target
        else i18n.tr(lang, "deploy.apply.restarted", commit=short_new, label=label)
    )
    if discarded:
        shown = ", ".join(f"`{p}`" for p in discarded[:5])
        if len(discarded) > 5:
            shown += " " + i18n.tr(lang, "deploy.apply.and_more", count=len(discarded) - 5)
        header += "\n" + i18n.tr(lang, "deploy.apply.discarded", files=shown)

    failure_title = ""
    failure_log = ""
    if previous != target and await _requirements_changed(previous, target):
        ok, out = await _install_requirements()
        if not ok:
            failure_title, failure_log = i18n.tr(lang, "deploy.apply.install_failed"), out
    if not failure_title:
        healthy, output = await _start_and_verify(lang)
        if healthy:
            body = i18n.tr(lang, "deploy.apply.deployed", header=header)
            if changes:
                body += f"\n```\n{changes[:900]}\n```"
            return DeployOutcome(True, body, restart=True)
        failure_title, failure_log = i18n.tr(lang, "deploy.apply.start_failed"), output

    if not auto_rollback:
        return DeployOutcome(False, i18n.tr(lang, "deploy.apply.failed_no_rollback", title=failure_title, header=header), failure_log)
    restored = await _restore(previous, target, lang)
    return DeployOutcome(
        False,
        i18n.tr(lang, "deploy.apply.failed_rolled_back", title=failure_title, header=header, restored=restored),
        failure_log)


async def deploy(branch: str = "master", force: bool = False, *, lang: str = i18n.DEFAULT_LANGUAGE) -> DeployOutcome:
    """Fetch, fast-forward to origin/<branch>, start the new version and roll back automatically if it fails to run."""
    if not _BRANCH_RE.match(branch):
        return DeployOutcome(False, i18n.tr(lang, "deploy.pull.invalid_branch", branch=branch))
    if _lock.locked():
        return DeployOutcome(False, i18n.tr(lang, "deploy.busy"))
    async with _lock:
        rc, _, err = await _git("fetch", "origin", branch)
        if rc != 0:
            return DeployOutcome(False, i18n.tr(lang, "deploy.pull.fetch_failed"), err)
        rc, sha, err = await _git("rev-parse", "--verify", f"origin/{branch}^{{commit}}")
        if rc != 0:
            return DeployOutcome(False, i18n.tr(lang, "deploy.pull.missing_branch", branch=branch), err)
        return await _apply(sha, f"`{branch}`", auto_rollback=True, force=force, lang=lang)


async def rollback(commit: str, *, lang: str = i18n.DEFAULT_LANGUAGE) -> DeployOutcome:
    if not _COMMIT_RE.match(commit):
        return DeployOutcome(False, i18n.tr(lang, "deploy.rollback.invalid_commit"))
    if _lock.locked():
        return DeployOutcome(False, i18n.tr(lang, "deploy.busy"))
    async with _lock:
        rc, sha, err = await _git("rev-parse", "--verify", f"{commit}^{{commit}}")
        if rc != 0:
            return DeployOutcome(False, i18n.tr(lang, "deploy.rollback.unknown_commit", commit=commit), err)
        return await _apply(
            sha, i18n.tr(lang, "deploy.rollback.label"), auto_rollback=False, force=True, lang=lang)
