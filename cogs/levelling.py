from __future__ import annotations

import logging
import asyncio
import gzip
import random
import re
import time
from datetime import datetime
from fractions import Fraction
from functools import partial
from io import BytesIO
from typing import Union
from weakref import WeakValueDictionary

from aiohttp import ClientSession, ClientTimeout
from discord import AllowedMentions, Attachment, Embed, File, Guild, HTTPException, Interaction, Member, Message, Object, RawReactionActionEvent, Role, TextStyle, Thread, User, app_commands, ui
from discord.abc import GuildChannel, Messageable
from discord.app_commands import Group, allowed_contexts, describe, guild_only
from discord.ext import commands, tasks
from PIL import Image, ImageDraw

from config import ARCANE_MIGRATION_TOKEN

import core.db as db
from core.choices import ChoiceSet
from core.db import _LVL_XP_CFG_DEFAULT
from core.discord_utils import ALL, ALL_INSTALLS, GUILD, GUILD_INSTALL
from core import i18n
from core.imaging import MEDAL_COLORS, draw_text, fetch_image_bytes, get_font, get_font_for, gradient_ring, gradient_rounded_bar, gradient_rounded_border, lerp, lerp_color, lerp_color_wrap, parse_accent_colors
from core.levelling_import import MAX_FILE_BYTES, ExportRow, ImportFileError, ImportRow, Resolved, Unresolved, build_csv, parse_import, resolve_rows
from core.levelling_math import (
    MAX_TABLE_LEVELS, MAX_TOTAL_XP, FormulaError, LevelFormula, LevelMathError, LevelOutOfRange, TotalTooLarge,
    parse_formula, parse_whole_number, quantize_xp, resolve_formula, validate_formula
)
from core.scheduling import spawn_task

log = logging.getLogger(__name__)

ADD_REMOVE = ChoiceSet(("add", "remove"))
XP_LIST = ChoiceSet(("blacklisted_channels", "whitelisted_channels", "blacklisted_roles"))
MULTIPLIER_TYPE = ChoiceSet(("global", "channel", "role", "time"))
IMPORT_MODE = ChoiceSet(("keep", "rescale"))

ARCANE_FORMULA = "level * 100 + 75"

_manager = app_commands.checks.has_permissions(manage_guild=True)
_user_locks: WeakValueDictionary = WeakValueDictionary()

_msg_cd: dict = {}
_react_cd: dict = {}

VOICE_TRACKING: dict[int, dict[int, datetime]] = {}

_bot: commands.Bot | None = None


def _fit_text(draw: ImageDraw.ImageDraw, text: str, font, max_width: float, ellipsis: str = "...") -> str:
    if draw.textlength(text, font=font) <= max_width:
        return text
    low, high = 0, len(text)
    while low < high:
        mid = (low + high + 1) // 2
        if draw.textlength(text[:mid].rstrip() + ellipsis, font=font) <= max_width:
            low = mid
        else:
            high = mid - 1
    return text[:low].rstrip() + ellipsis


def reward_roles_for_level(rewards: list[dict], level: int) -> set[int]:
    roles: set[int] = set()
    best_in_group: dict[str, list[dict]] = {}
    for reward in rewards:
        if reward["level"] > level:
            continue
        group = reward.get("exclusive_group")
        if group:
            current = best_in_group.setdefault(group, [reward])
            if reward["level"] > current[0]["level"]:
                best_in_group[group] = [reward]
            elif reward["level"] == current[0]["level"] and reward is not current[0]:
                current.append(reward)
        elif reward["keep"] or reward["level"] == level:
            roles.add(reward["role_id"])
    for winners in best_in_group.values():
        roles.update(reward["role_id"] for reward in winners)
    return roles


def _render_rank_card_sync(
    avatar_bytes: bytes | None, bg_bytes: bytes | None,
    display_name: str, level: int, rank: int | None,
    xp_in: int, xp_need: int, total_xp: int,
    accent_colors: list[tuple[int, int, int]], T: dict[str, str] | None = None
) -> File:
    T = T or {}
    W, H = 900, 260
    img = Image.new("RGBA", (W, H))
    draw = ImageDraw.Draw(img)

    bg_loaded = False
    if bg_bytes:
        try:
            raw = Image.open(BytesIO(bg_bytes)).convert("RGBA")
            rr, tr = raw.width / raw.height, W / H
            if rr > tr:
                nw = int(tr * raw.height)
                cx = (raw.width - nw) // 2
                raw = raw.crop((cx, 0, cx + nw, raw.height))
            else:
                nh = int(raw.width / tr)
                cy = (raw.height - nh) // 2
                raw = raw.crop((0, cy, raw.width, cy + nh))
            img = raw.resize((W, H))
            img = Image.alpha_composite(img, Image.new("RGBA", (W, H), (17, 18, 20, 170)))
            draw = ImageDraw.Draw(img, "RGBA")
            bg_loaded = True
        except Exception:
            bg_loaded = False
    if not bg_loaded:
        draw.rectangle([0, 0, W, H], fill=(22, 23, 26, 255))

    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(overlay).rounded_rectangle([20, 20, W - 20, H - 20], radius=16, fill=(30, 31, 34, 140))
    img = Image.alpha_composite(img, overlay)
    draw = ImageDraw.Draw(img, "RGBA")
    gradient_rounded_border(img, 20, 20, W - 20, H - 20, accent_colors, radius=16, width=2, alpha=220)

    AV = 130
    ax, ay = 45, (H - AV) // 2
    if avatar_bytes:
        try:
            av = Image.open(BytesIO(avatar_bytes)).convert("RGBA").resize((AV, AV))
            mask = Image.new("L", (AV, AV), 0)
            ImageDraw.Draw(mask).ellipse([0, 0, AV, AV], fill=255)
            av.putalpha(mask)
            img.paste(av, (ax, ay), av)
        except Exception:
            draw.ellipse([ax, ay, ax + AV, ay + AV], fill=(43, 45, 49, 255))
    else:
        draw.ellipse([ax, ay, ax + AV, ay + AV], fill=(43, 45, 49, 255))
    gradient_ring(img, ax + AV // 2, ay + AV // 2, AV // 2 + 5, 4, accent_colors)

    f_lg, f_md, f_sm = get_font("bold", 32), get_font("bold", 20), get_font("reg", 15)
    tx = ax + AV + 30
    name_str = _fit_text(draw, display_name, f_lg, W - tx - 45)
    draw_text(img, (tx, 50), name_str, f_lg, (255, 255, 255), draw)

    col = lerp_color_wrap(accent_colors, 0.5)
    stats = [
        (tx, T.get("RANK", "RANK"), f"#{rank:,}" if rank is not None else T.get("N/A", "N/A"), MEDAL_COLORS.get(rank, (255, 255, 255))),
        (tx + 140, T.get("LEVEL", "LEVEL"), f"{level:,}", (*col, 255)),
        (tx + 290, T.get("TOTAL XP", "TOTAL XP"), f"{int(total_xp):,}", (230, 233, 239))
    ]
    for sx, label, val, c in stats:
        draw.text((sx, 112), label, fill=(148, 155, 164), font=get_font_for("reg", 15, label))
        draw.text((sx, 127), val, fill=c, font=f_md)

    bx, by, bw, bh = tx, 172, W - tx - 45, 16
    pct = min(xp_in / xp_need, 1.0) if xp_need else 1.0
    draw.rounded_rectangle([bx, by, bx + bw, by + bh], radius=8, fill=(43, 45, 49, 255))
    fw = int(bw * pct)
    if fw > 4:
        draw.rounded_rectangle([bx, by, bx + fw, by + bh], radius=8, fill=(*col, 255))
    draw.text((bx + 2, by + bh + 5), f"{int(xp_in):,} / {int(xp_need):,} {T.get('XP', 'XP')}  ·  {pct*100:.1f}%", fill=(148, 155, 164), font=get_font_for("reg", 15, T.get("XP", "XP")))

    buf = BytesIO()
    img.convert("RGB").save(buf, "PNG")
    buf.seek(0)
    return File(buf, filename="rankcard.png")


# TODO: remove these dictionaries & _card_text
_RANK_TEXT = { "RANK": "levelling.card.rank", "LEVEL": "levelling.card.level", "TOTAL XP": "levelling.card.total_xp", "N/A": "levelling.card.na", "XP": "levelling.card.xp" }
_LEVELUP_TEXT = { "LEVEL UP!": "levelling.card.level_up", "LEVEL DOWN!": "levelling.card.level_down" }
_BOARD_SUBTITLE = { "Server Activity Leaderboard": "levelling.card.leaderboard" }
_BOARD_TEXT = { "LEVEL": "levelling.card.level" }


def _card_text(lang: str, labels: dict[str, str], upper: bool = True) -> dict[str, str]:
    out: dict[str, str] = {}
    for label, key in labels.items():
        text = i18n.tr(lang, key)
        out[label] = text.upper() if upper and label != "XP" else text
    return out


async def _generate_rank_card(member: User, level: int, rank: int, xp_in: int, xp_need: int, total_xp: int, lang: str = "en"):
    g_profile = await db.db_get_user_profile(member.id)
    accent_colors = parse_accent_colors(g_profile.get("custom_color"))
    bg_url = g_profile.get("custom_bg", "https://alfuwu.github.io/Images/contore-bg2.png")

    avatar_bytes, bg_bytes = await asyncio.gather(
        fetch_image_bytes(str(member.display_avatar.with_size(256).url), timeout=4),
        fetch_image_bytes(bg_url, timeout=5) if bg_url else asyncio.sleep(0, result=None)
    )

    T = _card_text(lang, _RANK_TEXT)
    return await asyncio.to_thread(
        _render_rank_card_sync, avatar_bytes, bg_bytes,
        member.display_name, level, rank, xp_in, xp_need, total_xp, accent_colors, T
    )


def _render_levelup_card_sync(
    avatar_bytes: bytes | None, bg_bytes: bytes | None,
    old_level: int, new_level: int, accent_colors: list[tuple[int, int, int]], T: dict[str, str] | None = None
) -> File:
    T = T or {}
    W, H = 512, 128
    img = Image.new("RGBA", (W, H))
    draw = ImageDraw.Draw(img, "RGBA")

    bg_loaded = False
    if bg_bytes:
        try:
            raw = Image.open(BytesIO(bg_bytes)).convert("RGBA")
            rr, tr = raw.width / raw.height, W / H
            if rr > tr:
                nw = int(tr * raw.height)
                cx = (raw.width - nw) // 2
                raw = raw.crop((cx, 0, cx + nw, raw.height))
            else:
                nh = int(raw.width / tr)
                cy = (raw.height - nh) // 2
                raw = raw.crop((0, cy, raw.width, cy + nh))
            img = raw.resize((W, H))
            img = Image.alpha_composite(img, Image.new("RGBA", (W, H), (17, 18, 20, 170)))
            draw = ImageDraw.Draw(img, "RGBA")
            bg_loaded = True
        except Exception:
            bg_loaded = False
    if not bg_loaded:
        draw.rectangle([0, 0, W, H], fill=(22, 23, 26, 255))

    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(overlay).rounded_rectangle([20, 20, W - 20, H - 20], radius=16, fill=(30, 31, 34, 140))
    img = Image.alpha_composite(img, overlay)
    draw = ImageDraw.Draw(img, "RGBA")
    gradient_rounded_border(img, 15, 15, W - 15, H - 15, accent_colors, radius=16, width=2, alpha=220)

    AV = 96
    ax, ay = 24, (H - AV) // 2
    if avatar_bytes:
        try:
            av = Image.open(BytesIO(avatar_bytes)).convert("RGBA").resize((AV, AV))
            mask = Image.new("L", (AV, AV), 0)
            ImageDraw.Draw(mask).ellipse([0, 0, AV, AV], fill=255)
            av.putalpha(mask)
            img.paste(av, (ax, ay), av)
        except Exception:
            draw.ellipse([ax, ay, ax + AV, ay + AV], fill=(43, 45, 49, 255))
    else:
        draw.ellipse([ax, ay, ax + AV, ay + AV], fill=(43, 45, 49, 255))
    gradient_ring(img, ax + AV // 2, ay + AV // 2, AV // 2 + 4, 3, accent_colors)

    f_head, f_sub = get_font("bold", 26), get_font("reg", 18)
    tx = ax + AV + 18
    head = T.get("LEVEL UP!", "LEVEL UP!") if new_level > old_level else T.get("LEVEL DOWN!", "LEVEL DOWN!")
    draw_text(img, (tx, 25), head, get_font_for("bold", 26, head), (*lerp_color(accent_colors, 0.3), 255), draw)
    draw_text(img, (tx, 62), f"{old_level:,}  ·  {new_level:,}", f_sub, (200, 200, 200), draw)
    gradient_rounded_bar(img, tx, 92, W - 25, 98, accent_colors, radius=3)

    buf = BytesIO()
    img.convert("RGB").save(buf, "PNG")
    buf.seek(0)
    return File(buf, filename="levelup.png")


async def _generate_levelup_card(member: User, old_level: int, new_level: int, lang: str = "en"):
    g_profile = await db.db_get_user_profile(member.id)
    accent_colors = parse_accent_colors(g_profile.get("custom_color"))
    bg_url = g_profile.get("custom_bg", "https://aztophel.github.io/Images/contore-bg2.png")

    avatar_bytes, bg_bytes = await asyncio.gather(
        fetch_image_bytes(str(member.display_avatar.with_size(128).url), timeout=5),
        fetch_image_bytes(bg_url, timeout=5) if bg_url else asyncio.sleep(0, result=None)
    )

    T = _card_text(lang, _LEVELUP_TEXT)
    return await asyncio.to_thread(
        _render_levelup_card_sync, avatar_bytes, bg_bytes, old_level, new_level, accent_colors, T)


async def _generate_leaderboard_card(guild: Guild, ranked_entries: list[tuple[int, dict]], lang: str = "en"):
    avatar_urls = []
    for uid, _ in ranked_entries:
        member = guild.get_member(uid)
        avatar_urls.append(str(member.display_avatar.with_size(64).url) if member else None)

    avatar_bytes_list = await asyncio.gather(
        *(fetch_image_bytes(u, timeout=3) if u else asyncio.sleep(0, result=None) for u in avatar_urls)
    )

    names = [(guild.get_member(uid).display_name if guild.get_member(uid) else f"User {uid}") for uid, _ in ranked_entries]

    needs = [ud.get("need") or 0 for _, ud in ranked_entries]

    T = _card_text(lang, _BOARD_SUBTITLE, upper=False)
    T.update(_card_text(lang, _BOARD_TEXT))
    return await asyncio.to_thread(_render_leaderboard_card_sync, guild.name, ranked_entries, names, avatar_bytes_list, needs, T)


def _render_leaderboard_card_sync(
    guild_name: str, ranked_entries: list[tuple[int, dict]], names: list[str],
    avatar_bytes_list: list[bytes | None], needs: list[int], T: dict[str, str] | None = None
) -> File:
    T = T or {}
    row_h, header_h = 72, 107
    W = 820
    H = header_h + len(ranked_entries) * row_h + 20
    img = Image.new("RGBA", (W, H), (17, 18, 20, 255))
    draw = ImageDraw.Draw(img)
    f_head, f_sub, f_row = get_font("bold", 35), get_font("reg", 20), get_font("bold", 25)

    draw_text(img, (35, 25), guild_name.upper(), f_head, (255, 255, 255), draw)
    sub = T.get("Server Activity Leaderboard", "Server Activity Leaderboard")
    draw.text((37, 69), sub, fill=(148, 155, 164), font=get_font_for("reg", 20, sub))
    draw.line([(35, 95), (W - 35, 95)], fill=(43, 45, 49, 255), width=2)


    for idx, ((uid, udata), name, av_bytes) in enumerate(zip(ranked_entries, names, avatar_bytes_list)):
        rank = idx + 1
        y = header_h + idx * row_h
        row_fill = (35, 36, 39, 255) if rank % 2 == 0 else (43, 45, 49, 120)
        draw.rounded_rectangle([25, y, W - 25, y + row_h - 8], radius=8, fill=row_fill)

        pc = MEDAL_COLORS.get(rank, (148, 155, 164))
        rs = f"#{rank}"
        rw = draw.textlength(rs, font=f_row)
        draw.text((62 - rw // 2, y + 18), rs, fill=pc, font=f_row)

        av_x, av_y, av_sz = 100, y + 10, 44
        if av_bytes:
            try:
                av_img = Image.open(BytesIO(av_bytes)).convert("RGBA").resize((av_sz, av_sz))
                av_mask = Image.new("L", (av_sz, av_sz), 0)
                ImageDraw.Draw(av_mask).ellipse([0, 0, av_sz, av_sz], fill=255)
                av_img.putalpha(av_mask)
                img.paste(av_img, (av_x, av_y), av_img)
            except Exception:
                draw.ellipse([av_x, av_y, av_x + av_sz, av_y + av_sz], fill=(88, 101, 242, 255))
        else:
            draw.ellipse([av_x, av_y, av_x + av_sz, av_y + av_sz], fill=(88, 101, 242, 255))

        disp = name
        while draw.textlength(disp, font=f_row) > 450 and len(disp) > 1:
            disp = disp[:-1]
        if disp != name:
            disp += "..."
        draw_text(img, (160, y + 18), disp, f_row, (255, 255, 255), draw)

        lv = udata.get("level", 0)
        lv_word = T.get("LEVEL")
        lv_str = f"{lv_word} {lv:,}" if lv_word else f"LV. {lv:,}"
        lv_font = get_font_for("bold", 25, lv_str)
        lw = draw.textlength(lv_str, font=lv_font)
        draw.text((W - 55 - lw, y + 18), lv_str, fill=(255, 215, 0), font=lv_font)

        xp = udata.get("xp", 0)
        req_xp = needs[idx]
        pct = min(xp / req_xp, 1.0) if req_xp else 0
        draw.line([(160, y + 55), (W - 55, y + 55)], fill=(128, 128, 128), width=4)
        fill_end = int(lerp(160, W - 55, pct))
        if fill_end > 160:
            draw.line([(160, y + 55), (fill_end, y + 55)], fill=(216, 180, 30), width=4)

    buf = BytesIO()
    img.convert("RGB").save(buf, "PNG")
    buf.seek(0)
    return File(buf, filename="leaderboard.png")


def _lock_for(gid: int, uid: int) -> asyncio.Lock:
    key = (gid, uid)
    lock = _user_locks.get(key)
    if lock is None:
        lock = _user_locks[key] = asyncio.Lock()
    return lock


def _ratio(value) -> Fraction:
    try:
        return Fraction(str(value))
    except (ValueError, ZeroDivisionError):
        return Fraction(value)


def _formula_of(cfg: dict) -> LevelFormula:
    return resolve_formula(cfg["xp_config"].get("level_formula"))


async def _compute(formula: LevelFormula, fn, *args):
    if formula.instant:
        return fn(*args)
    return await asyncio.to_thread(fn, *args)


def _derive_all(formula: LevelFormula, totals: list[int]) -> list[tuple[int, int, int | None]]:
    return [formula.progress(t) for t in totals]


async def get_level_user(gid: int, uid: int) -> dict:
    cfg = await db.db_get_levelling_config(gid)
    formula = _formula_of(cfg)
    ud = dict(await db.db_get_level_user(gid, uid))
    level, xp, need = await _compute(formula, formula.progress, ud["total_xp"])
    ud.update(level=level, xp=xp, need=need)
    return ud


async def award_xp(gid: int, uid: int, xp_amount, channel: Messageable = None, member: Member = None, reason: str = "message") -> bool:
    cfg = await db.db_get_levelling_config(gid)
    if not cfg["enabled"]:
        return False

    delta = quantize_xp(xp_amount)
    if delta == 0:
        return False
    formula = _formula_of(cfg)

    async with _lock_for(gid, uid):
        ud = await db.db_get_level_user(gid, uid)
        old_total = ud["total_xp"]
        new_total = max(0, old_total + delta)
        if new_total > MAX_TOTAL_XP:
            raise TotalTooLarge
        if new_total == old_total:
            return False
        old_level = await _compute(formula, formula.level_for, old_total)
        new_level, new_xp = await _compute(formula, formula.position, new_total)
        await db.db_update_level_user(gid, uid, new_xp, new_level, new_total)

    levelled_up = new_level != old_level
    if levelled_up:
        spawn_task(_handle_level_up(gid, uid, new_level, old_level, channel, member))
        if new_level > old_level:
            spawn_task(_update_first_place_role(gid))
            _bot.dispatch("achievement_check", gid, uid, channel)
    return levelled_up


async def _handle_level_up(gid: int, uid: int, new_level: int, old_level: int, channel: Messageable, member: Member):
    cfg = await db.db_get_levelling_config(gid)
    guild = _bot.get_guild(gid)
    roles_gained = []

    if guild and member:
        for reward in cfg["roles"]["rewards"]:
            role = guild.get_role(reward["role_id"])
            if not role:
                continue

            if old_level < reward["level"] <= new_level:
                try:
                    await member.add_roles(role)
                    roles_gained.append(role)
                except Exception:
                    pass

                exc = reward.get("exclusive_group")
                if exc:
                    for other in cfg["roles"]["rewards"]:
                        if other["role_id"] == reward["role_id"]:
                            continue

                        if other.get("exclusive_group") == exc and other["level"] < reward["level"]:
                            or2 = guild.get_role(other["role_id"])
                            if or2 and or2 in member.roles:
                                try:
                                    await member.remove_roles(or2)
                                except Exception:
                                    pass
            elif (not reward.get("keep", True) and reward["level"] != new_level
                  and not reward.get("exclusive_group")):
                if role in member.roles:
                    try:
                        await member.remove_roles(role)
                    except Exception:
                        pass

    if not cfg["levelup"]["enabled"]:
        return

    ud = await get_level_user(gid, uid)

    rg_mentions = " ".join(r.mention for r in roles_gained) if roles_gained else ""
    rg_names = ", ".join(r.name for r in roles_gained) if roles_gained else await i18n.t_guild(gid, "levelling.roles_none")

    text = cfg["levelup"]["message"]
    text = text.replace("${user_mention}", member.mention if member else f"<@{uid}>")
    text = text.replace("${user_display}", member.display_name if member else str(uid))
    text = text.replace("${level}", f"{new_level:,}")
    text = text.replace("${old_level}", f"{old_level:,}")
    text = text.replace("${xp}", f"{ud.get('xp', 0):,}")
    text = text.replace("${total_xp}", f"{ud.get('total_xp', 0):,}")
    text = text.replace("${needed_xp}", f"{ud['need'] or 0:,}")
    text = text.replace("${roles_gained}", rg_mentions)
    text = text.replace("${roles_gained_names}", rg_names)
    text = re.sub(
        r"\$\{earned:(.*)\}",
        lambda m: "\n".join(
            m.group(1).replace("${name}", role.name).replace("${mention}", role.mention)
            for role in roles_gained
        ) if roles_gained else "",
        text,
        flags=re.DOTALL
    )
    text = re.sub(r"(?<!\\)\\n", "\n", text)

    card = None
    if cfg["levelup"]["image"] and member:
        try:
            card = await _generate_levelup_card(member, old_level, new_level, await i18n.get_user_language(member.id))
        except Exception as e:
            print(f"[Levelling] levelup card error: {e}")

    target = None
    if cfg["levelup"]["dm"] and member:
        try:
            target = await member.create_dm()
        except Exception:
            pass
    elif cfg["levelup"]["channel"] and guild:
        target = guild.get_channel_or_thread(cfg["levelup"]["channel"])
    else:
        target = channel

    if target:
        try:
            kwargs = {}
            if card:
                kwargs["file"] = card
            await target.send(text, allowed_mentions=AllowedMentions(users=[Object(uid)], roles=False), **kwargs)
        except Exception as e:
            print(f"[Levelling] level-up send error: {e}")


async def restore_reward_roles(member: Member) -> list[Role]:
    gid = member.guild.id
    cfg = await db.db_get_levelling_config(gid)
    if not cfg["enabled"] or not cfg["roles"]["rewards"]:
        return []
    ud = await get_level_user(gid, member.id)
    if not ud["total_xp"]:
        return []

    wanted = reward_roles_for_level(cfg["roles"]["rewards"], ud["level"])
    missing = [role for role_id in wanted if (role := member.guild.get_role(role_id)) is not None and role not in member.roles]
    if not missing:
        return []
    try:
        await member.add_roles(*missing, reason=await i18n.t_guild(gid, "levelling.audit.rejoin_roles"))
    except HTTPException:
        log.warning("could not restore level reward roles for %s in %s", member.id, gid, exc_info=True)
        return []
    return missing


async def _update_first_place_role(gid: int):
    await db.db_ensure_levelling(gid)
    cfg = await db.db_get_levelling_config(gid)
    fp = cfg["roles"].get("first_place")

    if not fp:
        return
    guild = _bot.get_guild(gid)
    if not guild:
        return
    role = guild.get_role(fp)
    if not role:
        return
    top = await db.db_get_top_level_user(gid)
    if not top:
        return

    top_uid = top[0]
    for m in list(role.members):
        if m.id != top_uid:
            try:
                await m.remove_roles(role)
            except Exception:
                pass

    tm = guild.get_member(top_uid)
    if tm and role not in tm.roles:
        try:
            await tm.add_roles(role)
        except Exception:
            pass

async def process_message_xp(message: Message):
    if not message.guild:
        return

    gid, uid = message.guild.id, message.author.id
    await db.db_ensure_levelling(gid)
    cfg = await db.db_get_levelling_config(gid)
    if not cfg["enabled"]:
        return

    if message.author.bot and not cfg["xp_config"]["allow_bots"]:
        return

    if message.webhook_id is not None and not cfg["xp_config"].get("allow_webhooks", False):
        return

    mc = cfg["xp_config"]["message"]
    if not mc["enabled"]:
        return

    for pfx in mc["no_xp_prefixes"]:
        if message.content.startswith(pfx):
            return

    if len(message.content) < mc["min_length"]:
        return

    key = (gid, uid)
    now = time.monotonic()

    if now - _msg_cd.get(key, 0) < mc["cooldown"]:
        return

    _msg_cd[key] = now

    cid = message.channel.id
    parent_id = getattr(message.channel, "parent_id", None)
    eff_id = parent_id or cid

    if eff_id in mc["blacklisted_channels"] or cid in mc["blacklisted_channels"]:
        return

    if mc["whitelisted_channels"] and cid not in mc["whitelisted_channels"] and eff_id not in mc["whitelisted_channels"]:
        return

    member = message.author
    if isinstance(member, Member) and any(r.id in mc["blacklisted_roles"] for r in member.roles):
        return

    min_xp = mc.get("min_xp", 15)
    max_xp = mc.get("max_xp", 40)
    lo, hi = sorted((int(min_xp), int(max_xp)))
    xp = Fraction(random.randint(lo, hi))

    effort = mc.get("effort_xp", {"enabled": True, "bonus_percent": 10, "min_words": 25})
    if effort.get("enabled", True):
        wc = len(message.content.split())
        if wc >= effort.get("min_words", 25):
            xp *= 1 + _ratio(effort.get("bonus_percent", 10)) / 100

    mult = Fraction(1)
    for m2 in mc["multipliers"]:
        mt = m2.get("type")
        if mt == "global":
            mult *= _ratio(m2["multiplier"])
        elif mt == "channel" and cid == m2.get("id"):
            mult *= _ratio(m2["multiplier"])
        elif mt == "role" and isinstance(member, Member):
            if any(r.id == m2.get("id") for r in member.roles):
                mult *= _ratio(m2["multiplier"])
        elif mt == "time":
            tnow = datetime.now().strftime("%H:%M")
            if m2.get("start", "00:00") <= tnow <= m2.get("end", "23:59"):
                mult *= _ratio(m2["multiplier"])
    xp *= mult
    await award_xp(gid, uid, xp, message.channel, member)


async def process_reaction_xp(gid: int, uid: int, channel: Messageable = None, member: User = None):
    await db.db_ensure_levelling(gid)
    cfg = await db.db_get_levelling_config(gid)
    if not cfg["enabled"]:
        return

    rc = cfg["xp_config"]["reaction"]
    if not rc["enabled"]:
        return

    key = (gid, uid)
    now = time.monotonic()
    if now - _react_cd.get(key, 0) < rc["cooldown"]:
        return

    _react_cd[key] = now
    await award_xp(gid, uid, _ratio(rc["xp_per_reaction"]), channel, member, "reaction")


async def process_voice_xp(gid: int, uid: int, effective_minutes: float, member: User = None, channel: Messageable = None):
    await db.db_ensure_levelling(gid)
    cfg = await db.db_get_levelling_config(gid)
    if not cfg["enabled"]:
        return

    vc = cfg["xp_config"]["voice"]
    if not vc["enabled"] or effective_minutes <= 0:
        return

    xp = Fraction(effective_minutes) * _ratio(vc["xp_per_minute"])
    if xp > 0:
        await award_xp(gid, uid, xp, channel, member, "voice")


async def grant_voice_stuff(bot: commands.Bot, channel, guild_id: int, user_id: int, member: User):
    join_time = VOICE_TRACKING[guild_id].pop(user_id)
    duration_minutes = (datetime.now() - join_time).total_seconds() / 60.0

    await db.db_update_progress(guild_id, user_id, "voice_minutes", duration_minutes)
    bot.dispatch("achievement_check", guild_id, user_id)

    await db.db_ensure_levelling(guild_id)
    vc = (await db.db_get_levelling_config(guild_id))["xp_config"]["voice"]
    if vc["enabled"]:
        mult = 1.0
        if channel.self_mute or channel.mute:
            mult *= vc.get("muted_multiplier", 0.5)
        if channel.self_deaf or channel.deaf:
            mult *= vc.get("deafened_multiplier", 0.0)

        if vc.get("afk_no_xp") and member.guild.afk_channel and channel.channel.id == member.guild.afk_channel.id:
            mult = 0.0
        if vc.get("require_others"):
            others = [m for m in channel.channel.members if not m.bot and m.id != user_id]
            if not others:
                mult = 0.0
        if channel.channel.id in vc.get("blacklisted_channels", []):
            mult = 0.0

        if mult > 0:
            await process_voice_xp(guild_id, user_id, duration_minutes * mult, member, channel.channel)


async def clear_voice_tracking(bot: commands.Bot):
    for guild_id, users in list(VOICE_TRACKING.items()):
        guild = bot.get_guild(guild_id) or await bot.fetch_guild(guild_id)
        for user_id in list(users.keys()):
            member = guild.get_member(user_id) or await guild.fetch_member(user_id)
            if member and member.voice and member.voice.channel:
                await grant_voice_stuff(bot, member.voice, guild_id, user_id, member)


async def fetch_arcane_leaderboard(gid: int, token: str, pages: int, lang: str = i18n.DEFAULT_LANGUAGE) -> tuple[list[ImportRow], list[str]]:
    rows: list[ImportRow] = []
    errors: list[str] = []

    url = f"https://arcane.bot/api/guilds/{gid}/levels/leaderboard"
    headers = {
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:151.0) Gecko/20100101 Firefox/151.0",
        "Accept": "application/json, text/plain, */*",
        "Authorization": token,
        "x-user-agent": "Arcane-Bot-5.0",
        "Referer": f"https://arcane.bot/lb/{gid}",
        "Cache-Control": "no-cache",
        "Pragma": "no-cache"
    }

    async with ClientSession() as sess:
        for page in range(pages):
            try:
                async with sess.get(url + f"?page={page}&limit=100", headers=headers, timeout=ClientTimeout(total=30)) as resp:
                    if resp.status != 200:
                        raise Exception("non-200")
                    entries = (await resp.json(content_type=None)).get("levels", [])
                for entry in entries:
                    rows.append(ImportRow(int(entry.get("id")), int(entry.get("level", 0)),
                                          max(0, round(float(entry.get("xp", 0)))), None, len(rows) + 1))
            except Exception:
                errors.append(i18n.tr(lang, "levelling.arcane.page_failed", page=page + 1))
                break
            if not entries:
                break

    return rows, errors


async def _save_levels(gid: int, rows: list[tuple[int, int, int, int]]) -> int:
    saved = await db.db_bulk_set_level_users(gid, rows)
    if saved:
        spawn_task(_update_first_place_role(gid))
    return saved


async def _save_resolved(gid: int, resolved: list[Resolved]) -> int:
    return await _save_levels(gid, [(r.user_id, r.level, r.xp, r.total_xp) for r in resolved])


def _unresolved_lines(lang: str, failed: list[Unresolved]) -> list[str]:
    counts: dict[str, int] = {}
    for f in failed:
        counts[f.reason] = counts.get(f.reason, 0) + 1
    return [i18n.tr(lang, f"levelling.import.unresolved.{reason}", count=n) for reason, n in counts.items()]


class _ArcaneTokenModal(ui.Modal):
    def __init__(self, lang: str, callback, *, required: bool):
        super().__init__(title=i18n.tr(lang, "levelling.arcane.modal_title"), timeout=600)
        self._callback = callback
        self.token = ui.TextInput(
            label=i18n.tr(lang, "levelling.arcane.modal_label"),
            placeholder=i18n.tr(lang, "levelling.arcane.modal_placeholder" if required else "levelling.arcane.modal_placeholder_optional"),
            style=TextStyle.short, required=required, max_length=2000
        )
        self.add_item(self.token)

    async def on_submit(self, interaction: Interaction):
        await self._callback(interaction, (self.token.value or "").strip())

    async def on_error(self, interaction: Interaction, error: Exception):
        log.error("Arcane token modal error", exc_info=error)
        try:
            if interaction.response.is_done():
                await interaction.followup.send(i18n.tr(i18n.DEFAULT_LANGUAGE, "errors.generic"), ephemeral=True)
            else:
                await interaction.response.send_message(i18n.tr(i18n.DEFAULT_LANGUAGE, "errors.generic"), ephemeral=True)
        except Exception:
            pass


async def _rank_card_response(bot: commands.Bot, ctx: Interaction, user: User = None, color: str = None, bg_url: str = None):
    await ctx.response.defer()
    target = user or ctx.user
    lang = await i18n.get_user_language(ctx.user.id)

    await db.db_ensure_level_user(ctx.guild_id, target.id)
    cfg = await db.db_get_levelling_config(ctx.guild_id)

    if not cfg["enabled"]:
        await ctx.followup.send(i18n.tr(lang, "levelling.disabled"), ephemeral=True)
        return

    if ctx.user.id == target.id:
        profile = await db.db_get_user_profile(ctx.user.id)
        updated = False

        if color is not None:
            profile["custom_color"] = None if color.lower() in ("none", "clear", "reset", "unset", "del", "delete", "remove") else ("#" + color.lstrip("#")) if color.strip() and not color.startswith("#") else color.strip()
            updated = True
        if bg_url is not None:
            profile["custom_bg"] = None if bg_url.lower() in ("none", "clear", "reset", "unset", "del", "delete", "remove") else bg_url.strip()
            updated = True

        if updated:
            await db.db_save_user_profile(ctx.user.id, profile.get("custom_bg"), profile.get("custom_color"))

    try:
        ud = await get_level_user(ctx.guild_id, target.id)
        rank = await db.db_rank_in_guild(ctx.guild, target.id)

        f = await _generate_rank_card(target, ud["level"], rank, ud["xp"], ud["need"] or 0, ud["total_xp"], lang)
        await ctx.followup.send(file=f)
    except Exception:
        log.exception("Rank card failed to generate")
        await ctx.followup.send(i18n.tr(lang, "levelling.rank_failed"))


def _preview_lines(formula: LevelFormula, lang: str) -> str:
    lines = []
    for lv in (0, 1, 4, 9, 24, 49, 99):
        try:
            need, total = formula.cost(lv), formula.boundary(lv + 1)
        except LevelOutOfRange:
            break
        if need is None:
            break
        lines.append(i18n.tr(lang, "levelling.formula.preview_line", level=lv, next=lv + 1, xp=f"{need:,}", total=f"{total:,}"))
    return "\n".join(lines) or "—"


def _was_clamped(formula: LevelFormula) -> bool:
    for lv in range(100):
        try:
            if formula.evaluate(lv) < 1:
                return True
        except (ArithmeticError, ValueError, TypeError):
            continue
    return False


class LevellingCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        global _bot
        self.bot = bot
        _bot = bot

    async def cog_load(self):
        self.voice_xp_tick.start()

    async def cog_unload(self):
        self.voice_xp_tick.cancel()

    level_group = Group(name="level", description=".", allowed_contexts=ALL, allowed_installs=ALL_INSTALLS)
    config_group = Group(name="config", description=".", allowed_contexts=GUILD, allowed_installs=GUILD_INSTALL, parent=level_group)
    mult_group = Group(name="multiplier", description=".", allowed_contexts=GUILD, allowed_installs=GUILD_INSTALL, parent=level_group)
    reward_group = Group(name="reward", description=".", allowed_contexts=GUILD, allowed_installs=GUILD_INSTALL, parent=level_group)
    member_group = Group(name="member", description=".", allowed_contexts=GUILD, allowed_installs=GUILD_INSTALL, parent=level_group)
    data_group = Group(name="data", description=".", allowed_contexts=GUILD, allowed_installs=GUILD_INSTALL, parent=level_group)

    @level_group.command(name="rank", description="View your rank card")
    @describe(user="User to view", color="Accent color hex(es), comma-separated for gradient (e.g. #FF6B6B,#4ECDC4)", bg_url="Custom background URL (or 'reset')")
    @allowed_contexts(guilds=True, dms=False, private_channels=False)
    async def level_rank(self, ctx: Interaction, user: User = None, color: str = None, bg_url: str = None):
        await _rank_card_response(self.bot, ctx, user, color, bg_url)

    @app_commands.command(name="rank", description="View your rank card")
    @describe(user="User to view", color="Accent color hex(es), comma-separated for gradient (e.g. #FF6B6B,#4ECDC4)", bg_url="Custom background URL (or 'reset')")
    @allowed_contexts(guilds=True, dms=False, private_channels=False)
    async def rank(self, ctx: Interaction, user: User = None, color: str = None, bg_url: str = None):
        await _rank_card_response(self.bot, ctx, user, color, bg_url)

    @level_group.command(name="leaderboard", description="View the server leaderboard")
    @describe(top="Number of users to show (min 3)")
    @allowed_contexts(guilds=True, dms=False, private_channels=False)
    async def level_leaderboard(self, ctx: Interaction, top: int = 10):
        lang = await i18n.get_user_language(ctx.user.id)
        await db.db_ensure_levelling(ctx.guild_id)
        cfg = await db.db_get_levelling_config(ctx.guild_id)
        if not cfg["enabled"]:
            await ctx.response.send_message(i18n.tr(lang, "levelling.disabled"), ephemeral=True)
            return

        await ctx.response.defer()

        top = max(top, 3)
        ranked = await db.db_get_leaderboard(ctx.guild_id, limit=top * 4)
        valid = [(uid, ud) for uid, ud in ranked if ctx.guild.get_member(uid)][:top]
        formula = _formula_of(cfg)
        shown = await _compute(formula, _derive_all, formula, [ud["total_xp"] for _, ud in valid])
        valid = [(uid, { **ud, "level": lv, "xp": xp, "need": need }) for (uid, ud), (lv, xp, need) in zip(valid, shown)]

        if not valid:
            await ctx.followup.send(i18n.tr(lang, "levelling.leaderboard.empty"))
            return
        try:
            f = await _generate_leaderboard_card(ctx.guild, valid, lang)
            await ctx.followup.send(file=f)
        except Exception as e:
            print(f"[Levelling] leaderboard card error: {e}")
            await ctx.followup.send(i18n.tr(lang, "levelling.leaderboard.failed"))

    @config_group.command(name="enable", description="Enable or disable the levelling system")
    @_manager
    @guild_only()
    async def level_cfg_enable(self, ctx: Interaction, enabled: bool):
        cfg = await db.db_get_levelling_config(ctx.guild_id)
        cfg["enabled"] = enabled
        await db.db_save_levelling_config(ctx.guild_id, cfg)

        await ctx.response.send_message(await i18n.t(ctx.user.id, "levelling.enable.on" if enabled else "levelling.enable.off"), ephemeral=True)

    @config_group.command(name="levelup", description="Configure level-up announcements")
    @_manager
    @guild_only()
    @describe(
        message="Template vars: ${user_mention} ${user_display} ${level} ${old_level} ${xp} ${total_xp} ${roles_gained} ${roles_gained_names} {earned:...}; use {name} and {mention} inside {earned:} for a per-role message (omitted if no roles gained)",
        channel="Channel for announcements (blank = same channel as trigger)",
        reset_channel="Clear the configured channel back to 'same channel as trigger'",
        dm="DM the user instead of posting in a channel",
        image="Attach a level-up card image",
        enabled="Enable/disable announcements"
    )
    async def level_cfg_levelup(
        self, ctx: Interaction, message: str = None, channel: Union[GuildChannel, Thread] = None,
        reset_channel: bool = False, dm: bool = None, image: bool = None, enabled: bool = None
    ):
        cfg = await db.db_get_levelling_config(ctx.guild_id)

        lu = cfg["levelup"]
        if message is not None:
            lu["message"] = message
        if reset_channel:
            lu["channel"] = None
        if channel is not None:
            lu["channel"] = channel.id
        if dm is not None:
            lu["dm"] = dm
        if image is not None:
            lu["image"] = image
        if enabled is not None:
            lu["enabled"] = enabled

        await db.db_save_levelling_config(ctx.guild_id, cfg)

        lang = await i18n.get_user_language(ctx.user.id)
        embed = Embed(title=i18n.tr(lang, "levelling.levelup.title"), color=0xF52754)
        embed.add_field(name=i18n.tr(lang, "levelling.levelup.enabled"), value=str(lu["enabled"]), inline=True)
        embed.add_field(name=i18n.tr(lang, "levelling.levelup.channel"), value=f"<#{lu['channel']}>" if lu.get("channel") else i18n.tr(lang, "levelling.levelup.same_as_trigger"), inline=True)
        embed.add_field(name=i18n.tr(lang, "levelling.levelup.dm"), value=str(lu["dm"]), inline=True)
        embed.add_field(name=i18n.tr(lang, "levelling.levelup.image"), value=str(lu["image"]), inline=True)
        embed.add_field(name=i18n.tr(lang, "levelling.levelup.message"), value=f"```{lu['message']}```", inline=False)
        await ctx.response.send_message(embed=embed, ephemeral=True)

    @config_group.command(name="firstplace", description="Set a role for the #1 leaderboard user")
    @_manager
    @guild_only()
    @describe(role="The role to grant to the #1 user (leave blank to disable)")
    async def level_cfg_firstplace(self, ctx: Interaction, role: Role = None):
        cfg = await db.db_get_levelling_config(ctx.guild_id)
        cfg["roles"]["first_place"] = role.id if role else None
        await db.db_save_levelling_config(ctx.guild_id, cfg)
        await _update_first_place_role(ctx.guild_id)
        await ctx.response.send_message(
            await i18n.t(ctx.user.id, "levelling.firstplace.set", role=role.mention) if role else await i18n.t(ctx.user.id, "levelling.firstplace.disabled"),
            ephemeral=True, allowed_mentions=AllowedMentions.none()
        )

    @config_group.command(name="dashboard", description="View the full levelling configuration")
    @_manager
    @guild_only()
    async def level_cfg_dashboard(self, ctx: Interaction):
        cfg = await db.db_get_levelling_config(ctx.guild_id)

        mc = cfg["xp_config"]["message"]
        vc = cfg["xp_config"]["voice"]
        rc = cfg["xp_config"]["reaction"]
        lu = cfg["levelup"]
        ro = cfg["roles"]

        lang = await i18n.get_user_language(ctx.user.id)
        tr = lambda key, **fmt: i18n.tr(lang, key, **fmt)
        tick = lambda on: "✅" if on else "❌"

        embed = Embed(title=tr("levelling.dashboard.title", guild=ctx.guild.name), color=0x9B59B6)
        embed.add_field(name=tr("levelling.dashboard.system"), value=tr("levelling.dashboard.system_on" if cfg["enabled"] else "levelling.dashboard.system_off"), inline=False)

        effort = mc.get("effort_xp", {})
        msg_lines = [
            tr("levelling.dashboard.message_xp", state=tick(mc["enabled"]), min=mc.get("min_xp", 15), max=mc.get("max_xp", 40)),
            tr("levelling.dashboard.effort", state=tick(effort.get("enabled", True)), bonus=effort.get("bonus_percent", 10), words=effort.get("min_words", 25)),
            tr("levelling.dashboard.cooldown", cooldown=mc["cooldown"], min_length=mc["min_length"]),
            tr("levelling.dashboard.multipliers", count=len(mc["multipliers"]))
        ]

        embed.add_field(name=tr("levelling.dashboard.message_title"), value="\n".join(msg_lines), inline=False)
        embed.add_field(name=tr("levelling.dashboard.voice_title"), value=tr("levelling.dashboard.voice", state=tick(vc["enabled"]), xp=vc["xp_per_minute"], muted=vc["muted_multiplier"], deaf=vc["deafened_multiplier"]), inline=False)
        embed.add_field(name=tr("levelling.dashboard.reaction_title"), value=tr("levelling.dashboard.reaction", state=tick(rc["enabled"]), xp=rc["xp_per_reaction"], cooldown=rc["cooldown"]), inline=False)

        lu_ch = f"<#{lu['channel']}>" if lu.get('channel') else tr("levelling.dashboard.same_channel")
        lu_msg = lu['message'][:80] + ('...' if len(lu['message']) > 80 else '')

        embed.add_field(
            name=tr("levelling.dashboard.levelup_title"),
            value=tr("levelling.dashboard.levelup", state=tick(lu['enabled']), channel=lu_ch, dm=lu['dm'], image=lu['image'], message=lu_msg),
            inline=False
        )

        fp = ro["first_place"]
        rewards = ro["rewards"]
        rwd = "\n".join(tr(
            "levelling.dashboard.reward_group" if r.get("exclusive_group") else "levelling.dashboard.reward",
            level=r["level"], role=f"<@&{r['role_id']}>", state=tr("levelling.keep.kept" if r.get("keep", True) else "levelling.keep.temp"),
            group=r.get("exclusive_group")
        ) for r in rewards) or tr("levelling.none")

        embed.add_field(name=tr("levelling.dashboard.roles_title"), value=tr("levelling.dashboard.roles", role=f"<@&{fp}>" if fp else tr("levelling.none"), rewards=rwd), inline=False)
        lb = await db.db_get_leaderboard(ctx.guild_id)
        embed.set_footer(text=tr("levelling.dashboard.tracked.one" if len(lb) == 1 else "levelling.dashboard.tracked.other", count=len(lb)))

        await ctx.response.send_message(embed=embed, ephemeral=True)

    @config_group.command(name="message", description="Configure message XP settings")
    @_manager
    @guild_only()
    @describe(
        min_xp="Minimum XP per message", max_xp="Maximum XP per message",
        cooldown="Seconds between XP-eligible messages per user", min_length="Minimum character count required to earn XP",
        enabled="Enable or disable message XP"
    )
    async def xp_config_message(self, ctx: Interaction, min_xp: int = None, max_xp: int = None, cooldown: int = None, min_length: int = None, enabled: bool = None):
        cfg = await db.db_get_levelling_config(ctx.guild_id)
        mc = cfg["xp_config"]["message"]

        if enabled is not None:
            mc["enabled"] = enabled
        if min_xp is not None:
            mc["min_xp"] = max(1, min_xp)
        if max_xp is not None:
            mc["max_xp"] = max(1, max_xp)
        if cooldown is not None:
            mc["cooldown"] = max(0, cooldown)
        if min_length is not None:
            mc["min_length"] = max(0, min_length)

        await db.db_save_levelling_config(ctx.guild_id, cfg)

        lang = await i18n.get_user_language(ctx.user.id)
        embed = Embed(title=i18n.tr(lang, "levelling.xp.message.title"), color=0xF52754)
        embed.add_field(name=i18n.tr(lang, "levelling.xp.enabled"), value=str(mc["enabled"]), inline=True)
        embed.add_field(name=i18n.tr(lang, "levelling.xp.message.range"), value=f"{mc.get('min_xp', 15):,} – {mc.get('max_xp', 40):,}", inline=True)
        embed.add_field(name=i18n.tr(lang, "levelling.xp.cooldown"), value=i18n.tr(lang, "levelling.xp.seconds", seconds=f"{mc['cooldown']:,}"), inline=True)
        embed.add_field(name=i18n.tr(lang, "levelling.xp.message.min_length"), value=f"{mc['min_length']:,}", inline=True)

        await ctx.response.send_message(embed=embed, ephemeral=True)

    @config_group.command(name="effort", description="Configure effort XP bonus for longer messages")
    @_manager
    @guild_only()
    @describe(enabled="Enable or disable bonus effort XP", bonus_percent="% XP bonus (e.g. 10 is +10%)", min_words="Minimum word count to qualify")
    async def xp_config_effort(self, ctx: Interaction, bonus_percent: int = None, min_words: int = None, enabled: bool = None):
        cfg = await db.db_get_levelling_config(ctx.guild_id)
        mc = cfg["xp_config"]["message"]
        effort = mc.setdefault("effort_xp", {"enabled": True, "bonus_percent": 10, "min_words": 25})

        if enabled is not None:
            effort["enabled"] = enabled
        if bonus_percent is not None:
            effort["bonus_percent"] = bonus_percent
        if min_words is not None:
            effort["min_words"] = max(1, min_words)

        await db.db_save_levelling_config(ctx.guild_id, cfg)

        lang = await i18n.get_user_language(ctx.user.id)
        embed = Embed(title=i18n.tr(lang, "levelling.xp.effort.title"), color=0xF52754)
        embed.add_field(name=i18n.tr(lang, "levelling.xp.enabled"), value="✅" if effort["enabled"] else "❌", inline=True)
        embed.add_field(name=i18n.tr(lang, "levelling.xp.effort.bonus"), value=f"+{effort['bonus_percent']:,}%", inline=True)
        embed.add_field(name=i18n.tr(lang, "levelling.xp.effort.min_words"), value=f"{effort['min_words']:,}", inline=True)
        embed.add_field(name=i18n.tr(lang, "levelling.xp.effort.effect_title"), value=i18n.tr(lang, "levelling.xp.effort.effect", words=effort["min_words"], percent=effort["bonus_percent"]), inline=False)

        await ctx.response.send_message(embed=embed, ephemeral=True)

    @config_group.command(name="voice", description="Configure voice XP")
    @_manager
    @guild_only()
    @describe(
        enabled="Enable or disable voice XP", xp_per_minute="XP awarded per minute in a voice channel",
        require_others="Only grant XP if at least one other non-bot user is present",
        muted_multiplier="XP multiplier when self-muted (0 = no XP)", deafened_multiplier="XP multiplier when self-deafened (0 = no XP)",
        afk_no_xp="Grant no XP while in the AFK channel"
    )
    async def xp_config_voice(self, ctx: Interaction, xp_per_minute: float = None, require_others: bool = None, muted_multiplier: float = None, deafened_multiplier: float = None, afk_no_xp: bool = None, enabled: bool = None):
        cfg = await db.db_get_levelling_config(ctx.guild_id)
        vc = cfg["xp_config"]["voice"]

        if enabled is not None:
            vc["enabled"] = enabled
        if xp_per_minute is not None:
            vc["xp_per_minute"] = xp_per_minute
        if require_others is not None:
            vc["require_others"] = require_others
        if muted_multiplier is not None:
            vc["muted_multiplier"] = muted_multiplier
        if deafened_multiplier is not None:
            vc["deafened_multiplier"] = deafened_multiplier
        if afk_no_xp is not None:
            vc["afk_no_xp"] = afk_no_xp
        await db.db_save_levelling_config(ctx.guild_id, cfg)

        lang = await i18n.get_user_language(ctx.user.id)
        embed = Embed(title=i18n.tr(lang, "levelling.xp.voice.title"), color=0xF52754)
        embed.add_field(name=i18n.tr(lang, "levelling.xp.enabled"), value=str(vc["enabled"]), inline=True)
        embed.add_field(name=i18n.tr(lang, "levelling.xp.voice.per_minute"), value=f"{vc['xp_per_minute']:,}", inline=True)
        embed.add_field(name=i18n.tr(lang, "levelling.xp.voice.require_others"), value=str(vc["require_others"]), inline=True)
        embed.add_field(name=i18n.tr(lang, "levelling.xp.voice.muted"), value=f"{vc['muted_multiplier']:,}", inline=True)
        embed.add_field(name=i18n.tr(lang, "levelling.xp.voice.deafened"), value=f"{vc['deafened_multiplier']:,}", inline=True)
        embed.add_field(name=i18n.tr(lang, "levelling.xp.voice.no_afk"), value=str(vc["afk_no_xp"]), inline=True)

        await ctx.response.send_message(embed=embed, ephemeral=True)

    @config_group.command(name="reaction", description="Configure reaction XP")
    @_manager
    @guild_only()
    @describe(
        enabled="Enable or disable reaction XP", xp_per_reaction="XP awarded per reaction added",
        cooldown="Seconds between XP-eligible reactions per user"
    )
    async def xp_config_reaction(self, ctx: Interaction, xp_per_reaction: float = None, cooldown: int = None, enabled: bool = None):
        cfg = await db.db_get_levelling_config(ctx.guild_id)
        rc = cfg["xp_config"]["reaction"]

        if enabled is not None:
            rc["enabled"] = enabled
        if xp_per_reaction is not None:
            rc["xp_per_reaction"] = xp_per_reaction
        if cooldown is not None:
            rc["cooldown"] = max(0, cooldown)
        await db.db_save_levelling_config(ctx.guild_id, cfg)

        lang = await i18n.get_user_language(ctx.user.id)
        embed = Embed(title=i18n.tr(lang, "levelling.xp.reaction.title"), color=0xF52754)
        embed.add_field(name=i18n.tr(lang, "levelling.xp.enabled"), value=str(rc["enabled"]), inline=True)
        embed.add_field(name=i18n.tr(lang, "levelling.xp.reaction.per_reaction"), value=str(rc["xp_per_reaction"]), inline=True)
        embed.add_field(name=i18n.tr(lang, "levelling.xp.cooldown"), value=i18n.tr(lang, "levelling.xp.seconds", seconds=rc["cooldown"]), inline=True)

        await ctx.response.send_message(embed=embed, ephemeral=True)

    @config_group.command(name="allowbots", description="Allows/denies bots the ability to gain XP and level up")
    @_manager
    async def xp_config_allowbots(self, ctx: Interaction, enabled: bool):
        cfg = await db.db_get_levelling_config(ctx.guild_id)
        old = cfg["xp_config"]["allow_bots"]
        if old != enabled:
            cfg["xp_config"]["allow_bots"] = enabled
            await db.db_save_levelling_config(ctx.guild_id, cfg)

        key = "levelling.xp.no_change" if old == enabled else "levelling.xp.bots_on" if enabled else "levelling.xp.bots_off"
        await ctx.response.send_message(await i18n.t(ctx.user.id, key), ephemeral=True)

    @config_group.command(name="allowwebhooks", description="Allows/denies webhook messages the ability to earn XP and level up")
    @_manager
    async def xp_config_allowwebhooks(self, ctx: Interaction, enabled: bool):
        cfg = await db.db_get_levelling_config(ctx.guild_id)
        old = cfg["xp_config"].get("allow_webhooks", False)
        if old != enabled:
            cfg["xp_config"]["allow_webhooks"] = enabled
            await db.db_save_levelling_config(ctx.guild_id, cfg)

        key = "levelling.xp.no_change" if old == enabled else "levelling.xp.webhooks_on" if enabled else "levelling.xp.webhooks_off"
        await ctx.response.send_message(await i18n.t(ctx.user.id, key), ephemeral=True)

    @config_group.command(name="blacklist", description="Manage channel/role XP blacklists and whitelists")
    @_manager
    @describe(action="Add or remove an entry", list_type="Which list to modify", channel="Channel target", role="Role target")
    @app_commands.choices(action=ADD_REMOVE.choices, list_type=XP_LIST.choices)
    async def xp_config_blacklist(
        self, ctx: Interaction, action: str,
        list_type: str,
        channel: Union[GuildChannel, Thread] = None, role: Role = None
    ):
        action = ADD_REMOVE.resolve(action)
        list_type = XP_LIST.resolve(list_type)
        lang = await i18n.get_user_language(ctx.user.id)
        tid = (channel.id if channel else None) or (role.id if role else None)
        if tid is None:
            await ctx.response.send_message(i18n.tr(lang, "levelling.xp.specify_channel_or_role"), ephemeral=True)
            return

        cfg = await db.db_get_levelling_config(ctx.guild_id)
        lst = cfg["xp_config"]["message"][list_type]

        if action == "add":
            if tid not in lst:
                lst.append(tid)
            msg = i18n.tr(lang, "levelling.xp.list_added", list=i18n.tr(lang, f"levelling.xp.lists.{list_type}"))
        else:
            if tid in lst:
                lst.remove(tid)
            msg = i18n.tr(lang, "levelling.xp.list_removed", list=i18n.tr(lang, f"levelling.xp.lists.{list_type}"))

        await db.db_save_levelling_config(ctx.guild_id, cfg)
        await ctx.response.send_message(msg, ephemeral=True)

    @config_group.command(name="noprefix", description="Messages starting with this prefix won't earn XP")
    @_manager
    @describe(action="Add or remove", prefix="The prefix string")
    @app_commands.choices(action=ADD_REMOVE.choices)
    async def xp_config_noprefix(self, ctx: Interaction, action: str, prefix: str):
        action = ADD_REMOVE.resolve(action)
        cfg = await db.db_get_levelling_config(ctx.guild_id)
        lst = cfg["xp_config"]["message"]["no_xp_prefixes"]
        lang = await i18n.get_user_language(ctx.user.id)

        if action == "add":
            if prefix not in lst:
                lst.append(prefix)
            msg = i18n.tr(lang, "levelling.xp.prefix_added", prefix=prefix)
        else:
            if prefix in lst:
                lst.remove(prefix)
            msg = i18n.tr(lang, "levelling.xp.prefix_removed", prefix=prefix)

        await db.db_save_levelling_config(ctx.guild_id, cfg)
        await ctx.response.send_message(msg, ephemeral=True)

    @config_group.command(name="voiceblacklist", description="Blacklist a voice channel from granting XP")
    @_manager
    @describe(action="Add or remove", channel="The voice channel")
    @app_commands.choices(action=ADD_REMOVE.choices)
    async def xp_config_voiceblacklist(self, ctx: Interaction, action: str, channel: GuildChannel):
        action = ADD_REMOVE.resolve(action)
        cfg = await db.db_get_levelling_config(ctx.guild_id)
        lst = cfg["xp_config"]["voice"]["blacklisted_channels"]
        lang = await i18n.get_user_language(ctx.user.id)

        if action == "add":
            if channel.id not in lst:
                lst.append(channel.id)
            msg = i18n.tr(lang, "levelling.xp.voice_blacklisted", channel=channel.mention)
        else:
            if channel.id in lst:
                lst.remove(channel.id)
            msg = i18n.tr(lang, "levelling.xp.voice_allowed", channel=channel.mention)

        await db.db_save_levelling_config(ctx.guild_id, cfg)
        await ctx.response.send_message(msg, ephemeral=True)

    @reward_group.command(name="add", description="Add a role reward for reaching a level")
    @_manager
    @describe(
        level="Level at which to grant the role", role="Role to grant",
        keep="Keep the role when the user surpasses this level (default: True)",
        exclusive_group="Roles in the same group are mutually exclusive (only highest active)"
    )
    async def level_reward_add(self, ctx: Interaction, level: int, role: Role, keep: bool = True, exclusive_group: str = None):
        lang = await i18n.get_user_language(ctx.user.id)
        cfg = await db.db_get_levelling_config(ctx.guild_id)
        rewards = cfg["roles"]["rewards"]

        if any(r["level"] == level and r["role_id"] == role.id for r in rewards):
            await ctx.response.send_message(i18n.tr(lang, "levelling.reward.exists"), ephemeral=True)
            return

        entry = {"level": level, "role_id": role.id, "keep": keep}
        if exclusive_group:
            entry["exclusive_group"] = exclusive_group.strip().lower()

        rewards.append(entry)
        rewards.sort(key=lambda r: r["level"])

        await db.db_save_levelling_config(ctx.guild_id, cfg)

        msg = i18n.tr(lang, "levelling.reward.added", role=role.mention, level=level, state=i18n.tr(lang, "levelling.keep.kept" if keep else "levelling.keep.removed_at_next"))

        if exclusive_group:
            msg += "\n" + i18n.tr(lang, "levelling.reward.added_group", group=exclusive_group.strip().lower())

        await ctx.response.send_message(msg, ephemeral=True, allowed_mentions=AllowedMentions.none())

    @reward_group.command(name="remove", description="Remove a level role reward")
    @_manager
    @describe(level="Level of the reward to remove", role="Specific role (required if multiple rewards exist at this level)")
    async def level_reward_remove(self, ctx: Interaction, level: int, role: Role = None):
        lang = await i18n.get_user_language(ctx.user.id)
        cfg = await db.db_get_levelling_config(ctx.guild_id)
        rewards = cfg["roles"]["rewards"]

        at_level = [r for r in rewards if r["level"] == level]
        if not at_level:
            await ctx.response.send_message(i18n.tr(lang, "levelling.reward.none_at_level", level=level), ephemeral=True)
            return

        if len(at_level) > 1 and role is None:
            roles_str = "\n".join(i18n.tr(
                lang, "levelling.reward.pick_entry_group" if r.get("exclusive_group") else "levelling.reward.pick_entry",
                role=f"<@&{r['role_id']}>", group=r.get("exclusive_group")
            ) for r in at_level)
            await ctx.response.send_message(i18n.tr(lang, "levelling.reward.pick", count=len(at_level), level=level) + "\n" + roles_str, ephemeral=True, allowed_mentions=AllowedMentions.none())
            return

        before = len(rewards)
        if role:
            cfg["roles"]["rewards"] = [r for r in rewards if not (r["level"] == level and r["role_id"] == role.id)]
        else:
            cfg["roles"]["rewards"] = [r for r in rewards if r["level"] != level]

        removed = before - len(cfg["roles"]["rewards"])
        await db.db_save_levelling_config(ctx.guild_id, cfg)

        await ctx.response.send_message(
            i18n.tr(lang, "levelling.reward.removed.one" if removed == 1 else "levelling.reward.removed.other", count=removed, level=level)
            if removed else i18n.tr(lang, "levelling.reward.no_match"), ephemeral=True)

    @reward_group.command(name="list", description="List all level rewards")
    async def level_reward_list(self, ctx: Interaction):
        lang = await i18n.get_user_language(ctx.user.id)
        cfg = await db.db_get_levelling_config(ctx.guild_id)
        rewards = cfg["roles"]["rewards"]
        if not rewards:
            await ctx.response.send_message(i18n.tr(lang, "levelling.reward.list_none"), ephemeral=True)
            return

        desc = "\n".join(i18n.tr(
            lang, "levelling.reward.list_entry_group" if r.get("exclusive_group") else "levelling.reward.list_entry",
            level=r["level"], role=f"<@&{r['role_id']}>", state=i18n.tr(lang, "levelling.keep.kept" if r.get("keep", True) else "levelling.keep.temporary"),
            group=r.get("exclusive_group")
        ) for r in rewards)

        await ctx.response.send_message(embed=Embed(title=i18n.tr(lang, "levelling.reward.list_title"), description=desc, color=0xF52754), allowed_mentions=AllowedMentions.none(), ephemeral=True)

    @mult_group.command(name="add", description="Add an XP multiplier")
    @_manager
    @describe(
        type="Type of multiplier", multiplier="Multiplier value (e.g. 2.0 = double XP)",
        channel="Channel (required for type = channel)", role="Role (required for type = role)",
        time_start="HH:MM start (required for type = time)", time_end="HH:MM end (required for type = time)"
    )
    @app_commands.choices(type=MULTIPLIER_TYPE.choices)
    async def xp_mult_add(self, ctx: Interaction, type: str, multiplier: float,
                           channel: Union[GuildChannel, Thread] = None, role: Role = None, time_start: str = None, time_end: str = None):
        type = MULTIPLIER_TYPE.resolve(type)
        lang = await i18n.get_user_language(ctx.user.id)
        cfg = await db.db_get_levelling_config(ctx.guild_id)

        entry = {"type": type, "multiplier": multiplier}
        if type == "channel":
            if not channel:
                await ctx.response.send_message(i18n.tr(lang, "levelling.mult.specify_channel"), ephemeral=True)
                return
            entry["id"] = channel.id
        elif type == "role":
            if not role:
                await ctx.response.send_message(i18n.tr(lang, "levelling.mult.specify_role"), ephemeral=True)
                return
            entry["id"] = role.id
        elif type == "time":
            if not time_start or not time_end:
                await ctx.response.send_message(i18n.tr(lang, "levelling.mult.specify_times"), ephemeral=True)
                return
            entry["start"] = time_start
            entry["end"] = time_end

        mults = cfg["xp_config"]["message"]["multipliers"]
        mults.append(entry)
        await db.db_save_levelling_config(ctx.guild_id, cfg)

        await ctx.response.send_message(i18n.tr(lang, "levelling.mult.added", multiplier=multiplier, type=type), ephemeral=True)

    @mult_group.command(name="remove", description="Remove an XP multiplier by index")
    @_manager
    async def xp_mult_remove(self, ctx: Interaction, index: int):
        lang = await i18n.get_user_language(ctx.user.id)
        cfg = await db.db_get_levelling_config(ctx.guild_id)
        mults = cfg["xp_config"]["message"]["multipliers"]

        if index < 1 or index > len(mults):
            await ctx.response.send_message(i18n.tr(lang, "levelling.mult.invalid_index", count=len(mults)), ephemeral=True)
            return

        removed = mults.pop(index - 1)
        await db.db_save_levelling_config(ctx.guild_id, cfg)

        await ctx.response.send_message(i18n.tr(lang, "levelling.mult.removed", index=index, type=removed["type"], multiplier=removed["multiplier"]), ephemeral=True)

    @mult_group.command(name="list", description="List all active XP multipliers")
    async def xp_mult_list(self, ctx: Interaction):
        lang = await i18n.get_user_language(ctx.user.id)
        cfg = await db.db_get_levelling_config(ctx.guild_id)
        mults = cfg["xp_config"]["message"]["multipliers"]

        if not mults:
            await ctx.response.send_message(i18n.tr(lang, "levelling.mult.none"), ephemeral=True)
            return

        lines = []
        for i, m in enumerate(mults, 1):
            if m["type"] in ("global", "channel", "role", "time"):
                lines.append(i18n.tr(
                    lang, f"levelling.mult.list_{m['type']}", index=i, multiplier=m["multiplier"],
                    id=m.get("id"), start=m.get("start"), end=m.get("end")
                ))

        await ctx.response.send_message(embed=Embed(title=i18n.tr(lang, "levelling.mult.list_title"), description="\n".join(lines), color=0xF52754), ephemeral=True)

    @config_group.command(name="formula", description="Configure the XP-per-level formula used for levelling")
    @_manager
    @guild_only()
    @describe(
        formula="XP needed to go from `level` to `level+1`, e.g. 'level * 100 + 75'. Leave blank to preview the current one.",
        reset="Reset to the default formula"
    )
    async def level_cfg_formula(self, ctx: Interaction, formula: str = None, reset: bool = False):
        lang = await i18n.get_user_language(ctx.user.id)
        cfg = await db.db_get_levelling_config(ctx.guild_id)

        if formula is None and not reset:
            current = _formula_of(cfg)
            await ctx.response.defer(ephemeral=True)
            embed = Embed(title=i18n.tr(lang, "levelling.formula.current_title"), color=0xF52754)
            embed.add_field(name=i18n.tr(lang, "levelling.formula.field"), value=f"`{current.source}`", inline=False)
            embed.add_field(name=i18n.tr(lang, "levelling.formula.preview"),
                            value=await _compute(current, _preview_lines, current, lang), inline=False)
            embed.set_footer(text=i18n.tr(lang, f"levelling.formula.mode.{current.mode}", limit=f"{MAX_TABLE_LEVELS:,}"))
            await ctx.followup.send(embed=embed, ephemeral=True)
            return

        try:
            compiled = validate_formula(_LVL_XP_CFG_DEFAULT["level_formula"] if reset else formula)
        except FormulaError as e:
            await ctx.response.send_message(
                i18n.tr(lang, "levelling.formula.invalid", error=i18n.tr(lang, e.key, **e.fmt)), ephemeral=True)
            return

        await ctx.response.defer(ephemeral=True)
        cfg["xp_config"]["level_formula"] = compiled.source
        await db.db_save_levelling_config(ctx.guild_id, cfg)
        changed, failed = await self._refit_members(ctx.guild_id, compiled)

        embed = Embed(title=i18n.tr(lang, "levelling.formula.updated_title"), color=0xF52754)
        embed.add_field(name=i18n.tr(lang, "levelling.formula.field"), value=f"`{compiled.source}`", inline=False)
        embed.add_field(name=i18n.tr(lang, "levelling.formula.preview"), value=await _compute(compiled, _preview_lines, compiled, lang), inline=False)
        notes = [i18n.tr(lang, f"levelling.formula.mode.{compiled.mode}", limit=f"{MAX_TABLE_LEVELS:,}"), i18n.tr(lang, "levelling.formula.refit", count=changed)]
        if failed:
            notes.append(i18n.tr(lang, "levelling.formula.refit_failed", count=failed))
        if _was_clamped(compiled):
            notes.append(i18n.tr(lang, "levelling.formula.clamped"))
        embed.set_footer(text=" · ".join(notes))
        msg = i18n.tr(lang, "levelling.formula.reset", formula=compiled.source) if reset else None
        await ctx.followup.send(msg, embed=embed, ephemeral=True)

    @staticmethod
    async def _refit_members(gid: int, formula: LevelFormula) -> tuple[int, int]:
        ranked = await db.db_get_leaderboard(gid)
        try:
            shown = await asyncio.to_thread(_derive_all, formula, [d["total_xp"] for _, d in ranked])
        except LevelMathError:
            return 0, len(ranked)
        rows = [
            (uid, lv, xp, d["total_xp"]) for (uid, d), (lv, xp, _) in zip(ranked, shown)
            if (lv, xp) != (d["level"], d["xp"])
        ]
        await _save_levels(gid, rows)
        return len(rows), 0

    @member_group.command(name="setxp", description="Set a member's lifetime XP, or put them at a given level")
    @_manager
    @describe(
        user="Member to change",
        total_xp="Their lifetime XP. Their level is worked out from it",
        level="Put them at this level (at the start of it, unless you also give xp)",
        xp="XP into that level (default 0; any more than the level needs carries into the next ones)"
    )
    async def level_member_set(self, ctx: Interaction, user: User, total_xp: str = None, level: str = None, xp: str = None):
        lang = await i18n.get_user_language(ctx.user.id)
        try:
            total, lv, x = [None if v is None else parse_whole_number(v) for v in (total_xp, level, xp)]
        except ValueError:
            await ctx.response.send_message(i18n.tr(lang, "levelling.member.bad_number"), ephemeral=True)
            return
        if any(v is not None and v < 0 for v in (total, lv, x)):
            await ctx.response.send_message(i18n.tr(lang, "levelling.member.negative"), ephemeral=True)
            return
        if total is None and lv is None and x is None:
            await ctx.response.send_message(i18n.tr(lang, "levelling.member.need_value"), ephemeral=True)
            return
        if total is not None and (lv is not None or x is not None):
            await ctx.response.send_message(i18n.tr(lang, "levelling.member.conflict"), ephemeral=True)
            return

        await ctx.response.defer(ephemeral=True)
        cfg = await db.db_get_levelling_config(ctx.guild_id)
        formula = _formula_of(cfg)

        def work(current_total: int) -> int:
            if total is not None:
                return total
            at = lv if lv is not None else formula.level_for(current_total)
            return formula.boundary(at) + (x or 0)

        try:
            async with _lock_for(ctx.guild_id, user.id):
                ud = await db.db_get_level_user(ctx.guild_id, user.id)
                new_total = await _compute(formula, work, ud["total_xp"])
                if new_total > MAX_TOTAL_XP:
                    raise TotalTooLarge
                new_level, new_xp = await _compute(formula, formula.position, new_total)
                await db.db_update_level_user(ctx.guild_id, user.id, new_xp, new_level, new_total)
        except LevelOutOfRange as e:
            await ctx.followup.send(i18n.tr(lang, "levelling.member.out_of_range", limit=f"{e.limit:,}" if e.limit is not None else f"{MAX_TABLE_LEVELS:,}"), ephemeral=True)
            return
        except TotalTooLarge:
            await ctx.followup.send(i18n.tr(lang, "levelling.member.too_large"), ephemeral=True)
            return
        spawn_task(_update_first_place_role(ctx.guild_id))

        await ctx.followup.send(
            i18n.tr(
                lang, "levelling.member.set", user=user.mention, level=f"{new_level:,}",
                xp=f"{new_xp:,}", total=f"{new_total:,}"
            ),
            ephemeral=True, allowed_mentions=AllowedMentions.none()
        )

    @member_group.command(name="addxp", description="Give a member XP (a negative amount takes XP away)")
    @_manager
    @describe(user="Member to change", amount="XP to add, or a negative number to remove")
    async def level_member_add(self, ctx: Interaction, user: User, amount: str):
        lang = await i18n.get_user_language(ctx.user.id)
        try:
            delta = parse_whole_number(amount)
        except ValueError:
            await ctx.response.send_message(i18n.tr(lang, "levelling.member.bad_number"), ephemeral=True)
            return
        cfg = await db.db_get_levelling_config(ctx.guild_id)
        if not cfg["enabled"]:
            await ctx.response.send_message(i18n.tr(lang, "levelling.disabled"), ephemeral=True)
            return

        await ctx.response.defer(ephemeral=True)
        try:
            await award_xp(ctx.guild_id, user.id, delta, ctx.channel, user, "admin")
        except TotalTooLarge:
            await ctx.followup.send(i18n.tr(lang, "levelling.member.too_large"), ephemeral=True)
            return
        ud = await get_level_user(ctx.guild_id, user.id)
        await ctx.followup.send(
            i18n.tr(
                lang, "levelling.member.added", user=user.mention, xp=f"{delta:,}",
                level=f"{ud['level']:,}", total=f"{ud['total_xp']:,}"
            ),
            ephemeral=True, allowed_mentions=AllowedMentions.none()
        )

    @member_group.command(name="reset", description="Reset a member's XP and level to zero")
    @_manager
    @describe(user="Member to reset")
    async def level_member_reset(self, ctx: Interaction, user: User):
        await db.db_reset_level_user(ctx.guild_id, user.id)
        await ctx.response.send_message(await i18n.t(ctx.user.id, "levelling.member.reset", user=user.mention), ephemeral=True, allowed_mentions=AllowedMentions.none())

    @member_group.command(name="swapxp", description="Swap two members' XP and level data")
    @_manager
    @describe(user1="First member", user2="Second member")
    async def level_member_swap(self, ctx: Interaction, user1: User, user2: User):
        cfg = await db.db_get_levelling_config(ctx.guild_id)
        formula = _formula_of(cfg)
        first, second = sorted((user1.id, user2.id))
        async with _lock_for(ctx.guild_id, first), _lock_for(ctx.guild_id, second):
            u1 = await db.db_get_level_user(ctx.guild_id, user1.id)
            u2 = await db.db_get_level_user(ctx.guild_id, user2.id)
            ts1, ts2 = u1.get("last_message_ts", 0), u2.get("last_message_ts", 0)
            t1, t2 = u1["total_xp"], u2["total_xp"]
            (lv1, xp1, _), (lv2, xp2, _) = await _compute(formula, _derive_all, formula, [t2, t1])
            await db.db_update_level_user(ctx.guild_id, user1.id, xp1, lv1, t2, ts1)
            await db.db_update_level_user(ctx.guild_id, user2.id, xp2, lv2, t1, ts2)

        spawn_task(_update_first_place_role(ctx.guild_id))

        await ctx.response.send_message(
            await i18n.t(ctx.user.id, "levelling.member.swapped", user1=user1.mention, level1=f"{lv1:,}", xp1=f"{t2:,}", user2=user2.mention, level2=f"{lv2:,}", xp2=f"{t1:,}"),
            ephemeral=True, allowed_mentions=AllowedMentions.none()
        )

    @data_group.command(name="import", description="Import levelling data from a CSV, TSV or JSON file")
    @_manager
    @describe(
        file="A file with a user_id column and total_xp and/or level/xp columns",
        mode="keep: a file's levels mean what they say under this server's formula. rescale: they came from source_formula",
        source_formula="For rescale, if the file has no total_xp: the formula its levels came from"
    )
    @app_commands.choices(mode=IMPORT_MODE.choices)
    async def level_data_import(self, ctx: Interaction, file: Attachment, mode: str = None, source_formula: str = None):
        mode = IMPORT_MODE.resolve(mode) or "keep"
        lang = await i18n.get_user_language(ctx.user.id)
        if file.size > MAX_FILE_BYTES:
            await ctx.response.send_message(i18n.tr(lang, "levelling.import.too_big", limit=MAX_FILE_BYTES // (1024 * 1024)), ephemeral=True)
            return

        source = None
        if source_formula:
            try:
                source = parse_formula(source_formula)
            except FormulaError as e:
                await ctx.response.send_message(
                    i18n.tr(lang, "levelling.import.bad_source", error=i18n.tr(lang, e.key, **e.fmt)), ephemeral=True)
                return

        await ctx.response.defer(ephemeral=True)
        try:
            parsed = await asyncio.to_thread(parse_import, await file.read(), file.filename)
        except ImportFileError as e:
            await ctx.followup.send(i18n.tr(lang, e.key, **e.fmt), ephemeral=True)
            return

        rescale = mode == "rescale"
        if rescale and source is None and not parsed.has_total:
            await ctx.followup.send(i18n.tr(lang, "levelling.import.rescale_needs_total"), ephemeral=True)
            return

        cfg = await db.db_get_levelling_config(ctx.guild_id)
        done, failed = await asyncio.to_thread(resolve_rows, parsed.rows, _formula_of(cfg), rescale=rescale, source=source)
        saved = await _save_resolved(ctx.guild_id, done)

        lines = [i18n.tr(lang, "levelling.import.done.one" if saved == 1 else "levelling.import.done.other", count=saved, format=parsed.fmt.upper())]
        if parsed.problem_count:
            lines.append(i18n.tr(lang, "levelling.import.skipped", count=parsed.problem_count))
            lines += [f"· {i18n.tr(lang, p.key, line=p.line, **p.fmt)}" for p in parsed.problems]
            if parsed.problem_count > len(parsed.problems):
                lines.append(i18n.tr(lang, "levelling.import.more", count=parsed.problem_count - len(parsed.problems)))
        lines += _unresolved_lines(lang, failed)
        await ctx.followup.send("\n".join(lines), ephemeral=True)

    @data_group.command(name="export", description="Export every member's levelling data as a CSV file")
    @_manager
    async def level_data_export(self, ctx: Interaction):
        lang = await i18n.get_user_language(ctx.user.id)
        await ctx.response.defer(ephemeral=True)
        guild = ctx.guild

        entries = [data for _, data in await db.db_get_leaderboard(guild.id)]
        if not entries:
            await ctx.followup.send(i18n.tr(lang, "levelling.export.empty"), ephemeral=True)
            return
        formula = _formula_of(await db.db_get_levelling_config(guild.id))
        derived = await _compute(formula, _derive_all, formula, [data["total_xp"] for data in entries])

        rows, rank = [], 0
        for data, (level, xp, _) in zip(entries, derived):
            member = guild.get_member(data["user_id"])
            if member is not None:
                rank += 1
            rows.append(ExportRow(
                user_id=data["user_id"], username=member.name if member else "", level=level, xp=xp,
                total_xp=data["total_xp"], rank=rank if member else None
            ))

        content, filename = await asyncio.to_thread(build_csv, rows), f"levels-{guild.id}.csv"
        if len(content) > guild.filesize_limit:
            content, filename = await asyncio.to_thread(gzip.compress, content), filename + ".gz"
        await ctx.followup.send(
            i18n.tr(lang, "levelling.export.done.one" if len(rows) == 1 else "levelling.export.done.other", count=len(rows)),
            file=File(BytesIO(content), filename=filename), ephemeral=True
        )

    @data_group.command(name="arcanesync", description="Import XP data from the Arcane bot's leaderboard")
    @_manager
    @describe(
        pages="Pages to fetch (100 users/page, max 10)",
        mode="rescale (default): Arcane's levels become lifetime XP under Arcane's formula, then re-level under this server's. keep: levels as they are",
        grant_achievement_xp="Also give each synced member the XP of achievements they hold",
        announce_level_ups="Announce level-ups caused by achievement XP"
    )
    @app_commands.choices(mode=IMPORT_MODE.choices)
    async def level_data_arcane_sync(self, ctx: Interaction, pages: int = 1, mode: str = None, grant_achievement_xp: bool = True, announce_level_ups: bool = False):
        mode = IMPORT_MODE.resolve(mode) or "rescale"
        lang = await i18n.get_user_language(ctx.user.id)
        run = partial(self._arcane_sync, gid=ctx.guild_id, guild=ctx.guild, channel=ctx.channel, lang=lang, pages=min(max(1, pages), 10), mode=mode, grant=grant_achievement_xp, announce=announce_level_ups)
        await ctx.response.send_modal(_ArcaneTokenModal(lang, run, required=not ARCANE_MIGRATION_TOKEN))

    async def _arcane_sync(self, inter: Interaction, token: str, *, gid: int, guild: Guild, channel, lang: str, pages: int, mode: str, grant: bool, announce: bool):
        await inter.response.defer(ephemeral=True)
        token = token or ARCANE_MIGRATION_TOKEN
        if not token:
            await inter.followup.send(i18n.tr(lang, "levelling.arcane.no_token"), ephemeral=True)
            return

        rows, errors = await fetch_arcane_leaderboard(gid, token, pages, lang)
        cfg = await db.db_get_levelling_config(gid)
        done, failed = await asyncio.to_thread(resolve_rows, rows, _formula_of(cfg), rescale=mode == "rescale", source=parse_formula(ARCANE_FORMULA))
        synced = await _save_resolved(gid, done)
        synced_uids = [r.user_id for r in done]

        msg = i18n.tr(lang, "levelling.arcane.synced.one" if synced == 1 else "levelling.arcane.synced.other", count=synced)
        extra = _unresolved_lines(lang, failed)
        if extra:
            msg += "\n" + "\n".join(extra)

        if grant and synced_uids:
            ach_xp_total = 0
            users_with_ach_xp = 0

            for uid in synced_uids:
                user_achievements = await db.db_get_user_achievements(gid, uid)
                if not user_achievements:
                    continue

                user_ach_xp = 0
                for aid in user_achievements:
                    ach_def = await db.db_get_achievement_def(gid, aid)
                    if ach_def is not None:
                        user_ach_xp += ach_def.get("xp_reward", 0) or 0

                if user_ach_xp <= 0:
                    continue

                await award_xp(gid, uid, user_ach_xp, channel if announce else None, guild.get_member(uid), "achievement_sync")
                ach_xp_total += user_ach_xp
                users_with_ach_xp += 1

            msg += "\n" + i18n.tr(
                lang, "levelling.arcane.achievement_xp.one" if users_with_ach_xp == 1 else "levelling.arcane.achievement_xp.other",
                count=users_with_ach_xp, xp=ach_xp_total
            )

        if errors:
            msg += "\n\n" + i18n.tr(lang, "levelling.arcane.errors") + "\n" + "\n".join(f"· {e}" for e in errors)

        await inter.followup.send(msg, ephemeral=True)

    @data_group.command(name="resetall", description="Reset all XP data for this server")
    @_manager
    async def level_data_resetall(self, ctx: Interaction):
        count = await db.db_reset_all_level_users(ctx.guild_id)
        await ctx.response.send_message(await i18n.t(ctx.user.id, "levelling.data.reset_all.one" if count == 1 else "levelling.data.reset_all.other", count=count), ephemeral=True)

    @commands.Cog.listener()
    async def on_message(self, message: Message):
        if message.author.id == self.bot.user.id:
            return
        await process_message_xp(message)

    @commands.Cog.listener()
    async def on_member_join(self, member: Member):
        if not member.bot:
            await restore_reward_roles(member)

    @commands.Cog.listener()
    async def on_raw_reaction_add(self, payload: RawReactionActionEvent):
        if not payload.guild_id:
            return
        await db.db_ensure_levelling(payload.guild_id)
        guild = self.bot.get_guild(payload.guild_id)
        member = guild.get_member(payload.user_id) if guild else None
        if member and not member.bot:
            channel = self.bot.get_channel(payload.channel_id) or await self.bot.fetch_channel(payload.channel_id)
            await process_reaction_xp(payload.guild_id, payload.user_id, channel, member)

    @commands.Cog.listener()
    async def on_voice_state_update(self, member: Member, before, after):
        guild_id, user_id = member.guild.id, member.id
        VOICE_TRACKING.setdefault(guild_id, {})
        if before.channel is None and after.channel is not None:
            VOICE_TRACKING[guild_id][user_id] = datetime.now()
        elif before.channel is not None and after.channel is None:
            if user_id in VOICE_TRACKING[guild_id]:
                await grant_voice_stuff(self.bot, before, guild_id, user_id, member)

    @tasks.loop(minutes=5)
    async def voice_xp_tick(self):
        now = datetime.now()

        for gid in list(VOICE_TRACKING.keys()):
            guild = self.bot.get_guild(gid)
            if not guild:
                continue

            await db.db_ensure_levelling(gid)

            cfg = await db.db_get_levelling_config(gid)
            vc_cfg = cfg["xp_config"]["voice"]

            for uid in list(VOICE_TRACKING[gid].keys()):
                member = guild.get_member(uid)
                if not member or not member.voice or not member.voice.channel:
                    VOICE_TRACKING[gid].pop(uid, None)
                    continue

                join_time = VOICE_TRACKING[gid][uid]
                elapsed = (now - join_time).total_seconds() / 60.0
                VOICE_TRACKING[gid][uid] = now

                await db.db_update_progress(gid, uid, "voice_minutes", elapsed)
                self.bot.dispatch("achievement_check", gid, uid)

                if cfg["enabled"] and vc_cfg["enabled"]:
                    vc = member.voice
                    mult = 1.0

                    if vc.self_mute or vc.mute:
                        mult *= vc_cfg.get("muted_multiplier", 0.5)
                    if vc.self_deaf or vc.deaf:
                        mult *= vc_cfg.get("deafened_multiplier", 0.0)
                    if vc_cfg.get("afk_no_xp") and guild.afk_channel and vc.channel.id == guild.afk_channel.id:
                        mult = 0.0

                    if vc_cfg.get("require_others"):
                        others = [m for m in vc.channel.members if not m.bot and m.id != uid]
                        if not others:
                            mult = 0.0

                    if vc.channel.id in vc_cfg.get("blacklisted_channels", []):
                        mult = 0.0

                    if mult > 0:
                        await process_voice_xp(gid, uid, elapsed * mult, member, vc.channel)


async def setup(bot: commands.Bot):
    await bot.add_cog(LevellingCog(bot))
