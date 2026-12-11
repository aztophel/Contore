from __future__ import annotations

import re
from json import dumps, loads

from discord import Embed, Interaction, User, app_commands
from discord.app_commands import Choice

from core.text import cmd_mention
from core.permissions import is_owner

from pokemon.battle.ai.profile import PRESETS, TRAIT_HELP, TRAITS, parse_personality
from pokemon.commands import repository
from pokemon.commands.dex_search import resolve_species, species_autocomplete
from pokemon.commands.display import pokedisplay_naked, species_emoji
from pokemon.commands.groups import boss_admin_group, pokemon_group
from pokemon.commands.leveling import total_xp_for_level
from pokemon.commands.move_lookup import _resolve_move_slug
from pokemon.commands.moveset import move_display_name, move_pp
from pokemon.commands.spawning import NATURES
from pokemon.commands.stats import pokemon_max_hp
from pokemon.dex.species import get_default_repository as get_species_repo
from pokemon.dex.stat_keys import CANONICAL_STAT, STAT_KEYS
from pokemon.ui.battle_view import start_boss_encounter

boss_group = app_commands.Group(name="boss", description="Boss battles", parent=pokemon_group)

_BOSS_PID_START = -1


_boss_user_ids_cache: set[int] | None = None


async def _boss_user_ids() -> set[int]:
    global _boss_user_ids_cache
    if _boss_user_ids_cache is None:
        _boss_user_ids_cache = set(await repository.get_all_boss_user_ids())
    return _boss_user_ids_cache


def _invalidate_cache() -> None:
    global _boss_user_ids_cache
    _boss_user_ids_cache = None


async def is_boss(user_id: int) -> bool:
    return user_id in await _boss_user_ids()


def _boss_pokedata(slot_index: int, row: dict) -> dict:
    species_repo = get_species_repo()
    species = species_repo.get(row["species_id"])
    growth_rate = species.growth_rate if species else "medium"
    moves = loads(row["moves"]) if isinstance(row["moves"], str) else row["moves"]
    ivs = {k: 31 for k in STAT_KEYS}
    stored_ivs = loads(row["ivs"]) if isinstance(row["ivs"], str) else row["ivs"]
    ivs.update(stored_ivs or {})
    evs = loads(row["evs"]) if isinstance(row["evs"], str) else (row["evs"] or {})

    p = {
        "id": _BOSS_PID_START - slot_index,
        "owner_id": row["boss_user_id"],
        "species_id": row["species_id"],
        "form": None,
        "nickname": row.get("nickname"),
        "gender": row.get("gender", "genderless"),
        "level": row["level"],
        "xp": float(total_xp_for_level(row["level"], growth_rate)),
        "current_hp": None,
        "fainted_at": None,
        "hurt_at": None,
        "pp_reset_at": None,
        "ivs": dumps(ivs),
        "evs": dumps(evs),
        "nature": row.get("nature", "Hardy"),
        "ability": row.get("ability"),
        "shiny": row.get("shiny", 0),
        "cosmetic_species_id": None,
        "cosmetic_form": None,
        "caught_at": None,
        "caught_guild_id": None,
        "ball_type": "Cherish Ball",
        "held_item": row.get("held_item"),
        "moves": dumps(moves),
        "friendship": 255,
        "status_cond": None,
        "favorite": 0,
        "team_left_at": None
    }
    p["current_hp"] = pokemon_max_hp(p, species) if species else 1
    return p


async def get_boss_team(user_id: int) -> list[dict]:
    rows = await repository.get_boss_team_slots(user_id)
    return [_boss_pokedata(i, row) for i, row in enumerate(rows)]


async def start_boss_battle(
    bot, challengers: list[User], boss_user_id: int, boss_team: list[dict], *,
    format: str, allow_items: bool, channel_id: int, guild_id: int | None
):
    return await start_boss_encounter(
        bot, challengers, boss_user_id, boss_team, format=format, allow_items=allow_items,
        channel_id=channel_id, guild_id=guild_id
    )


def _validated_personality(text: str | None) -> str | None:
    if text is not None:
        parse_personality(text)
    return text


_AI_DESCRIBE = dict(
    goodness="How well the boss plays: 1.0 = always its best move, 0.5 = random, 0.0 = always its worst move",
    personality="Preset (" + ", ".join(PRESETS) + "), 'random', or traits like 'aggression=0.8,caution=0.2'"
)


async def personality_autocomplete(ctx: Interaction, current: str) -> list[Choice[str]]:
    head, tail = _PERSONALITY_TOKEN.match(current).groups()
    head = head or ""
    if "=" in tail:
        return [Choice(name=current[:100], value=current[:100])] if current else []
    tail = tail.lower()
    traits = [f"{head}{t}=" for t in TRAITS if t.startswith(tail)]
    if head:
        return [Choice(name=o[:100], value=o[:100]) for o in traits[:25]]
    presets = [o for o in (*PRESETS, "random", *(f"random:{p}" for p in PRESETS)) if tail in o]
    return ([Choice(name=f"{o} — {_preset_blurb(o)}"[:100], value=o) for o in presets]
            + [Choice(name=o, value=o) for o in traits])[:25]


_PERSONALITY_TOKEN = re.compile(r"^(.*[\s,;])?([^\s,;]*)$", re.DOTALL)


def _preset_blurb(option: str) -> str:
    if option == "random":
        return "rolled fresh every fight"
    if option.startswith("random:"):
        return f"a random variation on {option.split(':', 1)[1]}"
    traits = PRESETS[option]
    top = sorted(TRAITS, key=lambda t: getattr(traits, t), reverse=True)[:3]
    return ", ".join(f"{t} {getattr(traits, t):.1f}" for t in top)


@boss_admin_group.command(name="set", description="[Owner] Set a user up as a boss battle (or update their theming)")
@app_commands.describe(**_AI_DESCRIBE)
@app_commands.autocomplete(personality=personality_autocomplete)
@is_owner()
async def boss_set(
    ctx: Interaction, user: User, display_name: str,
    accept_label: str = "CHALLENGE", decline_label: str = "BACK DOWN", challenge_line: str = "You will fail.",
    goodness: app_commands.Range[float, 0.0, 1.0] | None = None, personality: str | None = None
):
    try:
        personality = _validated_personality(personality)
    except ValueError as ex:
        await ctx.response.send_message(f"Bad personality: {ex}", ephemeral=True)
        return
    await repository.upsert_boss_config(
        user.id, display_name=display_name, accept_label=accept_label, decline_label=decline_label,
        challenge_line=challenge_line, configured_by=ctx.user.id, ai_goodness=goodness, ai_personality=personality
    )
    _invalidate_cache()
    await ctx.response.send_message(
        f"{user.mention} is now a boss battle (**{display_name}**). Use {cmd_mention('pokeboss addmon')} to build "
        "their team.", ephemeral=True
    )


@boss_admin_group.command(name="ai", description="[Owner] Show or change a boss's AI goodness and personality")
@app_commands.describe(user="The boss", **_AI_DESCRIBE)
@app_commands.autocomplete(personality=personality_autocomplete)
@is_owner()
async def boss_ai(ctx: Interaction, user: User, goodness: app_commands.Range[float, 0.0, 1.0] | None = None, personality: str | None = None):
    try:
        personality = _validated_personality(personality)
    except ValueError as ex:
        await ctx.response.send_message(f"Bad personality: {ex}", ephemeral=True)
        return
    if goodness is not None or personality is not None:
        if not await repository.set_boss_ai(user.id, goodness=goodness, personality=personality):
            await ctx.response.send_message(f"{user.mention} isn't configured as a boss.", ephemeral=True)
            return
    cfg = await repository.get_boss_config(user.id)
    if not cfg:
        await ctx.response.send_message(f"{user.mention} isn't configured as a boss.", ephemeral=True)
        return
    shown = parse_personality(cfg.get("ai_personality") or "balanced")
    traits = "\n".join(f"`{t:<16}` {getattr(shown, t):.2f}  - {TRAIT_HELP[t]}" for t in TRAITS)
    note = "" if (cfg.get("ai_personality") or "").lower().find("random") < 0 else \
        "\n*(personality is `random`: it is rolled fresh each fight; the traits below are one sample)*"
    await ctx.response.send_message(
        f"**{cfg['display_name']}** - goodness **{cfg.get('ai_goodness', 1.0):.2f}**, personality "
        f"`{cfg.get('ai_personality') or 'balanced'}`{note}\n{traits}", ephemeral=True
    )


@boss_admin_group.command(name="unset", description="[Owner] Remove a user's boss-battle configuration")
@app_commands.describe(user="The user to remove boss status from")
@is_owner()
async def boss_unset(ctx: Interaction, user: User):
    if await repository.delete_boss_config(user.id):
        _invalidate_cache()
        await ctx.response.send_message(f"{user.mention} is no longer a boss battle.", ephemeral=True)
    else:
        await ctx.response.send_message(f"{user.mention} wasn't configured as a boss.", ephemeral=True)


@boss_admin_group.command(name="list", description="[Owner] List every configured boss battle")
@is_owner()
async def boss_list(ctx: Interaction):
    ids = await repository.get_all_boss_user_ids()
    if not ids:
        await ctx.response.send_message("No boss battles are configured.", ephemeral=True)
        return
    lines = []
    for uid in ids:
        cfg = await repository.get_boss_config(uid)
        team = await repository.get_boss_team_slots(uid)
        lines.append(f"<@{uid}> - **{cfg['display_name']}** ({len(team)}/6 Pokémon)")
    await ctx.response.send_message(
        embed=Embed(title="Configured Boss Battles", description="\n".join(lines), color=0x3B0000),
        ephemeral=True
    )


@boss_admin_group.command(name="addmon", description="[Owner] Add a Pokémon to a boss's team")
@app_commands.describe(
    species="Species name/dex number",
    moves="Up to 4 moves, comma-separated", nature="Nature",
    ability="Ability (defaults to the species' first standard ability)",
    gender="Gender", evs="EVs as 'stat:value' pairs",
    ivs="IVs as 'stat:value' pairs",
    force="Force a mon through, regardless of legality"
)
@app_commands.autocomplete(species=species_autocomplete)
@app_commands.choices(
    nature=[Choice(name=n, value=n) for n in NATURES],
    gender=[Choice(name=n, value=n) for n in ("Male", "Female", "Genderless")]
)
@is_owner()
async def boss_addmon(
    ctx: Interaction, user: User, species: str, level: app_commands.Range[int, 1, 255], moves: str,
    nickname: str | None = None, held_item: str | None = None, nature: Choice[str] | None = None,
    ability: str | None = None, gender: Choice[str] | None = None, evs: str | None = None, ivs: str | None = None,
    shiny: bool = False, force: bool = False
):
    cfg = await repository.get_boss_config(user.id)
    if not cfg:
        await ctx.response.send_message(f"{user.mention} isn't set up as a boss yet. Use {cmd_mention('pokeboss set')} first.", ephemeral=True)
        return

    sp = resolve_species(species)
    if not sp:
        await ctx.response.send_message(f"No species found matching `{species}`.", ephemeral=True)
        return

    existing = await repository.get_boss_team_slots(user.id)
    if len(existing) >= 6:
        await ctx.response.send_message(f"**{cfg['display_name']}**'s team is already full (6/6).", ephemeral=True)
        return

    move_names = [m.strip() for m in moves.split(",") if m.strip()][:4]
    if not move_names and not force:
        await ctx.response.send_message("Give at least one move.", ephemeral=True)
        return

    resolved_moves = []
    for m in move_names:
        slug = _resolve_move_slug(m)
        if not slug:
            await ctx.response.send_message(f"Couldn't resolve move `{m}`.", ephemeral=True)
            return
        resolved_moves.append({ "name": slug, "pp": move_pp(slug), "max_pp": move_pp(slug) })

    def _parse_stat_pairs(text: str | None) -> dict[str, int]:
        out = {}
        if not text:
            return out
        for pair in text.split():
            if ":" not in pair:
                continue
            k, v = pair.split(":", 1)
            k = CANONICAL_STAT.get(k.lower(), k.lower())
            if k in STAT_KEYS:
                out[k] = int(v)
        return out

    ev_dict = _parse_stat_pairs(evs)
    if sum(ev_dict.values()) > 510 and not force:
        await ctx.response.send_message("Total EVs can't exceed 510.", ephemeral=True)
        return
    iv_dict = {k: 31 for k in STAT_KEYS}
    iv_dict.update(_parse_stat_pairs(ivs))

    ability_slug = None
    if ability:
        ability_slug = ability.strip().lower().replace(" ", "-")
        if ability_slug not in { a.name for a in sp.abilities } and not force:
            await ctx.response.send_message(f"**{sp.name}** doesn't have an ability called `{ability}`.", ephemeral=True)
            return
    elif sp.abilities:
        ability_slug = next((a.name for a in sp.abilities if not a.is_hidden), sp.abilities[0].name)

    gender_key = gender.value.lower() if gender else "genderless"

    slot = await repository.add_boss_team_slot(
        user.id, species_id=sp.id, level=level, nickname=nickname, gender=gender_key, moves=resolved_moves,
        held_item=held_item, nature=(nature.value if nature else "Hardy"), ability=ability_slug,
        evs=ev_dict, ivs=iv_dict, shiny=shiny
    )

    move_list = ", ".join(move_display_name(m["name"]) for m in resolved_moves)
    await ctx.response.send_message(
        f"Added **{nickname or sp.name}** (Lv.{level} {sp.name}) to **{cfg['display_name']}**'s team, "
        f"slot {slot + 1}/6.\nMoves: {move_list}", ephemeral=True
    )


@boss_admin_group.command(name="removemon", description="[Owner] Remove a Pokémon from a boss's team")
@app_commands.describe(user="The boss to remove from", slot="Team slot to remove (1-6, see /pokemon boss team)")
@is_owner()
async def boss_removemon(ctx: Interaction, user: User, slot: app_commands.Range[int, 1, 6]):
    if await repository.remove_boss_team_slot(user.id, slot - 1):
        await ctx.response.send_message(f"Removed slot {slot} from {user.mention}'s boss team.", ephemeral=True)
    else:
        await ctx.response.send_message(f"{user.mention} doesn't have a Pokémon in slot {slot}.", ephemeral=True)


@boss_group.command(name="team", description="View a configured boss's current team")
@app_commands.describe(user="The boss to view")
async def boss_team(ctx: Interaction, user: User):
    cfg = await repository.get_boss_config(user.id)
    if not cfg:
        await ctx.response.send_message(f"{user.mention} isn't configured as a boss.", ephemeral=True)
        return
    team = await get_boss_team(user.id)
    if not team:
        await ctx.response.send_message(f"**{cfg['display_name']}** doesn't have a team configured yet.", ephemeral=True)
        return
    lines = [
        f"{i + 1}. {species_emoji(p['species_id'], True)} **{pokedisplay_naked(p)}** · "
        f"Lv.{p['level']} · {p['nature']}"
        + (f" · {p['held_item']}" if p.get("held_item") else "")
        for i, p in enumerate(team)
    ]
    await ctx.response.send_message(
        embed=Embed(title=f"{cfg['display_name']}'s Team ({len(team)}/6)", description="\n".join(lines), color=0x3B0000),
        ephemeral=True
    )


async def setup(bot) -> None:
    pass
