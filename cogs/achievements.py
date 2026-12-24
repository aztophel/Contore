from __future__ import annotations

import logging
import asyncio
import json
import re
from datetime import datetime
from io import BytesIO
from typing import Callable, Union

from discord import AllowedMentions, Attachment, ButtonStyle, Embed, File, Guild, Interaction, Member, Message, Role, User
from discord.abc import GuildChannel, Messageable
from discord.app_commands import Group, checks, allowed_contexts, choices, command, default_permissions, describe, guild_only
from discord.ext import commands
from discord.ui import Button, View, button
from discord.utils import MISSING

import core.db as db
from cogs.levelling import award_xp, get_level_user
from config import OWNER_ID, PERMS
from core import i18n
from core.choices import ChoiceSet
from core.discord_utils import GUILD, GUILD_INSTALL, VALID_SLASH_COMMAND_NAME, get_highest_role
from core.emoji import custom_hash
from core.imaging import generate_generic_leaderboard_card
from core.text import cmd_mention
from core.permissions import is_owner
from core.rarity import RARITY_COLORS, RARITY_EMOJI
from core.views import SimplePageView
from core.scheduling import spawn_task

log = logging.getLogger(__name__)

RARITY = ChoiceSet(("COMMON", "UNCOMMON", "RARE", "EPIC", "LEGENDARY", "MYTHIC"))
RARITY_FILTER = ChoiceSet(("All", *RARITY.keys))
AUTOMATION_TRIGGER = ChoiceSet(("messages", "reactions", "voice_minutes", "role", "message", "command", "level", "xp"))
CONDITION_TRIGGER = ChoiceSet(("messages", "reactions", "voice_minutes", "role", "level", "xp", "custom"))
MATCH_TYPE = ChoiceSet(("contains", "exact", "starts_with", "ends_with", "regex"))
GATE = ChoiceSet(("AND", "OR", "XOR", "XAND"))
ROLE_ACTION = ChoiceSet(("Add", "Remove"))
PRESET = ChoiceSet(("Engagement Pack", "Levelling Pack", "Role-Based Pack", "Voice Activity Pack", "Pokémon Pack"))

_VALID_GATES = { "AND", "OR", "XOR", "XAND", "NOT" }
_RUNTIME_TYPES = { "message", "command" }
_STATIC_TYPES = { "messages", "reactions", "voice_minutes", "role", "level", "xp", "custom", "gate", "achievement" }
_BUILTIN_METRICS = { "messages_sent", "reactions_added", "voice_minutes" }

_MATCH_DESC = {
    "contains": "contains",
    "exact": "exactly matches",
    "starts_with": "starts with",
    "ends_with": "ends with",
    "regex": "matches the regex"
}

_ROLE_MENTION_RE = re.compile(r"<@&(\d+)>")


ACHIEVEMENT_PRESETS: dict[str, list[dict]] = {
    "Engagement Pack": [
        { "achievement_id": "casual_typer", "name": "Casual Typer", "icon": "📝", "points": 10, "rarity": "COMMON", "trigger": { "type": "messages", "count": 100 }},
        { "achievement_id": "yapper_aspirant", "name": "Yapper Aspirant", "icon": "⌨️", "points": 25, "rarity": "RARE", "trigger": { "type": "messages", "count": 1000 }},
        { "achievement_id": "seasoned_chatter", "name": "Seasoned Chatter", "icon": "💎", "points": 50, "rarity": "EPIC", "trigger": { "type": "messages", "count": 5000 }},
        { "achievement_id": "spam_sovereign", "name": "Spam Sovereign", "icon": "👑", "points": 100, "rarity": "LEGENDARY", "trigger": { "type": "messages", "count": 10000 }},
        { "achievement_id": "professional_yapper", "name": "Professional Yapper", "icon": "🗣️", "points": 200, "rarity": "MYTHIC", "trigger": { "type": "messages", "count": 100000 }},
        { "achievement_id": "give_or_take", "name": "Give or Take", "icon": "👍", "points": 10, "rarity": "COMMON", "trigger": { "type": "reactions", "count": 10 }},
        { "achievement_id": "true_star", "name": "True Star", "icon": "⭐", "points": 25, "rarity": "UNCOMMON", "trigger": { "type": "reactions", "count": 100 }},
        { "achievement_id": "mmm_im_lovin_it", "name": "Mmm I'm Lovin' It", "icon": "🍔", "points": 50, "rarity": "EPIC", "trigger": { "type": "reactions", "count": 500 }},
        { "achievement_id": "this_girl_is_on_fire", "name": "This Girl Is On Fire", "icon": "🔥", "points": 100, "rarity": "LEGENDARY", "trigger": { "type": "reactions", "count": 1000 }}
    ],
    "Voice Activity Pack": [
        { "achievement_id": "still_shy", "name": "Still Shy", "icon": "🤫", "points": 5, "rarity": "COMMON", "trigger": { "type": "voice_minutes", "minutes": 10 }},
        { "achievement_id": "chatty", "name": "Chatty", "icon": "🎶", "points": 15, "rarity": "UNCOMMON", "trigger": { "type": "voice_minutes", "minutes": 60 }},
        { "achievement_id": "talk_the_talk_walk_the_walk", "name": "Talk the Talk, Walk the Walk", "icon": "🎧", "points": 25, "rarity": "RARE", "trigger": { "type": "voice_minutes", "minutes": 180 }},
        { "achievement_id": "all_nighter", "name": "All Nighter", "icon": "🌙", "points": 50, "rarity": "EPIC", "trigger": { "type": "voice_minutes", "minutes": 720 }},
        { "achievement_id": "who_needs_sleep", "name": "Who Needs Sleep?", "icon": "☕", "points": 100, "rarity": "LEGENDARY", "trigger": { "type": "voice_minutes", "minutes": 1440 }}
    ],
    "Levelling Pack": [
        { "achievement_id": "getting_started", "name": "Getting Started", "icon": "🔰", "points": 10, "rarity": "COMMON", "trigger": { "type": "level", "level": 5 }},
        { "achievement_id": "quarter_century", "name": "Quarter Century", "icon": "🔥", "points": 30, "rarity": "UNCOMMON", "trigger": { "type": "level", "level": 25 }},
        { "achievement_id": "halfway_to_legend", "name": "Halfway to Legend", "icon": "⭐", "points": 60, "rarity": "EPIC", "trigger": { "type": "level", "level": 50 }},
        { "achievement_id": "centurion", "name": "Centurion", "icon": "💯", "points": 150, "rarity": "LEGENDARY", "trigger": { "type": "level", "level": 100 }}
    ]
}


def _rarity_label(lang: str, rarity: str) -> str:
    return i18n.tr(lang, f"achievements.rarity.{rarity.lower()}") if rarity in RARITY_COLORS else rarity


def _match_desc(lang: str, match_type: str) -> str:
    return i18n.tr(lang, f"achievements.match.{match_type}") if match_type in _MATCH_DESC else ""


def _display_metric_name(metric: str) -> str:
    return metric.replace("_", " ").title()


def _has_runtime_trigger(cond: dict) -> bool:
    t = cond.get("type")
    if t in _RUNTIME_TYPES:
        return True
    if t == "gate":
        return any(_has_runtime_trigger(c) for c in cond.get("conditions", []))
    return False


def _child_path(path: str, index: int) -> str:
    return f"{path}.{index}" if path else str(index)


def _runtime_counter_key(achievement_id: str, path: str = "") -> str:
    return "a_" + achievement_id + (("#" + path) if path else "")


def _iter_runtime_leaves(cond: dict, path: str = ""):
    t = cond.get("type")
    if t in _RUNTIME_TYPES:
        yield path, cond
    elif t == "gate":
        for i, child in enumerate(cond.get("conditions", [])):
            yield from _iter_runtime_leaves(child, _child_path(path, i))


def _as_int(value) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _content_matches(leaf: dict, content: str) -> bool:
    content_match = leaf.get("content_match")
    if content_match is None:
        return True
    match_type = leaf.get("match_type", "contains")
    content = content or ""
    lowered, needle = content.lower(), str(content_match).lower()
    if match_type == "contains":
        return needle in lowered
    if match_type == "exact":
        return lowered.strip() == needle.strip()
    if match_type == "starts_with":
        return lowered.startswith(needle)
    if match_type == "ends_with":
        return lowered.endswith(needle)
    if match_type == "regex":
        try:
            return bool(re.search(str(content_match), content))
        except re.error:
            return False
    return False


def _runtime_leaf_matches(leaf: dict, message: Message, bot_user_id: int | None) -> bool:
    t = leaf.get("type")
    if t == "message" and message.author.id == bot_user_id:
        return False
    if _as_int(leaf.get("user_id")) != message.author.id:
        return False
    if t == "command":
        interaction = message._interaction
        if interaction is None:
            return False
        command = leaf.get("command")
        if command is not None and interaction.name.lower() != str(command).lower():
            return False
    return _content_matches(leaf, message.content)


def _runtime_leaf_targets(leaf: dict, message: Message) -> list[int]:
    if leaf.get("type") == "message":
        return [u.id for u in message.mentions]
    metadata = message.interaction_metadata
    if metadata is not None:
        return [metadata.user.id]
    if message._interaction is not None:
        return [message._interaction.user.id]
    return []


async def _clear_runtime_progress(guild_id: int, user_id: int, achievement_id: str):
    prog = await db.db_get_all_progress(guild_id, user_id)
    prefix = "a_" + achievement_id + "#"
    keys = {"a_" + achievement_id, *(k for k in list(prog) if k.startswith(prefix))}
    for key in keys:
        await db.db_delete_progress_metric(guild_id, user_id, key)


async def evaluate_condition_tree(cond: dict, guild_id: int, user_id: int, context: dict = None, _path: str = "") -> bool:
    if context is None:
        context = {}

    t = cond.get("type", "")
    if t == "gate":
        gate = cond.get("gate", "AND").upper()
        children = cond.get("conditions", [])
        results = [await evaluate_condition_tree(c, guild_id, user_id, context, _child_path(_path, i)) for i, c in enumerate(children)]
        if not results:
            return False

        if gate == "AND":
            return all(results)
        if gate == "OR":
            return any(results)
        if gate == "XOR":
            return results.count(True) == 1
        if gate == "XAND":
            return len(set(results)) == 1
        if gate == "NOT":
            return not results[0]

        return False

    if t in _RUNTIME_TYPES:
        hits = context.get("runtime_hits")
        if hits is None:
            return False
        required = cond.get("count")
        if _path == "" and required is None:
            return bool(hits.get(_path))
        counter = await db.db_get_progress(guild_id, user_id, _runtime_counter_key(context.get("achievement_id", ""), _path))
        return counter >= (required or 1)

    prog = await db.db_get_all_progress(guild_id, user_id)
    if t == "messages":
        return prog.get("messages_sent", 0) >= cond.get("count", 0)
    if t == "reactions":
        return prog.get("reactions_added", 0) >= cond.get("count", 0)
    if t == "voice_minutes":
        return prog.get("voice_minutes", 0) >= cond.get("minutes", 0)
    if t == "role":
        return any(r.id == cond.get("role_id") for r in (context.get("roles") or []))
    if t == "level":
        ud = await get_level_user(guild_id, user_id)
        return ud.get("level", 0) >= cond.get("level", 0)
    if t == "xp":
        ud = await get_level_user(guild_id, user_id)
        return ud.get("total_xp", 0) >= cond.get("xp", 0)
    if t == "custom":
        return prog.get(cond.get("metric", ""), 0) >= cond.get("count", 0)
    if t == "achievement":
        return await db.db_has_achievement(guild_id, user_id, cond.get("achievement_id", ""))

    return False


def validate_condition_tree(cond: dict, lang: str = i18n.DEFAULT_LANGUAGE) -> tuple[bool, str]:
    valid_types = _STATIC_TYPES | _RUNTIME_TYPES
    t = cond.get("type")
    if t not in valid_types:
        return False, i18n.tr(lang, "achievements.validate.unknown_type", type=t)
    if t == "gate":
        gate = cond.get("gate", "").upper()
        if gate not in _VALID_GATES:
            return False, i18n.tr(lang, "achievements.validate.unknown_gate", gate=gate)
        children = cond.get("conditions", [])

        if not children:
            return False, i18n.tr(lang, "achievements.validate.gate_empty")
        if gate == "NOT" and len(children) != 1:
            return False, i18n.tr(lang, "achievements.validate.not_one_child")

        for child in children:
            ok, err = validate_condition_tree(child, lang)
            if not ok:
                return False, err

    if t == "role" and "role_id" not in cond:
        return False, i18n.tr(lang, "achievements.validate.needs_field", type="role", field="role_id")

    if t == "level" and "level" not in cond:
        return False, i18n.tr(lang, "achievements.validate.needs_field", type="level", field="level")

    if t == "xp" and "xp" not in cond:
        return False, i18n.tr(lang, "achievements.validate.needs_field", type="xp", field="xp")

    if t == "custom" and "metric" not in cond:
        return False, i18n.tr(lang, "achievements.validate.needs_field", type="custom", field="metric")

    if t == "achievement" and "achievement_id" not in cond:
        return False, i18n.tr(lang, "achievements.validate.needs_field", type="achievement", field="achievement_id")

    if t in _RUNTIME_TYPES:
        if _as_int(cond.get("user_id")) is None:
            return False, i18n.tr(lang, "achievements.validate.needs_field", type=t, field="user_id")
        if t == "command" and cond.get("command") is None and cond.get("content_match") is None:
            return False, i18n.tr(lang, "achievements.validate.needs_field", type=t, field="command")
        if t == "message" and cond.get("content_match") is None:
            return False, i18n.tr(lang, "achievements.validate.needs_field", type=t, field="content_match")

    return True, ""


def _fmt_condition_tree(cond: dict, depth: int = 0, lang: str = i18n.DEFAULT_LANGUAGE) -> str:
    indent = "  " * depth
    t = cond.get("type", "?")
    if t == "gate":
        gate = cond.get("gate", "AND")
        children = cond.get("conditions", [])
        lines = [f"{indent}**{gate}** ("] + [_fmt_condition_tree(c, depth + 1, lang) for c in children] + [f"{indent})"]
        return "\n".join(lines)
    return indent + get_condition_description(cond, lang)


def get_condition_description(trigger: dict, lang: str = i18n.DEFAULT_LANGUAGE) -> str:
    if trigger is None:
        return i18n.tr(lang, "achievements.cond.unachievable")

    t = trigger.get("type")
    if t == "gate":
        gate = trigger.get("gate", "AND")
        children = trigger.get("conditions", [])
        descs = [get_condition_description(c, lang) for c in children]
        if gate == "NOT":
            return f"NOT ({descs[0]})" if descs else i18n.tr(lang, "achievements.cond.not_nothing")
        return f"({f' **{gate.upper()}** '.join(descs)})"
    if t == "messages":
        n = trigger.get("count", 0)
        return i18n.tr(lang, "achievements.cond.messages.one" if n == 1 else "achievements.cond.messages.other", count=n)
    if t == "reactions":
        n = trigger.get("count", 0)
        return i18n.tr(lang, "achievements.cond.reactions.one" if n == 1 else "achievements.cond.reactions.other", count=n)
    if t == "voice_minutes":
        n = trigger.get("minutes", 0)
        return i18n.tr(lang, "achievements.cond.voice_minutes.one" if n == 1 else "achievements.cond.voice_minutes.other", minutes=n)
    if t == "role":
        return i18n.tr(lang, "achievements.cond.role", role=trigger.get("role_id", 0))
    if t == "level":
        return i18n.tr(lang, "achievements.cond.level", level=trigger.get("level", 0))
    if t == "xp":
        return i18n.tr(lang, "achievements.cond.xp", xp=trigger.get("xp", 0))
    if t == "custom":
        return i18n.tr(lang, "achievements.cond.custom", count=trigger.get("count", 0), metric=_display_metric_name(trigger.get("metric", "?")))
    if t == "message":
        key = "achievements.cond.message_count" if trigger.get("count") else "achievements.cond.message"
        return i18n.tr(
            lang, key, user=trigger.get("user_id", 0), content=trigger.get("content_match", ""),
            match=trigger.get("match_type", "contains"), count=trigger.get("count")
        )
    if t == "command":
        has_count, has_match = bool(trigger.get("count")), bool(trigger.get("content_match"))
        key = {
            (False, False): "achievements.cond.command",
            (True, False): "achievements.cond.command_count",
            (False, True): "achievements.cond.command_match",
            (True, True): "achievements.cond.command_count_match"
        }[has_count, has_match]
        return i18n.tr(
            lang, key, user=trigger.get("user_id", 0), command=trigger.get("command", "UNKNOWN"),
            count=trigger.get("count"), match=_match_desc(lang, trigger.get("match_type", "contains")),
            content=trigger.get("content_match")
        )
    if t == "achievement":
        return i18n.tr(lang, "achievements.cond.achievement", id=trigger.get("achievement_id", "?"))
    return i18n.tr(lang, "achievements.cond.unknown")


def _leaf_progress(cond: dict, achievement_id: str, progress: dict, level_data: dict, roles: list, user_achievements: dict, path: str = "") -> tuple[float, float] | None:
    t = cond.get("type")
    if t == "messages":
        return progress.get("messages_sent", 0), cond.get("count", 0)
    if t == "reactions":
        return progress.get("reactions_added", 0), cond.get("count", 0)
    if t == "voice_minutes":
        return progress.get("voice_minutes", 0), cond.get("minutes", 0)
    if t == "custom":
        return progress.get(cond.get("metric", ""), 0), cond.get("count", 0)
    if t == "level":
        return level_data.get("level", 0), cond.get("level", 0)
    if t == "xp":
        return level_data.get("total_xp", 0), cond.get("xp", 0)
    if t == "role":
        has_role = any(r.id == cond.get("role_id") for r in roles)
        return (1, 1) if has_role else (0, 1)
    if t in _RUNTIME_TYPES and (cond.get("count") is not None or path):
        return progress.get(_runtime_counter_key(achievement_id, path), 0), cond.get("count") or 1
    if t == "achievement":
        has = cond.get("achievement_id") in (user_achievements or {})
        return (1, 1) if has else (0, 1)
    return None


def _condition_progress_percent(cond: dict, achievement_id: str, progress: dict, level_data: dict, roles: list, user_achievements: dict, path: str = "") -> float | None:
    if cond.get("type") == "gate":
        gate = cond.get("gate", "AND").upper()
        percents = [
            _condition_progress_percent(c, achievement_id, progress, level_data, roles, user_achievements, _child_path(path, i))
            for i, c in enumerate(cond.get("conditions", []))
        ]
        percents = [p for p in percents if p is not None]
        if not percents:
            return None
        if gate in ("AND", "XAND"):
            return min(percents)
        if gate in ("OR", "XOR"):
            return max(percents)
        return None

    leaf = _leaf_progress(cond, achievement_id, progress, level_data, roles, user_achievements, path)
    if leaf is None:
        return None
    current, required = leaf
    if required <= 0:
        return None
    return min(100.0, (current / required) * 100)


async def _sync_achievement_roles(guild: Guild, user_id: int, guild_id: int, extra_reward_role_ids: set[int] | None = None):
    member = guild.get_member(user_id)
    if not member:
        return

    all_defs = await db.db_get_achievement_defs(guild_id)
    reward_role_ids: set[int] = set(extra_reward_role_ids or ())
    for d in all_defs:
        reward_role_ids.update(d.get("role_rewards") or [])
    if not reward_role_ids:
        return

    earned = await db.db_get_user_achievements(guild_id, user_id)
    desired: set[int] = set()
    for aid in earned:
        d = await db.db_get_achievement_def(guild_id, aid)
        if d:
            desired.update(d.get("role_rewards") or [])

    current_ids = {r.id for r in member.roles}
    to_add = [r for rid in (desired - current_ids) if (r := guild.get_role(rid))]
    to_remove = [r for rid in ((reward_role_ids & current_ids) - desired) if (r := guild.get_role(rid))]

    reason = await i18n.t_guild(guild_id, "achievements.audit.role_reward")
    try:
        if to_add:
            await member.add_roles(*to_add, reason=reason)
        if to_remove:
            await member.remove_roles(*to_remove, reason=reason)
    except Exception:
        pass


async def grant_achievement(
    bot: commands.Bot, guild_id: int, user_id: int, ach_def: dict, announce_channel: Messageable = None,
    default_channel: Messageable = None, send_function: Callable = None
) -> bool:
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")
    if not await db.db_grant_achievement(guild_id, user_id, ach_def["achievement_id"], timestamp):
        return False

    secret = ach_def.get("secret")
    if announce_channel or secret:
        spawn_task(announce_achievement(bot, announce_channel, guild_id, user_id, ach_def, default_channel, send_function))

    if "xp_reward" in ach_def:
        guild = bot.get_guild(guild_id)
        spawn_task(_grant_achievement_xp(bot, guild_id, user_id, None if secret else (announce_channel or default_channel),
                                                   guild.get_member(user_id) if guild else None, ach_def["xp_reward"]))

    if ach_def.get("role_rewards"):
        guild = bot.get_guild(guild_id)
        if guild:
            spawn_task(_sync_achievement_roles(guild, user_id, guild_id))

    spawn_task(check_automated_achievements(bot, guild_id, user_id, announce_channel or default_channel))
    return True


async def _grant_achievement_xp(bot: commands.Bot, guild_id: int, user_id: int, channel: Union[Messageable, None], member: Union[Member, None], xp_reward: Union[float, int]):
    if not member or not member.bot:
        await award_xp(guild_id, user_id, float(xp_reward), channel, member, "achievement")


def spell_out_role_mentions(text: str | None, guild, lang: str = i18n.DEFAULT_LANGUAGE) -> str | None:
    if not text:
        return text

    def _name(m: re.Match) -> str:
        role = guild.get_role(int(m.group(1))) if guild else None
        return f"**`@{role.name if role else i18n.tr(lang, 'achievements.deleted_role')}`**"
    return _ROLE_MENTION_RE.sub(_name, text)


async def announce_achievement(
    bot: commands.Bot, channel: Messageable, guild_id: int, user_id: int, ach_def: dict,
    default_channel: Messageable, send_function: Callable = None
):
    guild = bot.get_guild(guild_id)
    if not guild:
        return

    member = guild.get_member(user_id)
    if not member:
        member = bot.get_user(user_id)
    if not member:
        return

    secret = ach_def.get("secret")
    lang = await i18n.get_user_language(user_id) if secret else await i18n.get_guild_language(guild_id)

    desc = ach_def.get("description")
    if desc is None and ach_def.get("trigger"):
        desc = get_condition_description(ach_def.get("trigger"), lang)

    rarity = ach_def.get("rarity", "COMMON")
    if secret:
        desc = spell_out_role_mentions(desc, guild, lang)
    embed = Embed(
        title=i18n.tr(lang, "achievements.announce.secret_title" if secret else "achievements.announce.title"),
        description=i18n.tr(lang, "achievements.announce.earned", user=member.mention, icon=ach_def["icon"], name=ach_def["name"]),
        color=RARITY_COLORS.get(rarity, 0x5865F2)
    )
    if desc:
        embed.add_field(name=i18n.tr(lang, "achievements.description"), value=desc, inline=False)

    embed.add_field(name=i18n.tr(lang, "achievements.rarity_title"), value=f"{RARITY_EMOJI.get(rarity, '⚪')} {_rarity_label(lang, rarity)}", inline=True)
    embed.add_field(name=i18n.tr(lang, "achievements.points_title"), value=i18n.tr(lang, "achievements.announce.points", points=ach_def["points"]), inline=True)
    if "xp_reward" in ach_def and ach_def["xp_reward"] and (await db.db_get_levelling_config(guild_id))["enabled"]:
        embed.add_field(name=i18n.tr(lang, "achievements.xp_title"), value=f"+{ach_def['xp_reward']:,}", inline=True)
    role_rewards = ach_def.get("role_rewards") or []
    if role_rewards:
        embed.add_field(
            name=i18n.tr(lang, "achievements.announce.role_rewards.other" if len(role_rewards) > 1 else "achievements.announce.role_rewards.one"),
            value=" ".join(spell_out_role_mentions(f"<@&{r}>", guild, lang) if secret else f"<@&{r}>" for r in role_rewards),
            inline=False
        )
    embed.set_footer(text=i18n.tr(lang, "achievements.announce.total_points", points=await calculate_total_points(guild_id, user_id)))

    if secret:
        try:
            await member.send(f"{member.mention} (`{guild.name}`)", embed=embed)
        except Exception:
            pass
        return

    try:
        if send_function:
            await send_function(member.mention, embed=embed)
        else:
            await channel.send(member.mention, embed=embed)
    except Exception:
        try:
            await default_channel.send(member.mention, embed=embed)
        except Exception:
            try:
                await member.send(member.mention, embed=embed)
            except Exception:
                pass


async def check_automated_achievements(
    bot: commands.Bot, guild_id: int, user_id: int, channel: Messageable = None,
    roles: list[Role] = None, context: dict = None
):
    ach_defs = await db.db_get_achievement_defs(guild_id)
    if not ach_defs:
        return

    if context is None:
        context = {}
    if roles is not None:
        context["roles"] = roles
    if channel is not None:
        context["channel"] = channel
    for ach_def in ach_defs:
        if not ach_def.get("trigger"):
            continue
        if await db.db_has_achievement(guild_id, user_id, ach_def["achievement_id"]):
            continue
        trigger = ach_def.get("trigger")
        if not trigger or _has_runtime_trigger(trigger):
            continue
        if await evaluate_condition_tree(trigger, guild_id, user_id, context):
            default_ch = await get_default_channel(bot, guild_id)
            await grant_achievement(bot, guild_id, user_id, ach_def, channel or default_ch, default_ch)


async def get_default_channel(bot: commands.Bot, guild_id: int):
    cid = await db.db_get_achievement_channel(guild_id)
    if not cid:
        return None
    guild = bot.get_guild(guild_id)
    return guild.get_channel_or_thread(cid) if guild else None


async def _check_runtime_achievement(bot: commands.Bot, message: Message, ach_def: dict):
    guild_id = message.guild.id
    trigger = ach_def["trigger"]
    ach_id = ach_def["achievement_id"]
    leaves = list(_iter_runtime_leaves(trigger))

    hits_by_user: dict[int, dict[str, bool]] = {}
    for path, leaf in leaves:
        if not _runtime_leaf_matches(leaf, message, bot.user.id if bot.user else None):
            continue
        for uid in _runtime_leaf_targets(leaf, message):
            hits_by_user.setdefault(uid, {})[path] = True
    if not hits_by_user:
        return

    default_channel = await get_default_channel(bot, guild_id)
    for uid, hits in hits_by_user.items():
        if await db.db_has_achievement(guild_id, uid, ach_id):
            continue

        for path, leaf in leaves:
            if path in hits and (path or leaf.get("count") is not None):
                await db.db_update_progress(guild_id, uid, _runtime_counter_key(ach_id, path), 1)

        member = message.guild.get_member(uid)
        context = {
            "roles": member.roles if member else [],
            "channel": message.channel,
            "achievement_id": ach_id,
            "runtime_hits": hits
        }
        if await evaluate_condition_tree(trigger, guild_id, uid, context):
            await grant_achievement(bot, guild_id, uid, ach_def, message.channel, default_channel)


async def check_message_achievements(bot: commands.Bot, message: Message):
    if not message.guild:
        return

    ach_defs = await db.db_get_achievement_defs(message.guild.id)
    for ach_def in ach_defs or []:
        trigger = ach_def.get("trigger")
        if not trigger or not _has_runtime_trigger(trigger):
            continue
        try:
            await _check_runtime_achievement(bot, message, ach_def)
        except Exception:
            log.exception("Runtime achievement check failed for %r", ach_def.get("achievement_id"))


async def calculate_total_points(guild_id: int, user_id: int) -> int:
    achievements = await db.db_get_user_achievements(guild_id, user_id)
    total = 0
    for aid in achievements:
        d = await db.db_get_achievement_def(guild_id, aid)
        if d:
            total += d["points"]
    return total


async def calculate_total_points_from_achievements(achievements: list[str], guild_id: int) -> int:
    total = 0
    for aid in achievements:
        d = await db.db_get_achievement_def(guild_id, aid)
        if d:
            total += d["points"]
    return total


async def scan_guild_achievements(bot: commands.Bot, guild_id: int, *, announce=True, auto_apply=False, on_progress=None, concurrency=25):
    guild = bot.get_guild(guild_id)
    if not guild:
        return { "error": "guild_not_found", "checked": 0, "granted": 0, "grants": {}, "applied": auto_apply }
    if not guild.chunked:
        await guild.chunk(cache=True)

    ach_defs = await db.db_get_achievement_defs(guild_id)
    checkable = [d for d in ach_defs if d.get("trigger") and not _has_runtime_trigger(d["trigger"])]
    if not checkable:
        return { "checked": 0, "granted": 0, "grants": {}, "applied": auto_apply }

    default_channel = await get_default_channel(bot, guild_id)
    members = [m for m in guild.members if not m.bot]
    checked = granted = 0
    grants: dict[int, list[dict]] = {}
    lock, sem = asyncio.Lock(), asyncio.Semaphore(concurrency)

    async def _check_member(member: Member):
        nonlocal checked, granted
        context = { "roles": member.roles }
        local: list[dict] = []
        async with sem:
            for ach_def in checkable:
                try:
                    if await db.db_has_achievement(guild_id, member.id, ach_def["achievement_id"]):
                        continue
                    if not await evaluate_condition_tree(ach_def["trigger"], guild_id, member.id, context):
                        continue
                    if not auto_apply or await grant_achievement(bot, guild_id, member.id, ach_def, default_channel if announce else None, default_channel):
                        local.append(ach_def)
                except Exception:
                    pass
        async with lock:
            checked += 1
            granted += len(local)
            if local:
                grants[member.id] = local
            if on_progress:
                await on_progress(checked, len(members))

    await asyncio.gather(*(_check_member(m) for m in members))
    return { "checked": checked, "granted": granted, "grants": grants, "applied": auto_apply }


async def apply_scanned_grants(bot: commands.Bot, guild_id: int, grants: dict[int, list[dict]], *, announce=True, concurrency=25) -> dict[int, list[dict]]:
    default_channel = await get_default_channel(bot, guild_id)
    done: dict[int, list[dict]] = {}
    sem = asyncio.Semaphore(concurrency)

    async def _grant(user_id: int, ach_def: dict):
        async with sem:
            try:
                if await grant_achievement(bot, guild_id, user_id, ach_def, default_channel if announce else None, default_channel):
                    done.setdefault(user_id, []).append(ach_def)
            except Exception:
                pass

    await asyncio.gather(*(_grant(user_id, d) for user_id, defs in grants.items() for d in defs))
    return done


def scan_result_embed(lang: str, guild: Guild, result: dict) -> Embed:
    applied = result["applied"]
    embed = Embed(title=i18n.tr(lang, "achievements.scan.title" if applied else "achievements.scan.title_preview"), color=0x2ECC71 if applied else 0xF1C40F)
    embed.add_field(name=i18n.tr(lang, "achievements.scan.scanned"), value=f"{result['checked']:,}", inline=True)
    embed.add_field(name=i18n.tr(lang, "achievements.scan.granted" if applied else "achievements.scan.would_grant"), value=f"{result['granted']:,}", inline=True)

    grants = result["grants"]
    if not grants:
        embed.add_field(name=i18n.tr(lang, "achievements.scan.recipients_none"), value=i18n.tr(lang, "achievements.scan.up_to_date"), inline=False)
        return embed
    lines: list[str] = []
    for i, (user_id, defs) in enumerate(grants.items()):
        if i >= 15:
            lines.append(i18n.tr(lang, "achievements.scan.more_users.one" if len(grants) - 15 == 1 else "achievements.scan.more_users.other", count=len(grants) - 15))
            break
        member = guild.get_member(user_id)
        display = member.mention if member else f"<@{user_id}>"
        lines.append(f"{display}: " + ", ".join(f"**{d['name']}**" for d in defs))
    embed.add_field(name=i18n.tr(lang, "achievements.scan.recipients" if applied else "achievements.scan.recipients_preview", count=len(grants)), value="\n".join(lines)[:1024], inline=False)
    if not applied:
        embed.set_footer(text=i18n.tr(lang, "achievements.scan.preview_footer"))
    return embed


class ScanApplyView(View):
    def __init__(self, bot: commands.Bot, guild: Guild, invoker_id: int, lang: str, result: dict, announce: bool):
        super().__init__(timeout=900)
        self.bot, self.guild, self.invoker_id, self.lang, self.result, self.announce = bot, guild, invoker_id, lang, result, announce
        self.message = None
        self.apply_button.label = i18n.tr(lang, "achievements.scan.apply_button", count=result["granted"])

    async def interaction_check(self, interaction: Interaction) -> bool:
        if interaction.user.id == self.invoker_id:
            return True
        await interaction.response.send_message(i18n.tr(self.lang, "achievements.scan.not_yours"), ephemeral=True)
        return False

    @button(style=ButtonStyle.green, emoji="✅")
    async def apply_button(self, interaction: Interaction, _: Button):
        self.apply_button.disabled = True
        await interaction.response.edit_message(content=i18n.tr(self.lang, "achievements.scan.applying", count=self.result["granted"]), view=self)
        self.stop()
        done = await apply_scanned_grants(self.bot, self.guild.id, self.result["grants"], announce=self.announce)
        applied = { **self.result, "grants": done, "granted": sum(len(defs) for defs in done.values()), "applied": True }
        await interaction.edit_original_response(content="", embed=scan_result_embed(self.lang, self.guild, applied), view=None)

    async def on_timeout(self) -> None:
        if self.message is not None:
            try:
                await self.message.edit(view=None)
            except Exception:
                pass


class AchievementsCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    achievement_group = Group(name="achievement", description=".", allowed_contexts=GUILD, allowed_installs=GUILD_INSTALL)

    @achievement_group.command(name="create", description="Create a new achievement")
    @default_permissions(manage_guild=True)
    @guild_only()
    @describe(
        achievement_id="Unique ID for the achievement (no spaces)", name="Display name of the achievement",
        description="Description of the achievement",
        icon="Emoji icon for the achievement", points="Points awarded for this achievement",
        rarity="Rarity level of the achievement", secret="Hide this achievement until earned"
    )
    @choices(rarity=RARITY.choices)
    @checks.has_permissions(manage_guild=True)
    async def achievement_create(
        self, ctx: Interaction, achievement_id: str, name: str, description: str = None,
        icon: str = "🏆", points: int = None,
        rarity: str = "COMMON",
        secret: bool = False
    ):
        rarity = RARITY.resolve(rarity)
        lang = await i18n.get_user_language(ctx.user.id)
        if not ctx.permissions.manage_guild:
            await ctx.response.send_message(i18n.tr(lang, "achievements.need_manage.create"), ephemeral=True)
            return

        if " " in achievement_id:
            await ctx.response.send_message(i18n.tr(lang, "achievements.create.no_spaces"), ephemeral=True)
            return

        if await db.db_get_achievement_def(ctx.guild_id, achievement_id):
            await ctx.response.send_message(i18n.tr(lang, "achievements.create.exists", id=achievement_id), ephemeral=True)
            return

        if points is None:
            points = { "COMMON": 10, "UNCOMMON": 15, "RARE": 25, "EPIC": 50, "LEGENDARY": 100, "MYTHIC": 200 }.get(rarity, 10)

        achievement = {
            "achievement_id": achievement_id, "name": name, "description": description, "icon": icon,
            "points": points, "rarity": rarity, "secret": secret,
            "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")
        }

        await db.db_add_achievement_def(ctx.guild_id, achievement)

        desc = description

        embed = Embed(title=i18n.tr(lang, "achievements.create.title"), color=RARITY_COLORS[rarity])
        embed.add_field(name=i18n.tr(lang, "achievements.id_title"), value=f"`{achievement_id}`", inline=False) \
            .add_field(name=i18n.tr(lang, "achievements.name_title"), value=f"{icon} {name}", inline=True) \
            .add_field(name=i18n.tr(lang, "achievements.rarity_title"), value=f"{RARITY_EMOJI[rarity]} {_rarity_label(lang, rarity)}", inline=True) \
            .add_field(name=i18n.tr(lang, "achievements.points_title"), value=str(points), inline=True) \
            .add_field(name=i18n.tr(lang, "achievements.secret_title"), value=i18n.tr(lang, "achievements.yes" if secret else "achievements.no"), inline=True)
        if desc is not None:
            embed.add_field(name=i18n.tr(lang, "achievements.description"), value=desc, inline=False)

        await ctx.response.send_message(embed=embed)

    @achievement_group.command(name="reorder", description="Change where an achievement appears in achievement lists")
    @default_permissions(manage_guild=True)
    @guild_only()
    @describe(achievement_id="The achievement to move", position="New 1-based position")
    @checks.has_permissions(manage_guild=True)
    async def achievement_reorder(self, ctx: Interaction, achievement_id: str, position: int):
        if not ctx.permissions.manage_guild:
            return
        lang = await i18n.get_user_language(ctx.user.id)
        all_defs = sorted(await db.db_get_achievement_defs(ctx.guild_id), key=lambda d: d.get("sort_order", 10**9))
        idx = next((i for i, d in enumerate(all_defs) if d["achievement_id"] == achievement_id), None)
        if idx is None:
            await ctx.response.send_message(i18n.tr(lang, "achievements.not_found", id=achievement_id), ephemeral=True)
            return
        moved = all_defs.pop(idx)
        new_idx = max(0, min(len(all_defs), position - 1))
        all_defs.insert(new_idx, moved)
        for i, d in enumerate(all_defs):
            await db.db_update_achievement_def(ctx.guild_id, d["achievement_id"], sort_order=i)
        await ctx.response.send_message(i18n.tr(lang, "achievements.reorder.moved", name=moved["name"], position=new_idx + 1), ephemeral=True)

    @achievement_group.command(name="setautomation", description="Set automation trigger for an achievement")
    @default_permissions(manage_guild=True)
    @guild_only()
    @describe(
        achievement_id="The ID of the achievement", trigger_type="What triggers this achievement",
        count="Number required (for messages/reactions)", minutes="Minutes required (for voice)",
        role="Role required (for role-based achievements)", user="User that sends the trigger message (required for on-message achievements)",
        content_match="Text content to match in user message", match_type="How to match the content (defaults to contains)",
        command_name="The name of the command that a user has to use"
    )
    @choices(trigger_type=AUTOMATION_TRIGGER.choices, match_type=MATCH_TYPE.choices)
    @checks.has_permissions(manage_guild=True)
    async def achievement_setautomation(
        self, ctx: Interaction, achievement_id: str,
        trigger_type: str,
        count: int = None, minutes: int = None, role: Role = None, user: User = None,
        content_match: str = None, match_type: str = "contains",
        command_name: str = None
    ):
        trigger_type = AUTOMATION_TRIGGER.resolve(trigger_type)
        match_type = MATCH_TYPE.resolve(match_type)
        lang = await i18n.get_user_language(ctx.user.id)
        if not ctx.permissions.manage_guild:
            await ctx.response.send_message(i18n.tr(lang, "achievements.need_manage.generic"), ephemeral=True)
            return

        ach_def = await db.db_get_achievement_def(ctx.guild_id, achievement_id)
        if not ach_def:
            await ctx.response.send_message(i18n.tr(lang, "achievements.not_found", id=achievement_id), ephemeral=True)
            return

        trigger = { "type": trigger_type }
        trigger_desc = ""

        if trigger_type == "messages":
            if not count:
                await ctx.response.send_message(i18n.tr(lang, "achievements.auto.need_count", type="messages"), ephemeral=True)
                return
            trigger["count"] = count
            trigger_desc = i18n.tr(lang, "achievements.auto.messages.one" if count == 1 else "achievements.auto.messages.other", count=count)

        elif trigger_type == "reactions":
            if not count:
                await ctx.response.send_message(i18n.tr(lang, "achievements.auto.need_count", type="reactions"), ephemeral=True)
                return
            trigger["count"] = count
            trigger_desc = i18n.tr(lang, "achievements.auto.reactions.one" if count == 1 else "achievements.auto.reactions.other", count=count)

        elif trigger_type == "voice_minutes":
            if not minutes:
                await ctx.response.send_message(i18n.tr(lang, "achievements.auto.need_minutes"), ephemeral=True)
                return
            trigger["minutes"] = minutes
            trigger_desc = i18n.tr(lang, "achievements.auto.voice_minutes.one" if minutes == 1 else "achievements.auto.voice_minutes.other", minutes=minutes)

        elif trigger_type == "role":
            if not role:
                await ctx.response.send_message(i18n.tr(lang, "achievements.auto.need_role"), ephemeral=True)
                return
            trigger["role_id"] = role.id
            trigger["role_name"] = role.name
            trigger_desc = i18n.tr(lang, "achievements.auto.role", role=role.id)

        elif trigger_type == "message":
            if not user:
                await ctx.response.send_message(i18n.tr(lang, "achievements.auto.need_user"), ephemeral=True)
                return
            if not content_match:
                await ctx.response.send_message(i18n.tr(lang, "achievements.auto.need_content"), ephemeral=True)
                return

            trigger["user_id"] = user.id
            trigger["user_name"] = user.global_name or user.name
            trigger["content_match"] = content_match
            trigger["match_type"] = match_type
            if count:
                trigger["count"] = count

            trigger_desc = i18n.tr(
                lang, "achievements.auto.message_count" if count else "achievements.auto.message",
                user=user.mention, match=_match_desc(lang, match_type), content=content_match, count=count
            )

        elif trigger_type == "command":
            if not user or not user.bot:
                await ctx.response.send_message(i18n.tr(lang, "achievements.auto.need_bot"), ephemeral=True)
                return
            if not command_name and not content_match:
                await ctx.response.send_message(i18n.tr(lang, "achievements.auto.need_command_or_content"), ephemeral=True)
                return

            command_name = (command_name or "").lower().strip()
            if command_name.startswith("/"):
                command_name = command_name[1:]
            if command_name and VALID_SLASH_COMMAND_NAME.match(command_name) is None:
                await ctx.response.send_message(i18n.tr(lang, "achievements.auto.invalid_command"))
                return

            trigger["user_id"] = user.id
            trigger["user_name"] = user.global_name or user.name
            if command_name:
                trigger["command"] = command_name
            if content_match:
                trigger["content_match"] = content_match
                trigger["match_type"] = match_type
            if count:
                trigger["count"] = count

            trigger_desc = i18n.tr(lang, {
                (False, False): "achievements.auto.command",
                (True, False): "achievements.auto.command_count",
                (False, True): "achievements.auto.command_match",
                (True, True): "achievements.auto.command_count_match"
            }[bool(count), bool(content_match)], user=user.mention, command=command_name, count=count,
                match=_match_desc(lang, match_type), content=content_match)

        elif trigger_type == "level":
            if not count:
                await ctx.response.send_message(i18n.tr(lang, "achievements.auto.need_count", type="level"), ephemeral=True)
                return
            trigger["level"] = count
            trigger_desc = i18n.tr(lang, "achievements.auto.level", level=count)

        elif trigger_type == "xp":
            if not count:
                await ctx.response.send_message(i18n.tr(lang, "achievements.auto.need_count", type="xp"), ephemeral=True)
                return
            trigger["xp"] = count
            trigger_desc = i18n.tr(lang, "achievements.auto.xp", xp=count)

        else:
            await ctx.response.send_message(i18n.tr(lang, "achievements.auto.missing_param"), ephemeral=True)
            return

        await db.db_update_achievement_def(ctx.guild_id, achievement_id, trigger=trigger)
        ach_def["trigger"] = trigger

        embed = Embed(title=i18n.tr(lang, "achievements.auto.title"), description=f"**{ach_def['icon']} {ach_def['name']}**", color=0x2ECC71)
        embed.add_field(name=i18n.tr(lang, "achievements.auto.trigger"), value=trigger_desc, inline=False)

        await ctx.response.send_message(embed=embed)

    @achievement_group.command(name="setcondition", description="Set a full condition tree (supports AND/OR/XOR/XAND/NOT gates) via JSON")
    @default_permissions(manage_guild=True)
    @guild_only()
    @describe(
        achievement_id="The achievement ID",
        condition_json="JSON condition tree (leave blank if uploading condition_file instead)",
        condition_file="Upload a .json file with the condition tree instead of typing it"
    )
    @checks.has_permissions(manage_guild=True)
    async def achievement_setcondition(self, ctx: Interaction, achievement_id: str, condition_json: str = None, condition_file: Attachment = None):
        lang = await i18n.get_user_language(ctx.user.id)
        if not ctx.permissions.manage_guild:
            await ctx.response.send_message(i18n.tr(lang, "achievements.need_manage.generic"))
            return

        ach_def = await db.db_get_achievement_def(ctx.guild_id, achievement_id)
        if not ach_def:
            await ctx.response.send_message(i18n.tr(lang, "achievements.not_found", id=achievement_id), ephemeral=True)
            return
        if not condition_json and not condition_file:
            await ctx.response.send_message(i18n.tr(lang, "achievements.condition_set.need_input"), ephemeral=True)
            return

        if condition_file:
            if condition_file.size > 1_000_000:
                await ctx.response.send_message(i18n.tr(lang, "achievements.condition_set.too_large"), ephemeral=True)
                return
            try:
                condition_json = (await condition_file.read()).decode("utf-8")
            except Exception as e:
                await ctx.response.send_message(i18n.tr(lang, "achievements.condition_set.unreadable", error=e), ephemeral=True)
                return

        try:
            condition = json.loads(condition_json)
        except json.JSONDecodeError as e:
            await ctx.response.send_message(i18n.tr(lang, "achievements.condition_set.invalid_json", error=e), ephemeral=True)
            return

        ok, err = validate_condition_tree(condition, lang)
        if not ok:
            await ctx.response.send_message(i18n.tr(lang, "achievements.condition_set.invalid_tree", error=err), ephemeral=True)
            return

        await db.db_update_achievement_def(ctx.guild_id, achievement_id, trigger=condition)
        ach_def["trigger"] = condition
        readable = _fmt_condition_tree(condition, 0, lang)
        embed = Embed(title=i18n.tr(lang, "achievements.condition_set.title"), description=f"**{ach_def['icon']} {ach_def['name']}**\n\n{readable}", color=0x2ECC71)
        await ctx.response.send_message(embed=embed, ephemeral=True)

    @achievement_group.command(name="viewjson", description="View the condition tree JSON for an achievement")
    @describe(achievement_id="The achievement ID")
    async def achievement_viewjson(self, ctx: Interaction, achievement_id: str):
        lang = await i18n.get_user_language(ctx.user.id)
        ach_def = await db.db_get_achievement_def(ctx.guild_id, achievement_id)
        if not ach_def:
            await ctx.response.send_message(i18n.tr(lang, "achievements.not_found", id=achievement_id), ephemeral=True)
            return
        trigger = ach_def.get("trigger")
        if not trigger:
            await ctx.response.send_message(i18n.tr(lang, "achievements.viewjson.no_condition", name=ach_def["name"]), ephemeral=True)
            return

        readable = _fmt_condition_tree(trigger, 0, lang)
        json_repr = json.dumps(trigger, indent=2)
        embed = Embed(title=i18n.tr(lang, "achievements.viewjson.title", name=ach_def["name"]), color=RARITY_COLORS.get(ach_def.get("rarity", "COMMON"), 0x5865F2))
        embed.add_field(name=i18n.tr(lang, "achievements.viewjson.readable"), value=readable if len(readable) <= 1024 else readable[:1021] + "...", inline=False)

        if len(json_repr) <= 1000:
            embed.add_field(name="JSON", value=f"```json\n{json_repr}\n```", inline=False)
            await ctx.response.send_message(embed=embed, ephemeral=True)
        else:
            file = File(BytesIO(json_repr.encode("utf-8")), filename=f"{achievement_id}_condition.json")
            await ctx.response.send_message(embed=embed, file=file, ephemeral=True)

    @achievement_group.command(name="addcondition", description="Append a simple condition to an existing trigger, combining with a gate")
    @default_permissions(manage_guild=True)
    @describe(
        achievement_id="The achievement ID", gate="How to combine with the existing condition",
        trigger_type="The type of the new condition to append", count="Count threshold (for messages / reactions / custom)",
        minutes="Minutes threshold (for voice_minutes)", role="Role (for role condition)",
        level="Level threshold (for level condition)", xp="XP threshold (for xp condition)",
        custom_metric="Custom metric name (for custom condition)"
    )
    @choices(gate=GATE.choices, trigger_type=CONDITION_TRIGGER.choices)
    @checks.has_permissions(manage_guild=True)
    async def achievement_addcondition(
        self, ctx: Interaction, achievement_id: str, gate: str,
        trigger_type: str, count: int = None, minutes: int = None,
        role: Role = None, level: int = None, xp: int = None, custom_metric: str = None
    ):
        gate = GATE.resolve(gate)
        trigger_type = CONDITION_TRIGGER.resolve(trigger_type)
        lang = await i18n.get_user_language(ctx.user.id)
        if not ctx.permissions.manage_guild:
            await ctx.response.send_message(i18n.tr(lang, "achievements.need_manage.generic"))
            return

        ach_def = await db.db_get_achievement_def(ctx.guild_id, achievement_id)
        if not ach_def:
            await ctx.response.send_message(i18n.tr(lang, "achievements.not_found", id=achievement_id), ephemeral=True)
            return


        new_leaf: dict = {"type": trigger_type}
        if trigger_type == "messages":
            if count is None:
                await ctx.response.send_message(i18n.tr(lang, "achievements.addcondition.specify", field="count"), ephemeral=True)
                return
            new_leaf["count"] = count
        elif trigger_type == "reactions":
            if count is None:
                await ctx.response.send_message(i18n.tr(lang, "achievements.addcondition.specify", field="count"), ephemeral=True)
                return
            new_leaf["count"] = count
        elif trigger_type == "voice_minutes":
            if minutes is None:
                await ctx.response.send_message(i18n.tr(lang, "achievements.addcondition.specify", field="minutes"), ephemeral=True)
                return
            new_leaf["minutes"] = minutes
        elif trigger_type == "role":
            if role is None:
                await ctx.response.send_message(i18n.tr(lang, "achievements.addcondition.specify", field="role"), ephemeral=True)
                return
            new_leaf["role_id"] = role.id
        elif trigger_type == "level":
            if level is None:
                await ctx.response.send_message(i18n.tr(lang, "achievements.addcondition.specify", field="level"), ephemeral=True)
                return
            new_leaf["level"] = level
        elif trigger_type == "xp":
            if xp is None:
                await ctx.response.send_message(i18n.tr(lang, "achievements.addcondition.specify", field="xp"), ephemeral=True)
                return
            new_leaf["xp"] = xp
        elif trigger_type == "custom":
            if custom_metric is None or count is None:
                await ctx.response.send_message(i18n.tr(lang, "achievements.addcondition.specify_custom"), ephemeral=True)
                return
            new_leaf["metric"] = custom_metric
            new_leaf["count"] = count

        existing = ach_def.get("trigger")
        if existing is None:
            new_trigger = new_leaf
        elif existing.get("type") == "gate" and existing.get("gate") == gate:
            new_trigger = {**existing, "conditions": existing["conditions"] + [new_leaf]}
        else:
            new_trigger = {"type": "gate", "gate": gate, "conditions": [existing, new_leaf]}

        await db.db_update_achievement_def(ctx.guild_id, achievement_id, trigger=new_trigger)
        ach_def["trigger"] = new_trigger
        readable = _fmt_condition_tree(ach_def["trigger"], 0, lang)
        embed = Embed(title=i18n.tr(lang, "achievements.addcondition.title"), description=f"**{ach_def['icon']} {ach_def['name']}**\n\n{readable}", color=0x2ECC71)
        await ctx.response.send_message(embed=embed, ephemeral=True)

    @achievement_group.command(name="schema", description="Reference for the achievement condition JSON schema")
    async def achievement_schema(self, ctx: Interaction):
        lang = await i18n.get_user_language(ctx.user.id)
        embed = Embed(
            title=i18n.tr(lang, "achievements.schema.title"), color=0x5865F2,
            description=i18n.tr(lang, "achievements.schema.description", command=cmd_mention("achievement setcondition"))
        )
        embed.add_field(name=i18n.tr(lang, "achievements.schema.leaf_types"), value=(
            "`messages` {\"type\":\"messages\",\"count\":N}\n"
            "`reactions` {\"type\":\"reactions\",\"count\":N}\n"
            "`voice_minutes` {\"type\":\"voice_minutes\",\"minutes\":N}\n"
            "`role` {\"type\":\"role\",\"role_id\":ID}\n"
            "`level` {\"type\":\"level\",\"level\":N}\n"
            "`xp` {\"type\":\"xp\",\"xp\":N}\n"
            "`custom` {\"type\":\"custom\",\"metric\":\"name\",\"count\":N}\n"
            "`achievement` {\"type\":\"achievement\",\"achievement_id\":\"name\"}\n"
            + i18n.tr(lang, "achievements.schema.message_command", command=cmd_mention("achievement setautomation"))),
            inline=False
        )
        embed.add_field(name=i18n.tr(lang, "achievements.schema.gates"), value=(
            "{\"type\":\"gate\",\"gate\":\"AND|OR|XOR|XAND|NOT\",\"conditions\":[...]}\n"
            + i18n.tr(lang, "achievements.schema.not_note")), inline=False
        )
        embed.set_footer(text=i18n.tr(lang, "achievements.schema.footer"))
        await ctx.response.send_message(embed=embed, ephemeral=True)

    @achievement_group.command(name="condition", description="View the unlock condition for an achievement")
    @describe(achievement_id="The ID of the achievement to inspect", ephemeral="Send the response only to you")
    async def achievement_condition(self, ctx: Interaction, achievement_id: str, ephemeral: bool = False):
        lang = await i18n.get_user_language(ctx.user.id)
        ach_def = await db.db_get_achievement_def(ctx.guild_id, achievement_id)
        if not ach_def:
            await ctx.response.send_message(i18n.tr(lang, "achievements.not_found", id=achievement_id), ephemeral=True)
            return

        is_admin = ctx.user.guild_permissions.manage_guild
        is_secret = ach_def.get("secret", False)
        user_achs = await db.db_get_user_achievements(ctx.guild_id, ctx.user.id)
        has_it = achievement_id in user_achs
        trigger = ach_def.get("trigger")
        rarity = ach_def.get("rarity", "COMMON")

        embed = Embed(title=f"{ach_def['icon']} {ach_def['name']}", color=RARITY_COLORS.get(rarity, 0x5865F2))
        embed.add_field(name=i18n.tr(lang, "achievements.rarity_title"), value=f"{RARITY_EMOJI.get(rarity, '⚪')} {_rarity_label(lang, rarity)}", inline=True)
        embed.add_field(name=i18n.tr(lang, "achievements.points_title"), value=i18n.tr(lang, "achievements.pts", points=ach_def["points"]), inline=True)

        role_rewards = ach_def.get("role_rewards") or []
        if role_rewards:
            embed.add_field(
                name=i18n.tr(lang, "achievements.announce.role_rewards.other" if len(role_rewards) > 1 else "achievements.announce.role_rewards.one"),
                value=" ".join(f"<@&{r}>" for r in role_rewards), inline=False)

        if is_secret and not (has_it or is_admin):
            embed.add_field(name=i18n.tr(lang, "achievements.condition_title"), value="\\*" * 10 + "\n" + i18n.tr(lang, "achievements.condition_secret"), inline=False)
        else:
            desc = ach_def.get("description")
            if desc:
                embed.description = desc

            if not trigger:
                embed.add_field(name=i18n.tr(lang, "achievements.condition_title"), value=i18n.tr(lang, "achievements.condition_manual"), inline=False)
            else:
                readable = _fmt_condition_tree(trigger, 0, lang)
                value = readable if len(readable) <= 1024 else readable[:1021] + "..."
                embed.add_field(name=i18n.tr(lang, "achievements.condition_title"), value=value, inline=False)

        embed.set_footer(text=i18n.tr(lang, "achievements.condition_have" if has_it else "achievements.condition_not_yet"))
        await ctx.response.send_message(embed=embed, ephemeral=ephemeral)

    @achievement_group.command(name="xpreward", description="Set how much XP is awarded when this achievement is earned")
    @default_permissions(manage_guild=True)
    @describe(achievement_id="The achievement ID", xp="XP to award (0 = no XP reward)")
    @checks.has_permissions(manage_guild=True)
    async def achievement_xpreward(self, ctx: Interaction, achievement_id: str, xp: int):
        lang = await i18n.get_user_language(ctx.user.id)
        if not ctx.permissions.manage_guild:
            await ctx.response.send_message(i18n.tr(lang, "achievements.need_manage.modify"))
            return

        ach_def = await db.db_get_achievement_def(ctx.guild_id, achievement_id)
        if not ach_def:
            await ctx.response.send_message(i18n.tr(lang, "achievements.not_found", id=achievement_id), ephemeral=True)
            return

        if not (await db.db_get_levelling_config(ctx.guild_id))["enabled"]:
            await ctx.response.send_message(i18n.tr(lang, "achievements.xpreward.need_levelling"), ephemeral=True)
            return

        old_xp = ach_def.get("xp_reward", 0)
        await db.db_update_achievement_def(ctx.guild_id, achievement_id, xp_reward=xp)
        ach_def["xp_reward"] = xp
        for user_id in await db.db_get_all_achievement_users(ctx.guild_id):
            if await db.db_has_achievement(ctx.guild_id, user_id, achievement_id):
                await award_xp(ctx.guild_id, user_id, xp - old_xp, ctx.channel, ctx.guild.get_member(user_id), "achievement_edit")

        if xp != 0:
            await ctx.response.send_message(i18n.tr(lang, "achievements.xpreward.set", name=ach_def["name"], xp=xp), ephemeral=True)
        else:
            await ctx.response.send_message(i18n.tr(lang, "achievements.xpreward.cleared", name=ach_def["name"]), ephemeral=True)

    @achievement_group.command(name="rolereward", description="Add or remove a role granted when this achievement is earned")
    @default_permissions(manage_guild=True)
    @guild_only()
    @describe(achievement_id="The achievement ID", role="The role to add or remove", action="Add or remove this role from the reward list")
    @choices(action=ROLE_ACTION.choices)
    @checks.has_permissions(manage_guild=True)
    async def achievement_rolereward(self, ctx: Interaction, achievement_id: str, role: Role, action: str = "Add"):
        action = ROLE_ACTION.resolve(action)
        lang = await i18n.get_user_language(ctx.user.id)
        if not ctx.permissions.manage_guild:
            await ctx.response.send_message(i18n.tr(lang, "achievements.need_manage.modify"))
            return

        ach_def = await db.db_get_achievement_def(ctx.guild_id, achievement_id)
        if not ach_def:
            await ctx.response.send_message(i18n.tr(lang, "achievements.not_found", id=achievement_id), ephemeral=True)
            return

        if role.is_default():
            await ctx.response.send_message(i18n.tr(lang, "achievements.rolereward.everyone"), ephemeral=True)
            return
        if role.managed:
            await ctx.response.send_message(i18n.tr(lang, "achievements.rolereward.managed"), ephemeral=True)
            return

        role_rewards = list(ach_def.get("role_rewards") or [])
        if action == "Add":
            if role.id in role_rewards:
                await ctx.response.send_message(i18n.tr(lang, "achievements.rolereward.already", role=role.mention), ephemeral=True, allowed_mentions=AllowedMentions.none())
                return
            bot_top = get_highest_role(ctx.guild.get_member(self.bot.user.id))
            if role.position >= bot_top.position:
                await ctx.response.send_message(
                    i18n.tr(lang, "achievements.rolereward.too_high", role=role.mention),
                    ephemeral=True, allowed_mentions=AllowedMentions.none())
                return
            role_rewards.append(role.id)
        else:
            if role.id not in role_rewards:
                await ctx.response.send_message(i18n.tr(lang, "achievements.rolereward.not_reward", role=role.mention), ephemeral=True, allowed_mentions=AllowedMentions.none())
                return
            role_rewards.remove(role.id)

        await db.db_update_achievement_def(ctx.guild_id, achievement_id, role_rewards=role_rewards)
        ach_def["role_rewards"] = role_rewards

        if ctx.guild:
            for uid in await db.db_get_all_achievement_users(ctx.guild_id):
                if await db.db_has_achievement(ctx.guild_id, uid, achievement_id):
                    await _sync_achievement_roles(ctx.guild, uid, ctx.guild_id)

        desc = "\n".join(f"• <@&{r}>" for r in role_rewards) if role_rewards else i18n.tr(lang, "achievements.rolereward.none")
        embed = Embed(title=i18n.tr(lang, "achievements.rolereward.title"), description=f"**{ach_def['icon']} {ach_def['name']}**\n\n{desc}", color=0x2ECC71)
        await ctx.response.send_message(embed=embed, ephemeral=True, allowed_mentions=AllowedMentions.none())

    @achievement_group.command(name="delete", description="Delete an achievement definition")
    @default_permissions(manage_guild=True)
    @guild_only()
    @describe(achievement_id="The ID of the achievement to delete", keep_progress="Keep user progress (don't revoke from users)")
    @checks.has_permissions(manage_guild=True)
    async def achievement_delete(self, ctx: Interaction, achievement_id: str, keep_progress: bool = False):
        lang = await i18n.get_user_language(ctx.user.id)
        if not ctx.permissions.manage_guild:
            await ctx.response.send_message(i18n.tr(lang, "achievements.need_manage.delete"))
            return

        ach_def = await db.db_get_achievement_def(ctx.guild_id, achievement_id)
        if not ach_def:
            await ctx.response.send_message(i18n.tr(lang, "achievements.not_found", id=achievement_id), ephemeral=True)
            return

        await db.db_delete_achievement_def(ctx.guild_id, achievement_id)

        revoked_count = 0
        if not keep_progress:
            for user_id in await db.db_get_all_achievement_users(ctx.guild_id):
                if await db.db_has_achievement(ctx.guild_id, user_id, achievement_id):
                    await db.db_revoke_achievement(ctx.guild_id, user_id, achievement_id)
                    if "xp_reward" in ach_def and ach_def["xp_reward"] and (await db.db_get_levelling_config(ctx.guild_id))["enabled"]:
                        await award_xp(ctx.guild_id, user_id, -ach_def["xp_reward"], ctx.channel, ctx.guild.get_member(user_id), "revoked_achievement")
                    revoked_count += 1
                await _clear_runtime_progress(ctx.guild_id, user_id, achievement_id)

        msg = i18n.tr(lang, "achievements.delete.done", name=ach_def["name"])
        if not keep_progress:
            msg = i18n.join_sentences(lang, msg, i18n.tr(lang, "achievements.delete.revoked.one" if revoked_count == 1 else "achievements.delete.revoked.other", count=revoked_count))

        await ctx.response.send_message(msg)

    @achievement_group.command(name="edit", description="Edit an achievement's properties")
    @default_permissions(manage_guild=True)
    @guild_only()
    @describe(
        achievement_id="The ID of the achievement to edit", name="New name (leave blank to keep current)",
        description="New description (leave blank to keep current)",
        icon="New icon (leave blank to keep current)", points="New point value (leave blank to keep current)",
        rarity="New rarity (leave blank to keep current)", secret="Change secret status (leave blank to keep current)"
    )
    @choices(rarity=RARITY.choices)
    @checks.has_permissions(manage_guild=True)
    async def achievement_edit(
        self, ctx: Interaction, achievement_id: str, name: str = None, description: str = None,
        icon: str = None, points: int = None,
        rarity: str | None = None, secret: bool = None
    ):
        rarity = RARITY.resolve(rarity)
        lang = await i18n.get_user_language(ctx.user.id)
        if not ctx.permissions.manage_guild:
            await ctx.response.send_message(i18n.tr(lang, "achievements.need_manage.edit"))
            return

        ach_def = await db.db_get_achievement_def(ctx.guild_id, achievement_id)
        if not ach_def:
            await ctx.response.send_message(i18n.tr(lang, "achievements.not_found", id=achievement_id), ephemeral=True)
            return

        updates = {}
        if name:
            updates["name"] = name
        if description:
            updates["description"] = description
        if icon:
            updates["icon"] = icon
        if points is not None:
            updates["points"] = points
        if rarity:
            updates["rarity"] = rarity
        if secret is not None:
            updates["secret"] = secret

        if updates:
            await db.db_update_achievement_def(ctx.guild_id, achievement_id, **updates)
            ach_def = await db.db_get_achievement_def(ctx.guild_id, achievement_id)

        desc = ach_def.get("description")
        if desc is None and ach_def.get("trigger"):
            desc = get_condition_description(ach_def.get("trigger"), lang)

        current_rarity = ach_def.get("rarity", "COMMON")
        embed = Embed(title=i18n.tr(lang, "achievements.edit.title"), color=RARITY_COLORS[current_rarity]) \
            .add_field(name=i18n.tr(lang, "achievements.id_title"), value=f"`{achievement_id}`", inline=False) \
            .add_field(name=i18n.tr(lang, "achievements.name_title"), value=f"{ach_def['icon']} {ach_def['name']}", inline=True) \
            .add_field(name=i18n.tr(lang, "achievements.rarity_title"), value=f"{RARITY_EMOJI[current_rarity]} {_rarity_label(lang, current_rarity)}", inline=True) \
            .add_field(name=i18n.tr(lang, "achievements.points_title"), value=str(ach_def["points"]), inline=True) \
            .add_field(name=i18n.tr(lang, "achievements.secret_title"), value=i18n.tr(lang, "achievements.yes" if ach_def["secret"] else "achievements.no"), inline=True)
        if desc is not None:
            embed.add_field(name=i18n.tr(lang, "achievements.description"), value=desc, inline=False)

        await ctx.response.send_message(embed=embed)

    @achievement_group.command(name="bulkimport", description="Import pre-configured achievements")
    @default_permissions(manage_guild=True)
    @guild_only()
    @describe(preset="Choose a preset achievement pack")
    @choices(preset=PRESET.choices)
    async def achievement_bulkimport(self, ctx: Interaction, preset: str):
        preset = PRESET.resolve(preset)
        if not ctx.permissions.manage_guild:
            return
        lang = await i18n.get_user_language(ctx.user.id)
        if not ctx.user.guild_permissions.manage_guild:
            await ctx.response.send_message(i18n.tr(lang, "achievements.need_manage.bulk"), ephemeral=True)
            return

        if preset == "Role-Based Pack":
            await ctx.response.send_message(
                i18n.tr(lang, "achievements.bulk.role_based", create=cmd_mention("achievement create"), setautomation=cmd_mention("achievement setautomation")),
                ephemeral=True)
            return

        achievements_to_add = [dict(a) for a in ACHIEVEMENT_PRESETS.get(preset, [])]

        added_count = 0
        skipped = []

        for ach in achievements_to_add:
            if not await db.db_get_achievement_def(ctx.guild_id, ach["achievement_id"]):
                ach["secret"] = False
                ach["created_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")
                await db.db_add_achievement_def(ctx.guild_id, ach)
                added_count += 1
            else:
                skipped.append(ach["name"])

        msg = i18n.tr(lang, "achievements.bulk.imported.one" if added_count == 1 else "achievements.bulk.imported.other", count=added_count, preset=preset)
        if skipped:
            msg += "\n\n" + i18n.tr(lang, "achievements.bulk.skipped", names=", ".join(skipped))

        await ctx.response.send_message(msg)

    @achievement_group.command(name="grant", description="Grant an achievement to a user")
    @default_permissions(manage_guild=True)
    @guild_only()
    @describe(user="The user to grant the achievement to", achievement_id="The ID of the achievement to grant", announce="Announce the achievement in the channel")
    @checks.has_permissions(manage_guild=True)
    async def achievement_grant(self, ctx: Interaction, user: User, achievement_id: str, announce: bool = True):
        lang = await i18n.get_user_language(ctx.user.id)
        if not ctx.permissions.manage_guild:
            await ctx.response.send_message(i18n.tr(lang, "achievements.need_manage.grant"))
            return

        ach_def = await db.db_get_achievement_def(ctx.guild_id, achievement_id)
        if not ach_def:
            await ctx.response.send_message(i18n.tr(lang, "achievements.not_found", id=achievement_id), ephemeral=True)
            return

        if await db.db_has_achievement(ctx.guild_id, user.id, achievement_id):
            await ctx.response.send_message(i18n.tr(lang, "achievements.grant.already", user=user.mention), ephemeral=True)
            return

        granted = await grant_achievement(self.bot, ctx.guild_id, user.id, ach_def, ctx.channel if announce else None, None, ctx.response.send_message)

        if granted:
            if not announce or ach_def.get("secret"):
                await ctx.response.send_message(i18n.tr(lang, "achievements.grant.done", name=ach_def["name"], user=user.mention), ephemeral=True)
        else:
            await ctx.response.send_message(i18n.tr(lang, "achievements.grant.failed"), ephemeral=True)

    @achievement_group.command(name="setmetric", description="Manually override a progress metric for a user")
    @default_permissions(PERMS)
    @guild_only()
    @describe(
        user="The user whose metric to update",
        metric="Metric name: messages_sent · reactions_added · voice_minutes · a_<achievement_id> (per-achievement counter)",
        value="The value to assign (or the amount to add/subtract when relative = True)",
        relative="Add this amount to the existing value instead of replacing it"
    )
    @is_owner()
    async def achievement_setmetric(self, ctx: Interaction, user: User, metric: str, value: float, relative: bool = False):
        lang = await i18n.get_user_language(ctx.user.id)
        if ctx.user.id != OWNER_ID:
            await ctx.response.send_message(i18n.tr(lang, "achievements.setmetric.owner_only"), ephemeral=True)
            return

        metric = metric.strip()

        if metric not in _BUILTIN_METRICS and not metric.startswith("a_"):
            await ctx.response.send_message(i18n.tr(lang, "achievements.setmetric.invalid"), ephemeral=True)
            return

        if metric.startswith("a_"):
            linked_id = metric[2:]
            if not await db.db_get_achievement_def(ctx.guild_id, linked_id):
                linked_id = linked_id.split("#", 1)[0]
            if not await db.db_get_achievement_def(ctx.guild_id, linked_id):
                await ctx.response.send_message(i18n.tr(lang, "achievements.setmetric.no_such_achievement", id=linked_id), ephemeral=True)
                return

        all_progress = await db.db_get_all_progress(ctx.guild_id, user.id)
        old_value = float(all_progress.get(metric) or 0)
        new_value = old_value + value if relative else value

        if new_value < 0:
            await ctx.response.send_message(i18n.tr(lang, "achievements.setmetric.negative", value=f"{new_value:g}"), ephemeral=True)
            return

        await db.db_set_progress(ctx.guild_id, user.id, metric, new_value)

        embed = Embed(title=i18n.tr(lang, "achievements.setmetric.updated"), color=0x2ECC71)
        embed.add_field(name=i18n.tr(lang, "achievements.setmetric.user"), value=user.mention, inline=True)
        embed.add_field(name=i18n.tr(lang, "achievements.setmetric.metric"), value=f"`{metric}`", inline=True)
        embed.add_field(name="\u200b", value="\u200b", inline=True)
        embed.add_field(name=i18n.tr(lang, "achievements.setmetric.old_value"), value=f"`{old_value:g}`", inline=True)

        if relative:
            delta_str = f"+{value:g}" if value >= 0 else f"{value:g}"
            embed.add_field(name=i18n.tr(lang, "achievements.setmetric.change"), value=delta_str, inline=True)

        embed.add_field(name=i18n.tr(lang, "achievements.setmetric.new_value"), value=f"`{new_value:g}`", inline=True)

        await ctx.response.send_message(embed=embed, ephemeral=True)

    @achievement_group.command(name="revoke", description="Revoke an achievement from a user")
    @default_permissions(manage_guild=True)
    @guild_only()
    @describe(user="The user to revoke the achievement from", achievement_id="The ID of the achievement to revoke")
    @checks.has_permissions(manage_guild=True)
    async def achievement_revoke(self, ctx: Interaction, user: User, achievement_id: str, revoke_xp: bool = None):
        lang = await i18n.get_user_language(ctx.user.id)
        if not ctx.permissions.manage_guild:
            await ctx.response.send_message(i18n.tr(lang, "achievements.need_manage.revoke"))
            return

        if not await db.db_has_achievement(ctx.guild_id, user.id, achievement_id):
            await ctx.response.send_message(i18n.tr(lang, "achievements.revoke.missing", user=user.mention), ephemeral=True)
            return

        if revoke_xp is None:
            revoke_xp = (await db.db_get_levelling_config(ctx.guild_id))["enabled"]

        ach_def = await db.db_get_achievement_def(ctx.guild_id, achievement_id)
        await db.db_revoke_achievement(ctx.guild_id, user.id, achievement_id)
        if revoke_xp and ach_def and "xp_reward" in ach_def and ach_def["xp_reward"]:
            await award_xp(ctx.guild_id, user.id, -ach_def["xp_reward"], ctx.channel, ctx.guild.get_member(user.id), "revoked_achievement")
        if ach_def:
            await _clear_runtime_progress(ctx.guild_id, user.id, ach_def["achievement_id"])
        name = ach_def["name"] if ach_def else achievement_id

        await ctx.response.send_message(i18n.tr(lang, "achievements.revoke.done", name=name, user=user.mention))

    @achievement_group.command(name="channel", description="Set a channel for Contore to send achievement notifications in")
    @describe(channel="The channel to send achievement notifications into")
    @checks.has_permissions(manage_guild=True)
    async def set_achievement_channel(self, ctx: Interaction, channel: GuildChannel):
        await db.db_set_achievement_channel(ctx.guild_id, channel.id)
        await ctx.response.send_message(await i18n.t(ctx.user.id, "achievements.channel_set", channel=channel.mention))

    @achievement_group.command(name="transfer", description="Swap all achievement data between two users")
    @default_permissions(manage_guild=True)
    @guild_only()
    @describe(user1="First user", user2="Second user", adjust_xp="Adjust each user's levelling XP to reflect the achievement XP rewards they now hold")
    @checks.has_permissions(manage_guild=True)
    async def achievement_swap(self, ctx: Interaction, user1: User, user2: User, adjust_xp: bool = None):
        lang = await i18n.get_user_language(ctx.user.id)
        if not ctx.permissions.manage_guild:
            await ctx.response.send_message(i18n.tr(lang, "achievements.need_manage.generic"), ephemeral=True)
            return

        if user1.id == user2.id:
            await ctx.response.send_message(i18n.tr(lang, "achievements.transfer.same_user"), ephemeral=True)
            return

        if adjust_xp is None:
            adjust_xp = (await db.db_get_levelling_config(ctx.guild_id))["enabled"]

        await ctx.response.defer(ephemeral=True)

        db.db_invalidate_progress_cache(ctx.guild_id, user1.id)
        db.db_invalidate_progress_cache(ctx.guild_id, user2.id)

        u1_achs = await db.db_get_user_achievements(ctx.guild_id, user1.id)
        u2_achs = await db.db_get_user_achievements(ctx.guild_id, user2.id)
        u1_prog = dict(await db.db_get_all_progress(ctx.guild_id, user1.id))
        u2_prog = dict(await db.db_get_all_progress(ctx.guild_id, user2.id))

        xp_delta_u1 = xp_delta_u2 = 0.0
        if adjust_xp:
            u1_ach_xp = 0
            for aid in u1_achs:
                d = await db.db_get_achievement_def(ctx.guild_id, aid)
                if d:
                    u1_ach_xp += d.get("xp_reward") or 0

            u2_ach_xp = 0
            for aid in u2_achs:
                d = await db.db_get_achievement_def(ctx.guild_id, aid)
                if d:
                    u2_ach_xp += d.get("xp_reward") or 0

            xp_delta_u1 = float(u2_ach_xp - u1_ach_xp)
            xp_delta_u2 = float(u1_ach_xp - u2_ach_xp)

        for aid in u1_achs:
            await db.db_revoke_achievement(ctx.guild_id, user1.id, aid)
        for aid in u2_achs:
            await db.db_revoke_achievement(ctx.guild_id, user2.id, aid)

        for aid, ts in u2_achs.items():
            await db.db_grant_achievement(ctx.guild_id, user1.id, aid, ts)
        for aid, ts in u1_achs.items():
            await db.db_grant_achievement(ctx.guild_id, user2.id, aid, ts)

        all_metrics = set(u1_prog.keys()) | set(u2_prog.keys())
        for metric in all_metrics:
            await db.db_set_progress(ctx.guild_id, user1.id, metric, u2_prog.get(metric, 0.0))
            await db.db_set_progress(ctx.guild_id, user2.id, metric, u1_prog.get(metric, 0.0))

        if adjust_xp:
            m1 = ctx.guild.get_member(user1.id)
            m2 = ctx.guild.get_member(user2.id)
            if xp_delta_u1 != 0:
                await award_xp(ctx.guild_id, user1.id, xp_delta_u1, None, m1, "achievement_swap")
            if xp_delta_u2 != 0:
                await award_xp(ctx.guild_id, user2.id, xp_delta_u2, None, m2, "achievement_swap")

        def _user_field(gained: dict, lost: dict, xp_delta: float) -> str:
            lines = [i18n.tr(lang, "achievements.transfer.achievements", old=len(lost), new=len(gained))]
            if xp_delta != 0:
                lines.append(i18n.tr(lang, "achievements.transfer.xp_adjust", delta=xp_delta))
            return "\n".join(lines)

        metrics_display = "`, `".join(sorted(all_metrics)) if all_metrics else i18n.tr(lang, "achievements.transfer.no_metrics")
        if len(metrics_display) > 950:
            shown = []
            total = 0
            for m in sorted(all_metrics):
                if total + len(m) + 4 > 900:
                    shown.append(i18n.tr(lang, "achievements.transfer.more", count=len(all_metrics) - len(shown)))
                    break
                shown.append(m)
                total += len(m) + 4
            metrics_display = "`, `".join(shown)

        if ctx.guild:
            await _sync_achievement_roles(ctx.guild, user1.id, ctx.guild_id)
            await _sync_achievement_roles(ctx.guild, user2.id, ctx.guild_id)

        embed = Embed(title=i18n.tr(lang, "achievements.transfer.title"), color=0x2ECC71)
        embed.add_field(name=user1.display_name, value=_user_field(u2_achs, u1_achs, xp_delta_u1), inline=True)
        embed.add_field(name=user2.display_name, value=_user_field(u1_achs, u2_achs, xp_delta_u2), inline=True)
        embed.add_field(name=i18n.tr(lang, "achievements.transfer.metrics", count=len(all_metrics)), value=f"`{metrics_display}`", inline=False)
        if adjust_xp and xp_delta_u1 == 0 and xp_delta_u2 == 0:
            embed.set_footer(text=i18n.tr(lang, "achievements.transfer.no_adjust"))

        await ctx.followup.send(embed=embed, ephemeral=True)

    @achievement_group.command(name="list", description="List all achievements in this server")
    @describe(
        show_secret="Show secret achievements (admin only)", filter_rarity="Filter by rarity",
        ephemeral="Required to view the descriptions of any secret achievements you have"
    )
    @choices(filter_rarity=RARITY_FILTER.choices)
    async def achievement_list(
        self, ctx: Interaction, show_secret: bool = False,
        filter_rarity: str = "All",
        ephemeral: bool = False
    ):
        filter_rarity = RARITY_FILTER.resolve(filter_rarity)
        lang = await i18n.get_user_language(ctx.user.id)
        user_achievements = await db.db_get_user_achievements(ctx.guild_id, ctx.user.id)
        achievements_all = await db.db_get_achievement_defs(ctx.guild_id)
        if not achievements_all:
            await ctx.response.send_message(i18n.tr(lang, "achievements.none_yet"), ephemeral=True)
            return

        is_admin = ctx.user.guild_permissions.manage_guild
        achievements = list(achievements_all)

        if filter_rarity != "All":
            achievements = [a for a in achievements if a.get("rarity") == filter_rarity]

        if not achievements:
            await ctx.response.send_message(i18n.tr(lang, "achievements.list.no_match"), ephemeral=True)
            return

        grouped = {}
        for ach in achievements:
            if ach["secret"] and (not show_secret or ach["achievement_id"] not in user_achievements and not is_admin):
                continue

            rarity = ach.get("rarity", "COMMON")
            if rarity not in grouped:
                grouped[rarity] = []
            grouped[rarity].append(ach)

        embeds = []
        rarity_order = ["MYTHIC", "LEGENDARY", "EPIC", "RARE", "UNCOMMON", "COMMON"]

        for rarity in rarity_order:
            if rarity not in grouped:
                continue

            embed = Embed(title=i18n.tr(lang, "achievements.list.rarity_title", emoji=RARITY_EMOJI[rarity], rarity=_rarity_label(lang, rarity)), color=RARITY_COLORS[rarity])

            for ach in sorted(grouped[rarity], key=lambda x: (x.get("sort_order", 10**9), -x["points"])):
                field_name = f"{ach['icon']} **{ach['name']}** ({i18n.tr(lang, 'achievements.pts', points=ach['points'])})"

                field_value = ach.get("description")
                if field_value is None and ach.get("trigger"):
                    field_value = get_condition_description(ach.get("trigger"), lang)

                if ach["secret"] and not ephemeral:
                    field_value = "\\*" * 10

                xp_reward = ach.get("xp_reward", 0) or 0
                if xp_reward > 0:
                    xp_line = i18n.tr(lang, "achievements.list.xp_line", xp=xp_reward)
                    field_value = f"{field_value}\n{xp_line}" if field_value else xp_line

                role_rewards = ach.get("role_rewards") or []
                if role_rewards:
                    role_line = "🎭 " + " ".join(f"<@&{r}>" for r in role_rewards)
                    field_value = f"{field_value}\n{role_line}" if field_value else role_line

                if field_value is not None:
                    embed.add_field(name=field_name, value=field_value, inline=False)

            embeds.append(embed)

        if not embeds:
            await ctx.response.send_message(i18n.tr(lang, "achievements.list.none_visible"))
            return

        total_possible = sum(a["points"] for a in achievements_all
                              if not a["secret"] or show_secret and (a["achievement_id"] in user_achievements or is_admin))
        user_points = await calculate_total_points(ctx.guild_id, ctx.user.id)
        embeds[-1].set_footer(text=i18n.tr(lang, "achievements.list.points_footer", points=user_points, total=total_possible))

        await ctx.response.send_message(embeds=embeds[:10], ephemeral=ephemeral)

    @command(name="achievements", description="View someone's achievements")
    @describe(user="The user to view achievements for (leave blank for yourself)", ephemeral="Required to view the descriptions of any secret achievements you have")
    @allowed_contexts(guilds=True, dms=False, private_channels=False)
    async def achievement_view(self, ctx: Interaction, user: User = None, ephemeral: bool = False):
        target = user or ctx.user
        lang = await i18n.get_user_language(ctx.user.id)

        all_achievements = await db.db_get_achievement_defs(ctx.guild_id)
        if not all_achievements:
            await ctx.response.send_message(i18n.tr(lang, "achievements.none_yet"), ephemeral=True)
            return

        user_achievements = await db.db_get_user_achievements(ctx.guild_id, target.id)
        self_achievements = user_achievements if target.id == ctx.user.id else await db.db_get_user_achievements(ctx.guild_id, ctx.user.id)

        total_achievements = len(all_achievements)
        completed_count = len(user_achievements)
        completion_percentage = (completed_count / total_achievements * 100) if total_achievements > 0 else 0

        bar_length = 10
        filled = int(bar_length * completion_percentage / 100)
        completion_bar = "█" * filled + "░" * (bar_length - filled)

        progress = await db.db_get_all_progress(ctx.guild_id, target.id)
        level_data = await get_level_user(ctx.guild_id, target.id)
        target_member = ctx.guild.get_member(target.id)
        target_roles = target_member.roles if target_member else []

        rarity_order = {"COMMON": 0, "UNCOMMON": 1, "RARE": 2, "EPIC": 3, "LEGENDARY": 4, "MYTHIC": 5}
        sorted_achievements = sorted(all_achievements,
                key=lambda x: (rarity_order.get(x.get("rarity", "COMMON"), 0), x.get("sort_order", 10**9), -x.get("points", 0)))

        total_possible = sum(a["points"] for a in all_achievements if not a["secret"])
        user_points = await calculate_total_points_from_achievements(user_achievements, ctx.guild_id)

        entries: list[str] = []
        for ach in sorted_achievements:
            if ach.get("secret") and ach["achievement_id"] not in user_achievements:
                continue

            has_it = ach["achievement_id"] in user_achievements

            if has_it:
                icon = "✅"
            else:
                trigger = ach.get("trigger", {})
                in_progress = False
                progress_percent = 0

                percent = _condition_progress_percent(trigger, ach["achievement_id"], progress, level_data, target_roles, user_achievements)
                if percent is not None and 0 < percent < 100:
                    in_progress = True
                    progress_percent = percent

                icon = "🔥" if in_progress else "❌"

            desc = ach.get("description")
            if desc is None and ach.get("trigger"):
                desc = get_condition_description(ach.get("trigger"), lang)

            if ach.get("secret") and (not ephemeral or ach["achievement_id"] not in self_achievements):
                desc = "\\*" * 10

            line = f"{icon} **{ach['name']}**\n{desc}\n"

            if not has_it and icon == "🔥":
                prog_filled = int(bar_length * progress_percent / 100)
                prog_bar = "█" * prog_filled + "░" * (bar_length - prog_filled)
                line += f"{prog_bar} ({progress_percent:.1f}%)\n"
            entries.append(line)

        PAGE = 12
        pages = [entries[i:i + PAGE] for i in range(0, len(entries), PAGE)] or [[]]
        embeds = []
        header = (i18n.tr(lang, "achievements.view.header", user=target.mention, done=completed_count, total=total_achievements) + "\n"
                  f"{completion_bar} ({completion_percentage:.1f}%)\n\n-\n\n")
        for n, page in enumerate(pages):
            e = Embed(title=i18n.tr(lang, "achievements.view.title", name=target.display_name), description=header + "\n".join(page), color=custom_hash(target.id))
            e.set_footer(text=i18n.tr(lang, "achievements.view.footer", points=user_points, total=total_possible, page=n + 1, pages=len(pages)))
            if target.avatar:
                e.set_thumbnail(url=target.display_avatar.url)
            embeds.append(e)

        await ctx.response.send_message(embed=embeds[0], view=SimplePageView(embeds, ctx.user.id) if len(embeds) > 1 else MISSING, ephemeral=ephemeral)

    @achievement_group.command(name="progress", description="View your progress toward achievements")
    @describe(user="The user to view progress for (leave blank for yourself)")
    async def achievement_progress(self, ctx: Interaction, user: User = None, ephemeral: bool = False):
        target = user or ctx.user
        lang = await i18n.get_user_language(ctx.user.id)

        progress = await db.db_get_all_progress(ctx.guild_id, target.id)
        level_data = await get_level_user(ctx.guild_id, target.id)
        user_achievements = await db.db_get_user_achievements(ctx.guild_id, target.id)
        target_member = ctx.guild.get_member(target.id)
        target_roles = target_member.roles if target_member else []

        embed = Embed(title=i18n.tr(lang, "achievements.progress.title", name=target.display_name), color=custom_hash(target.id))

        embed.add_field(name=i18n.tr(lang, "achievements.progress.messages"), value=f"**{int(progress['messages_sent']):,}**", inline=True)
        embed.add_field(name=i18n.tr(lang, "achievements.progress.reactions"), value=f"**{int(progress['reactions_added']):,}**", inline=True)
        embed.add_field(name=i18n.tr(lang, "achievements.progress.voice"), value=f"**{float(progress['voice_minutes']):,.1f}**", inline=True)

        all_defs = await db.db_get_achievement_defs(ctx.guild_id)
        if all_defs:
            next_achievements = []
            for ach_def in all_defs:
                if not ach_def.get("trigger") or ach_def.get("secret"):
                    continue

                if ach_def["achievement_id"] in user_achievements:
                    continue

                trigger = ach_def.get("trigger")
                if not trigger:
                    continue

                percent = _condition_progress_percent(trigger, ach_def["achievement_id"], progress, level_data, target_roles, user_achievements)
                if percent is None or not (0 < percent < 100):
                    continue

                next_achievements.append({
                    "name": ach_def["name"], "icon": ach_def["icon"],
                    "desc": ach_def.get("description") or get_condition_description(trigger, lang),
                    "percent": percent,
                })

            next_achievements.sort(key=lambda x: x["percent"], reverse=True)

            if next_achievements[:5]:
                progress_text = ""
                for ach in next_achievements[:5]:
                    bar_length = 10
                    filled = int(bar_length * ach["percent"] / 100)
                    bar = "█" * filled + "░" * (bar_length - filled)
                    progress_text += f"{ach['icon']} **{ach['name']}**\n{ach['desc']}\n{bar} ({ach['percent']:.1f}%)\n\n"

                embed.add_field(name=i18n.tr(lang, "achievements.progress.next"), value=progress_text, inline=False)

        await ctx.response.send_message(embed=embed, ephemeral=ephemeral)

    @achievement_group.command(name="stats", description="View server-wide achievement statistics")
    @describe(achievement_id="View completion stats for a specific achievement")
    async def achievement_stats(self, ctx: Interaction, achievement_id: str = None):
        lang = await i18n.get_user_language(ctx.user.id)
        if achievement_id:
            ach_def = await db.db_get_achievement_def(ctx.guild_id, achievement_id)
            if not ach_def:
                await ctx.response.send_message(i18n.tr(lang, "achievements.not_found", id=achievement_id), ephemeral=True)
                return

            completed, total = await db.db_get_achievement_completion(ctx.guild_id, achievement_id)
            percentage = (completed / total * 100) if total > 0 else 0

            desc = ach_def.get("description")
            if desc is None and ach_def.get("trigger"):
                desc = get_condition_description(ach_def.get("trigger"), lang)

            embed = Embed(title=f"{ach_def['icon']} {ach_def['name']}", description=desc, color=RARITY_COLORS.get(ach_def.get("rarity", "COMMON")))

            xp_reward = ach_def.get("xp_reward", 0) or 0

            embed.add_field(name=i18n.tr(lang, "achievements.rarity_title"), value=f"{RARITY_EMOJI.get(ach_def.get('rarity', 'COMMON'))} {_rarity_label(lang, ach_def.get('rarity', 'COMMON'))}", inline=True) \
                .add_field(name=i18n.tr(lang, "achievements.points_title"), value=str(ach_def["points"]), inline=True) \
                .add_field(name=i18n.tr(lang, "achievements.stats.xp_reward"), value=i18n.tr(lang, "achievements.stats.xp_value", xp=xp_reward) if xp_reward > 0 else i18n.tr(lang, "achievements.stats.xp_none"), inline=True)

            bar_length = 20
            filled = int(bar_length * percentage / 100)
            bar = "█" * filled + "░" * (bar_length - filled)

            embed.add_field(name=i18n.tr(lang, "achievements.stats.completion"), value=f"{bar}\n" + i18n.tr(lang, "achievements.stats.completion_users", done=completed, total=total, percent=f"{percentage:.1f}"), inline=False)

            await ctx.response.send_message(embed=embed)
        else:
            all_defs = await db.db_get_achievement_defs(ctx.guild_id)
            if not all_defs:
                await ctx.response.send_message(i18n.tr(lang, "achievements.none_yet"), ephemeral=True)
                return

            embed = Embed(title=i18n.tr(lang, "achievements.stats.title", guild=ctx.guild.name), color=0xF52754)

            total_achievements = len(all_defs)
            total_points = sum(a["points"] for a in all_defs)

            rarity_counts = {}
            for ach in all_defs:
                rarity = ach.get("rarity", "COMMON")
                rarity_counts[rarity] = rarity_counts.get(rarity, 0) + 1

            rarity_text = "\n".join(
                f"{RARITY_EMOJI[r]} {_rarity_label(lang, r)}: {count:,}"
                for r, count in sorted(rarity_counts.items(), key=lambda x: list(RARITY_COLORS.keys()).index(x[0]))
            )

            embed.add_field(name=i18n.tr(lang, "achievements.stats.total"), value=f"{total_achievements:,}", inline=True) \
                .add_field(name=i18n.tr(lang, "achievements.stats.total_points"), value=f"{total_points:,}", inline=True) \
                .add_field(name=i18n.tr(lang, "achievements.stats.breakdown"), value=rarity_text, inline=False)

            completion_counts = {}
            for ach_def in all_defs:
                completed, total = await db.db_get_achievement_completion(ctx.guild_id, ach_def["achievement_id"])
                if total > 0:
                    completion_counts[ach_def["achievement_id"]] = (completed, total, ach_def)

            if completion_counts:
                sorted_completions = sorted(completion_counts.items(), key=lambda x: (x[1][0] / x[1][1], x[1][0]), reverse=True)[:5]

                most_completed = "\n".join(
                    f"{ach_def['icon']} **{ach_def['name']}**: {completed:,}/{total:,} ({completed/total*100:.1f}%)"
                    for _, (completed, total, ach_def) in sorted_completions
                )

                embed.add_field(name=i18n.tr(lang, "achievements.stats.most_completed"), value=most_completed, inline=False)

            await ctx.response.send_message(embed=embed)

    @achievement_group.command(name="leaderboard", description="View the achievement leaderboard")
    @describe(top="Number of users to show (default: 10)")
    async def achievement_leaderboard(self, ctx: Interaction, top: int = 10):
        lang = await i18n.get_user_language(ctx.user.id)
        all_users = await db.db_get_all_achievement_users(ctx.guild_id)
        if not all_users:
            await ctx.response.send_message(i18n.tr(lang, "achievements.leaderboard.empty"))
            return

        await ctx.response.defer()

        leaderboard = []
        for user_id in all_users:
            member = ctx.guild.get_member(user_id)
            if member:
                points = await calculate_total_points(ctx.guild_id, user_id)
                achievements = await db.db_get_user_achievements(ctx.guild_id, user_id)
                leaderboard.append((user_id, points, len(achievements)))

        if not leaderboard:
            await ctx.followup.send(i18n.tr(lang, "achievements.leaderboard.empty"))
            return

        leaderboard.sort(key=lambda x: (x[1], x[2]), reverse=True)
        entries = [(uid, i18n.tr(lang, "achievements.pts", points=pts), i18n.tr(lang, "achievements.leaderboard.earned", count=cnt)) for uid, pts, cnt in leaderboard[:top]]

        try:
            f = await generate_generic_leaderboard_card(ctx.guild, entries, i18n.tr(lang, "achievements.leaderboard.title"), ctx.guild.name)
            await ctx.followup.send(file=f)
        except Exception as e:
            print(f"[Achievements] leaderboard card error: {e}")
            await ctx.followup.send(i18n.tr(lang, "achievements.leaderboard.failed"))

    @achievement_group.command(name="scan", description="Scan all server members and award any achievements they've silently qualified for")
    @default_permissions(manage_guild=True)
    @guild_only()
    @describe(
        announce="Post grant announcements as achievements are awarded (default true)",
        auto_apply="Grant every missing achievement as it's found, without waiting for you to confirm (default false)"
    )
    async def achievement_scan(self, ctx: Interaction, announce: bool = True, auto_apply: bool = False):
        if not ctx.permissions.manage_guild:
            return
        lang = await i18n.get_user_language(ctx.user.id)
        if not ctx.user.guild_permissions.manage_guild:
            await ctx.response.send_message(i18n.tr(lang, "achievements.need_manage.generic"), ephemeral=True)
            return

        await ctx.response.defer(ephemeral=True)

        if not ctx.guild.chunked:
            await ctx.guild.chunk(cache=True)

        total_members = sum(1 for m in ctx.guild.members if not m.bot)

        progress_msg = await ctx.followup.send(i18n.tr(lang, "achievements.scan.start", count=total_members), ephemeral=True, wait=True)

        edit_every = max(1, total_members // 20)
        last_edit_at = 0

        async def on_progress(checked: int, total: int) -> None:
            nonlocal last_edit_at
            is_final = checked == total
            if not is_final and (checked - last_edit_at) < edit_every:
                return
            last_edit_at = checked
            pct = (checked / total * 100) if total else 100
            filled = int(10 * pct / 100)
            bar = "█" * filled + "░" * (10 - filled)
            await progress_msg.edit(content=i18n.tr(lang, "achievements.scan.progress", bar=bar, checked=checked, total=total, percent=f"{pct:.0f}"))

        result = await scan_guild_achievements(self.bot, ctx.guild_id, announce=announce, auto_apply=auto_apply, on_progress=on_progress)

        if "error" in result:
            await progress_msg.edit(content=i18n.tr(lang, "achievements.scan.failed", error=i18n.tr(lang, f"achievements.scan.errors.{result['error']}")), embed=None)
            return

        view = None if auto_apply or not result["grants"] else ScanApplyView(self.bot, ctx.guild, ctx.user.id, lang, result, announce)
        message = await progress_msg.edit(content="", embed=scan_result_embed(lang, ctx.guild, result), view=view)
        if view is not None:
            view.message = message

    @commands.Cog.listener()
    async def on_message(self, message: Message):
        spawn_task(check_message_achievements(self.bot, message))

        if message.author.id == self.bot.user.id or message.guild is None:
            return

        await db.db_update_progress(message.guild.id, message.author.id, "messages_sent", 1)
        spawn_task(check_automated_achievements(self.bot, message.guild.id, message.author.id, message.channel))

    @commands.Cog.listener()
    async def on_achievement_check(self, guild_id: int, user_id: int, channel: Messageable = None):
        await check_automated_achievements(self.bot, guild_id, user_id, channel)

    @commands.Cog.listener()
    async def on_raw_reaction_add(self, payload):
        if payload.guild_id:
            await db.db_update_progress(payload.guild_id, payload.user_id, "reactions_added", 1)
            channel = self.bot.get_channel(payload.channel_id) or await self.bot.fetch_channel(payload.channel_id)
            spawn_task(check_automated_achievements(self.bot, payload.guild_id, payload.user_id, channel))

    @commands.Cog.listener()
    async def on_member_update(self, before: Member, after: Member):
        if before.roles != after.roles:
            new_roles = set(after.roles) - set(before.roles)
            if new_roles:
                spawn_task(check_automated_achievements(self.bot, after.guild.id, after.id, roles=new_roles))

    @commands.Cog.listener()
    async def on_guild_remove(self, guild: Guild):
        db.db_clear_achievement_guild_cache(guild.id)


async def setup(bot: commands.Bot):
    await bot.add_cog(AchievementsCog(bot))
