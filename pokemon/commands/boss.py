from __future__ import annotations

import re
from io import BytesIO
from json import dumps, loads

from discord import AllowedMentions, Attachment, Embed, File, Interaction, User, app_commands
from discord.app_commands import Choice

from core import i18n
from core.text import cmd_mention
from core.permissions import is_owner

from pokemon.battle.ai.profile import PRESETS, TRAITS, PersonalityError, parse_personality, trait_help
from pokemon.commands import boss_rewards, repository
from pokemon.commands.choice_sets import GENDER, NATURE, RANDOM_TERA, TERA_TYPE
from pokemon.commands.dex_search import resolve_species, species_autocomplete
from pokemon.commands.display import pokedisplay_naked, species_emoji
from pokemon.commands.groups import boss_admin_group, boss_reward_group, pokemon_group
from pokemon.commands.leveling import total_xp_for_level
from pokemon.commands.move_lookup import _resolve_move_slug
from pokemon.commands.moveset import move_display_name, move_pp
from pokemon.commands.stats import pokemon_max_hp
from pokemon.dex.species import get_default_repository as get_species_repo
from pokemon.dex.tera import fixed_tera_type
from pokemon.battle.gimmick_data import gmax_move_for
from pokemon.generations.ruleset import ALL_GENERATIONS
from pokemon.dex.stat_keys import CANONICAL_STAT, STAT_KEYS
from pokemon.ui.battle_view import start_boss_encounter

boss_group = app_commands.Group(name="boss", description=".", parent=pokemon_group)

_BOSS_PID_START = -1

_TEAM_GENERATION_CHOICES = [
    Choice(name=ruleset.display_name, value=number) for number, ruleset in sorted(ALL_GENERATIONS.items())
]


def server_generation(cfg: dict | None) -> int | None:
    if not cfg:
        return None
    caps = [g for g in (cfg.get("generation"), cfg.get("dex_cap_generation")) if g]
    return min(caps) if caps else None


def _team_label(generation: int, lang: str) -> str:
    if generation == 0:
        return i18n.tr(lang, "pokemon.commands.boss.team_label_default")
    ruleset = ALL_GENERATIONS.get(generation)
    return i18n.tr(lang, "pokemon.commands.boss.team_label_gen", name=ruleset.display_name if ruleset else f"Gen {generation}")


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


def _json_column(value, default):
    value = loads(value) if isinstance(value, str) else value
    return default if value is None else value


def _boss_pokedata(slot_index: int, row: dict) -> dict:
    species_repo = get_species_repo()
    species = species_repo.get(row["species_id"])
    growth_rate = species.growth_rate if species else "medium"
    moves = _json_column(row["moves"], [])
    ivs = { k: 31 for k in STAT_KEYS } | _json_column(row["ivs"], {})
    evs = _json_column(row["evs"], {})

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
        "team_left_at": None,
        "tera_type": row.get("tera_type"),
        "dynamax_level": row.get("dynamax_level", 10),
        "gigantamax": row.get("gigantamax", 0)
    }
    p["current_hp"] = pokemon_max_hp(p, species) if species else 1
    return p


async def get_boss_team(user_id: int, server_generation: int | None = None) -> list[dict]:
    rows = await repository.get_boss_team_slots_for_generation(user_id, server_generation)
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
    lang = await i18n.get_user_language(ctx.user.id)
    traits = [f"{head}{t}=" for t in TRAITS if t.startswith(tail)]
    if head:
        return [Choice(name=o[:100], value=o[:100]) for o in traits[:25]]
    presets = [o for o in (*PRESETS, "random", *(f"random:{p}" for p in PRESETS)) if tail in o]
    return ([Choice(name=f"{o} — {_preset_blurb(o, lang)}"[:100], value=o) for o in presets]
            + [Choice(name=o, value=o) for o in traits])[:25]


_PERSONALITY_TOKEN = re.compile(r"^(.*[\s,;])?([^\s,;]*)$", re.DOTALL)


async def _bad_personality(user_id: int, error: ValueError) -> str:
    lang = await i18n.get_user_language(user_id)
    if isinstance(error, PersonalityError):
        detail = i18n.tr(lang, f"pokemon.commands.boss.personality_error.{error.key}", **error.params)
    else:
        detail = str(error)
    return i18n.tr(lang, "pokemon.commands.boss.bad_personality", error=detail)


def _preset_blurb(option: str, lang: str) -> str:
    if option == "random":
        return i18n.tr(lang, "pokemon.commands.boss.preset_random")
    if option.startswith("random:"):
        return i18n.tr(lang, "pokemon.commands.boss.preset_random_variation", preset=option.split(':', 1)[1])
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
        await ctx.response.send_message(await _bad_personality(ctx.user.id, ex), ephemeral=True)
        return
    await repository.upsert_boss_config(
        user.id, display_name=display_name, accept_label=accept_label, decline_label=decline_label,
        challenge_line=challenge_line, configured_by=ctx.user.id, ai_goodness=goodness, ai_personality=personality
    )
    _invalidate_cache()
    await ctx.response.send_message(
        await i18n.t(ctx.user.id, "pokemon.commands.boss.set_done", user=user.mention, display_name=display_name, cmd_mention=cmd_mention('pokeboss addmon')), ephemeral=True
    )


@boss_admin_group.command(name="ai", description="[Owner] Show or change a boss's AI goodness and personality")
@app_commands.describe(user="The boss", **_AI_DESCRIBE)
@app_commands.autocomplete(personality=personality_autocomplete)
@is_owner()
async def boss_ai(ctx: Interaction, user: User, goodness: app_commands.Range[float, 0.0, 1.0] | None = None, personality: str | None = None):
    try:
        personality = _validated_personality(personality)
    except ValueError as ex:
        await ctx.response.send_message(await _bad_personality(ctx.user.id, ex), ephemeral=True)
        return
    if goodness is not None or personality is not None:
        if not await repository.set_boss_ai(user.id, goodness=goodness, personality=personality):
            await ctx.response.send_message(await i18n.t(ctx.user.id, "pokemon.commands.boss.not_a_boss", user=user.mention), ephemeral=True)
            return
    cfg = await repository.get_boss_config(user.id)
    if not cfg:
        await ctx.response.send_message(await i18n.t(ctx.user.id, "pokemon.commands.boss.not_a_boss", user=user.mention), ephemeral=True)
        return
    shown = parse_personality(cfg.get("ai_personality") or "balanced")
    lang = await i18n.get_user_language(ctx.user.id)
    traits = "\n".join(i18n.tr(lang, "pokemon.commands.boss.trait_line", trait=f"{t:<16}", value=getattr(shown, t), help=trait_help(t, lang)) for t in TRAITS)
    note = "" if (cfg.get("ai_personality") or "").lower().find("random") < 0 else \
        "\n" + i18n.tr(lang, "pokemon.commands.boss.ai_random_note")
    await ctx.response.send_message(
        i18n.tr(lang, "pokemon.commands.boss.ai_summary", name=cfg['display_name'], goodness=cfg.get('ai_goodness', 1.0),
                personality=cfg.get('ai_personality') or 'balanced', note=note, traits=traits), ephemeral=True
    )


@boss_admin_group.command(name="unset", description="[Owner] Remove a user's boss-battle configuration")
@app_commands.describe(user="The user to remove boss status from")
@is_owner()
async def boss_unset(ctx: Interaction, user: User):
    if await repository.delete_boss_config(user.id):
        _invalidate_cache()
        await ctx.response.send_message(await i18n.t(ctx.user.id, "pokemon.commands.boss.unset_done", user=user.mention), ephemeral=True)
    else:
        await ctx.response.send_message(await i18n.t(ctx.user.id, "pokemon.commands.boss.unset_not_a_boss", user=user.mention), ephemeral=True)


@boss_admin_group.command(name="list", description="[Owner] List every configured boss battle")
@is_owner()
async def boss_list(ctx: Interaction):
    ids = await repository.get_all_boss_user_ids()
    if not ids:
        await ctx.response.send_message(await i18n.t(ctx.user.id, "pokemon.commands.boss.list_empty"), ephemeral=True)
        return
    lines = []
    for uid in ids:
        cfg = await repository.get_boss_config(uid)
        team = await repository.get_boss_team_slots(uid)
        extra = len(await repository.get_boss_team_generations(uid)) - 1
        key = "list_line" if extra <= 0 else "list_line_extra_one" if extra == 1 else "list_line_extra"
        lines.append(await i18n.t(ctx.user.id, f"pokemon.commands.boss.{key}", id=uid, name=cfg['display_name'], count=len(team), extra=extra))
    await ctx.response.send_message(
        embed=Embed(title=await i18n.t(ctx.user.id, "pokemon.commands.boss.list_title"), description="\n".join(lines), color=0x3B0000),
        ephemeral=True
    )


def _parse_stat_pairs(text: str) -> dict[str, int]:
    out = {}
    for pair in text.split():
        if ":" not in pair:
            continue
        k, v = pair.split(":", 1)
        k = CANONICAL_STAT.get(k.lower(), k.lower())
        if k in STAT_KEYS:
            out[k] = int(v)
    return out


def _clearable(text: str | None) -> str | None:
    return None if text is None or text.strip().lower() in ("-", "none") else text


async def _fail(ctx: Interaction, key: str, **fmt) -> None:
    await ctx.response.send_message(await i18n.t(ctx.user.id, f"pokemon.commands.boss.{key}", **fmt), ephemeral=True)


async def _validated_fields(
    ctx: Interaction, sp, *, moves: str | None, evs: str | None, ivs: str | None, ability: str | None, force: bool,
    base_evs: dict | None = None, base_ivs: dict | None = None
) -> dict | None:
    fields: dict = {}
    if moves is not None:
        names = [m.strip() for m in moves.split(",") if m.strip()][:4]
        if not names and not force:
            await _fail(ctx, "need_a_move")
            return None
        resolved = []
        for m in names:
            slug = _resolve_move_slug(m)
            if not slug:
                await _fail(ctx, "move_unresolved", m=m)
                return None
            resolved.append({"name": slug, "pp": move_pp(slug), "max_pp": move_pp(slug)})
        fields["moves"] = resolved
    if evs is not None:
        fields["evs"] = (base_evs or {}) | _parse_stat_pairs(evs)
        if sum(fields["evs"].values()) > 510 and not force:
            await _fail(ctx, "evs_too_high")
            return None
    if ivs is not None:
        fields["ivs"] = (base_ivs or {k: 31 for k in STAT_KEYS}) | _parse_stat_pairs(ivs)
    if ability is not None:
        slug = ability.strip().lower().replace(" ", "-")
        if slug not in {a.name for a in sp.abilities} and not force:
            await _fail(ctx, "bad_ability", sp=sp.name, ability=ability)
            return None
        fields["ability"] = slug
    return fields


def _default_ability(sp) -> str | None:
    return next((a.name for a in sp.abilities if not a.is_hidden), sp.abilities[0].name) if sp.abilities else None


def _chosen_tera(sp, tera_type: str | None) -> str | None:
    return fixed_tera_type(sp) or (None if tera_type in (None, RANDOM_TERA) else tera_type)


@boss_admin_group.command(name="addmon", description="[Owner] Add a Pokémon to a boss's team")
@app_commands.describe(
    species="Species name/dex number",
    moves="Up to 4 moves, comma-separated", nature="Nature",
    ability="Ability (defaults to the species' first standard ability)",
    gender="Gender", evs="EVs as 'stat:value' pairs",
    ivs="IVs as 'stat:value' pairs",
    force="Force a mon through, regardless of legality",
    tera_type="Tera type (defaults to one of its own types; Terapagos is always Stellar)",
    dynamax_level="Dynamax level, 0-10 (default 10)",
    gigantamax="Give it the Gigantamax factor (only matters for species with a G-Max move)",
    generation="Only use this Pokémon on servers limited to this generation or newer (default: all servers)"
)
@app_commands.autocomplete(species=species_autocomplete)
@app_commands.choices(
    nature=NATURE.choices, gender=GENDER.choices, tera_type=TERA_TYPE.choices, generation=_TEAM_GENERATION_CHOICES
)
@is_owner()
async def boss_addmon(
    ctx: Interaction, user: User, species: str, level: app_commands.Range[int, 1, 255], moves: str,
    nickname: str | None = None, held_item: str | None = None, nature: str | None = None,
    ability: str | None = None, gender: str | None = None, evs: str | None = None, ivs: str | None = None,
    shiny: bool = False, force: bool = False, tera_type: str | None = None,
    dynamax_level: app_commands.Range[int, 0, 10] = 10, gigantamax: bool = False,
    generation: Choice[int] | None = None
):
    team_gen = generation.value if generation else 0
    lang = await i18n.get_user_language(ctx.user.id)
    cfg = await repository.get_boss_config(user.id)
    if not cfg:
        await ctx.response.send_message(await i18n.t(ctx.user.id, "pokemon.commands.boss.not_set_up", user=user.mention, cmd_mention=cmd_mention('pokeboss set')), ephemeral=True)
        return

    sp = resolve_species(species)
    if not sp:
        await _fail(ctx, "no_species", species=species)
        return

    existing = await repository.get_boss_team_slots(user.id, team_gen)
    if len(existing) >= 6:
        await ctx.response.send_message(i18n.tr(lang, "pokemon.commands.boss.team_full_gen", cfg=cfg['display_name'], team=_team_label(team_gen, lang)), ephemeral=True)
        return
    if gigantamax and gmax_move_for(sp.id, None) is None and not force:
        await ctx.response.send_message(i18n.tr(lang, "pokemon.commands.boss.no_gmax_form", species=sp.name), ephemeral=True)
        return

    fields = await _validated_fields(ctx, sp, moves=moves, evs=evs, ivs=ivs, ability=ability, force=force)
    if fields is None:
        return

    tera = _chosen_tera(sp, TERA_TYPE.resolve(tera_type))
    slot = await repository.add_boss_team_slot(
        user.id, species_id=sp.id, level=level, nickname=nickname, gender=(GENDER.resolve(gender) or "Genderless").lower(),
        moves=fields["moves"], held_item=held_item, nature=NATURE.resolve(nature) or "Hardy",
        ability=fields.get("ability", _default_ability(sp)), evs=fields.get("evs", {}),
        ivs=fields.get("ivs", {k: 31 for k in STAT_KEYS}), shiny=shiny, tera_type=tera, dynamax_level=dynamax_level,
        gigantamax=gigantamax, generation=team_gen
    )

    move_list = ", ".join(move_display_name(m["name"]) for m in fields["moves"])
    await ctx.response.send_message(
        i18n.tr(
            lang, "pokemon.commands.boss.mon_added_gen", name=nickname or sp.name, level=level, species=sp.name,
            boss=cfg['display_name'], team=_team_label(team_gen, lang), number=slot + 1, moves=move_list,
            tera=tera or i18n.tr(lang, "pokemon.commands.boss.tera_rolled")
        ),
        ephemeral=True
    )


@boss_admin_group.command(name="editmon", description="[Owner] Edit a Pokémon on a boss's team")
@app_commands.describe(
    user="The boss", slot="Team slot to edit (1-6, see /pokemon boss team)",
    generation="Which generation's team the slot belongs to (default: the default team)",
    species="Change the species (name/dex number)", level="New level",
    moves="Replace its moves: up to 4, comma-separated", nickname="New nickname ('-' to remove it)",
    held_item="New held item ('-' to remove it)", nature="New nature", ability="New ability",
    gender="New gender", evs="EVs to change, as 'stat:value' pairs (other stats are kept)",
    ivs="IVs to change, as 'stat:value' pairs (other stats are kept)", shiny="Make it shiny or not",
    tera_type="New Tera type (Random re-rolls it each battle; Terapagos is always Stellar)",
    dynamax_level="New Dynamax level, 0-10", gigantamax="Give or remove the Gigantamax factor",
    force="Force the change through, regardless of legality"
)
@app_commands.autocomplete(species=species_autocomplete)
@app_commands.choices(
    nature=NATURE.choices, gender=GENDER.choices, tera_type=TERA_TYPE.choices, generation=_TEAM_GENERATION_CHOICES
)
@is_owner()
async def boss_editmon(
    ctx: Interaction, user: User, slot: app_commands.Range[int, 1, 6], generation: Choice[int] | None = None,
    species: str | None = None, level: app_commands.Range[int, 1, 255] | None = None, moves: str | None = None,
    nickname: str | None = None, held_item: str | None = None, nature: str | None = None,
    ability: str | None = None, gender: str | None = None, evs: str | None = None, ivs: str | None = None,
    shiny: bool | None = None, tera_type: str | None = None, dynamax_level: app_commands.Range[int, 0, 10] | None = None,
    gigantamax: bool | None = None, force: bool = False
):
    team_gen = generation.value if generation else 0
    lang = await i18n.get_user_language(ctx.user.id)
    rows = await repository.get_boss_team_slots(user.id, team_gen)
    if slot > len(rows):
        await ctx.response.send_message(
            i18n.tr(lang, "pokemon.commands.boss.slot_empty_gen", user=user.mention, slot=slot, team=_team_label(team_gen, lang)),
            ephemeral=True
        )
        return
    row = rows[slot - 1]
    species_repo = get_species_repo()
    sp = species_repo.get(row["species_id"])
    if species is not None:
        sp = resolve_species(species)
        if not sp:
            await _fail(ctx, "no_species", species=species)
            return
    if sp is None:
        await _fail(ctx, "no_species", species=str(row["species_id"]))
        return

    fields = await _validated_fields(
        ctx, sp, moves=moves, evs=evs, ivs=ivs, ability=ability, force=force,
        base_evs=_json_column(row["evs"], {}), base_ivs={k: 31 for k in STAT_KEYS} | _json_column(row["ivs"], {})
    )
    if fields is None:
        return
    if species is not None:
        fields["species_id"] = sp.id
        fields.setdefault("ability", _default_ability(sp))
    if level is not None:
        fields["level"] = level
    if nickname is not None:
        fields["nickname"] = _clearable(nickname)
    if held_item is not None:
        fields["held_item"] = _clearable(held_item)
    if nature is not None:
        fields["nature"] = NATURE.resolve(nature)
    if gender is not None:
        fields["gender"] = GENDER.resolve(gender).lower()
    if shiny is not None:
        fields["shiny"] = shiny
    if dynamax_level is not None:
        fields["dynamax_level"] = dynamax_level
    if gigantamax is not None:
        if gigantamax and gmax_move_for(sp.id, None) is None and not force:
            await ctx.response.send_message(i18n.tr(lang, "pokemon.commands.boss.no_gmax_form", species=sp.name), ephemeral=True)
            return
        fields["gigantamax"] = gigantamax
    tera_choice = TERA_TYPE.resolve(tera_type)
    if tera_choice is not None:
        if fixed_tera_type(sp):
            await ctx.response.send_message(i18n.tr(lang, "pokemon.commands.boss.tera_fixed", species=sp.name), ephemeral=True)
            return
        fields["tera_type"] = _chosen_tera(sp, tera_choice)
    elif species is not None:
        fields["tera_type"] = _chosen_tera(sp, None)

    if not fields:
        await _fail(ctx, "nothing_to_edit")
        return
    await repository.update_boss_team_slot(user.id, slot - 1, fields, team_gen)
    cfg = await repository.get_boss_config(user.id)
    await ctx.response.send_message(
        i18n.tr(
            lang, "pokemon.commands.boss.mon_edited", name=fields.get("nickname") or row.get("nickname") or sp.name,
            boss=cfg["display_name"] if cfg else user.mention, team=_team_label(team_gen, lang), number=slot,
            changes=", ".join(k.replace("_id", "").replace("_", " ") for k in fields)
        ),
        ephemeral=True
    )


@boss_admin_group.command(name="removemon", description="[Owner] Remove a Pokémon from a boss's team")
@app_commands.describe(
    user="The boss to remove from", slot="Team slot to remove (1-6, see /pokemon boss team)",
    generation="Which generation's team to remove from (default: the default team)"
)
@app_commands.choices(generation=_TEAM_GENERATION_CHOICES)
@is_owner()
async def boss_removemon(
    ctx: Interaction, user: User, slot: app_commands.Range[int, 1, 6], generation: Choice[int] | None = None
):
    team_gen = generation.value if generation else 0
    lang = await i18n.get_user_language(ctx.user.id)
    if await repository.remove_boss_team_slot(user.id, slot - 1, team_gen):
        await ctx.response.send_message(
            i18n.tr(lang, "pokemon.commands.boss.slot_removed_gen", slot=slot, user=user.mention, team=_team_label(team_gen, lang)),
            ephemeral=True
        )
    else:
        await ctx.response.send_message(
            i18n.tr(lang, "pokemon.commands.boss.slot_empty_gen", user=user.mention, slot=slot, team=_team_label(team_gen, lang)),
            ephemeral=True
        )


@boss_group.command(name="team", description="View a configured boss's current team")
@app_commands.describe(
    user="The boss to view",
    generation="Show the team for this generation"
)
@app_commands.choices(generation=_TEAM_GENERATION_CHOICES)
async def boss_team(ctx: Interaction, user: User, generation: Choice[int] | None = None):
    cfg = await repository.get_boss_config(user.id)
    if not cfg:
        await ctx.response.send_message(await i18n.t(ctx.user.id, "pokemon.commands.boss.not_a_boss", user=user.mention), ephemeral=True)
        return
    if generation:
        wanted = generation.value
    elif ctx.guild_id:
        wanted = server_generation(await repository.get_pokemon_config(ctx.guild_id))
    else:
        wanted = None
    team = await get_boss_team(user.id, wanted)
    if not team:
        await ctx.response.send_message(await i18n.t(ctx.user.id, "pokemon.commands.boss.no_team", cfg=cfg['display_name']), ephemeral=True)
        return
    lang = await i18n.get_user_language(ctx.user.id)
    lines = [
        i18n.tr(lang, "pokemon.commands.boss.team_line_item" if p.get("held_item") else "pokemon.commands.boss.team_line",
                number=i + 1, emoji=species_emoji(p['species_id'], True), name=pokedisplay_naked(p), level=p['level'],
                nature=p['nature'], held_item=p.get("held_item"))
        + (i18n.tr(lang, "pokemon.commands.boss.team_suffix_tera", tera=p["tera_type"]) if p.get("tera_type") else "")
        + (i18n.tr(lang, "pokemon.commands.boss.team_suffix_gigantamax") if p.get("gigantamax") else "")
        for i, p in enumerate(team)
    ]
    configured = await repository.get_boss_team_generations(user.id)
    embed = Embed(
        title=i18n.tr(lang, "pokemon.commands.boss.team_title", boss=cfg['display_name'], count=len(team)),
        description="\n".join(lines), color=0x3B0000
    )
    if len(configured) > 1:
        embed.set_footer(text=i18n.tr(lang, "pokemon.commands.boss.teams_configured", teams=", ".join(_team_label(g, lang) for g in configured)))
    await ctx.response.send_message(embed=embed, ephemeral=True)


_TEMPLATE = {
    "rules": [
        { "id": "payout", "description": "50k-100k every time it's beaten", "on": "win", "rewards": [{ "type": "money", "min": 50000, "max": 100000 }] },
        { "id": "first-clear", "description": "the first trainer ever to win picks one of the boss's Pokémon at Lv.125", "on": "win", "recipients": "first", "limit": { "scope": "boss", "max": 1 }, "rewards": [{ "type": "boss_pokemon", "mode": "choose", "count": 1, "level": 125 }] },
        { "id": "flawless", "description": "no Pokémon fainted and no items: a Rare-ish prize, once per trainer per week", "on": "win", "when": { "all": [{ "fact": "fainted", "op": "==", "value": 0 }, { "fact": "items_used", "op": "==", "value": 0 }]}, "limit": { "scope": "trainer", "per_days": 7 }, "rewards": [{ "type": "item", "item": "Max Revive", "qty": 2 }] }
    ]
}


async def _require_boss(ctx: Interaction, user: User) -> dict | None:
    cfg = await repository.get_boss_config(user.id)
    if not cfg:
        await ctx.response.send_message(await i18n.t(ctx.user.id, "pokemon.commands.boss.not_set_up", user=user.mention, cmd_mention=cmd_mention('pokeboss set')), ephemeral=True)
    return cfg


async def _error_text(user_id: int, errors: list[str]) -> str:
    lang = await i18n.get_user_language(user_id)
    shown = "\n".join(f"• {e}" for e in errors[:12])
    more = "\n" + i18n.tr(lang, "pokemon.commands.boss.reward_errors_more", count=len(errors) - 12) if len(errors) > 12 else ""
    return i18n.tr(lang, "pokemon.commands.boss.reward_errors", errors=shown, more=more)[:1900]


async def _rule_autocomplete(ctx: Interaction, current: str) -> list[Choice[str]]:
    user = getattr(ctx.namespace, "user", None)
    if user is None:
        return []

    rules, _ = boss_rewards.parse_document(await repository.get_boss_rewards_doc(user.id))
    return [
        Choice(name=r["id"][:100], value=r["id"])
        for r in rules if isinstance(r, dict) and current.lower() in str(r.get("id", "")).lower()
    ][:25]


@boss_reward_group.command(name="show", description="[Owner] Show a boss's reward rules")
@is_owner()
async def reward_show(ctx: Interaction, user: User):
    if not await _require_boss(ctx, user):
        return

    doc = await repository.get_boss_rewards_doc(user.id)
    pretty = dumps(loads(doc), indent=2, ensure_ascii=False)
    if len(pretty) < 1800:
        await ctx.response.send_message(f"```json\n{pretty}\n```", ephemeral=True)
    else:
        await ctx.response.send_message(file=File(BytesIO(pretty.encode()), "rewards.json"), ephemeral=True)


@boss_reward_group.command(name="set", description="[Owner] Replace a boss's reward rules with a JSON document")
@app_commands.describe(user="The boss", file="A .json file with the reward document", json="...or paste the JSON here")
@is_owner()
async def reward_set(ctx: Interaction, user: User, file: Attachment | None = None, json: str | None = None):
    if not await _require_boss(ctx, user):
        return
    if (file is None) == (json is None):
        await ctx.response.send_message(await i18n.t(ctx.user.id, "pokemon.commands.boss.reward_need_file_or_json", cmd_mention=cmd_mention('pokeboss reward template')), ephemeral=True)
        return

    text = json if json is not None else (await file.read()).decode("utf-8", "replace")
    rules, errors = boss_rewards.parse_document(text, lang=await i18n.get_user_language(ctx.user.id))
    if errors:
        await ctx.response.send_message(await _error_text(ctx.user.id, errors), ephemeral=True)
        return

    await repository.set_boss_rewards_doc(user.id, dumps({"rules": rules}))
    await ctx.response.send_message(await i18n.t(ctx.user.id, "pokemon.commands.boss.reward_saved.one" if len(rules) == 1 else "pokemon.commands.boss.reward_saved.other", count=len(rules), user=user.mention), ephemeral=True)


@boss_reward_group.command(name="add", description="[Owner] Add (or replace, by id) a single reward rule")
@app_commands.describe(user="The boss", rule="One rule as a JSON object")
@is_owner()
async def reward_add(ctx: Interaction, user: User, rule: str):
    if not await _require_boss(ctx, user):
        return

    try:
        new_rule = loads(rule)
    except ValueError as e:
        await ctx.response.send_message(await i18n.t(ctx.user.id, "pokemon.commands.boss.invalid_json", e=e), ephemeral=True)
        return

    existing, _ = boss_rewards.parse_document(await repository.get_boss_rewards_doc(user.id))
    replaced = isinstance(new_rule, dict) and any(r.get("id") == new_rule.get("id") for r in existing)
    merged = [r for r in existing if not (isinstance(new_rule, dict) and r.get("id") == new_rule.get("id"))] + [new_rule]
    rules, errors = boss_rewards.parse_document({"rules": merged}, lang=await i18n.get_user_language(ctx.user.id))
    if errors:
        await ctx.response.send_message(await _error_text(ctx.user.id, errors), ephemeral=True)
        return

    await repository.set_boss_rewards_doc(user.id, dumps({"rules": rules}))
    await ctx.response.send_message(await i18n.t(ctx.user.id, "pokemon.commands.boss.reward_rule_replaced" if replaced else "pokemon.commands.boss.reward_rule_added", rule=new_rule['id'], count=len(rules)), ephemeral=True)


@boss_reward_group.command(name="remove", description="[Owner] Remove one reward rule")
@app_commands.autocomplete(rule_id=_rule_autocomplete)
@is_owner()
async def reward_remove(ctx: Interaction, user: User, rule_id: str):
    if not await _require_boss(ctx, user):
        return

    rules, _ = boss_rewards.parse_document(await repository.get_boss_rewards_doc(user.id))
    kept = [r for r in rules if r.get("id") != rule_id]
    if len(kept) == len(rules):
        await ctx.response.send_message(await i18n.t(ctx.user.id, "pokemon.commands.boss.no_such_rule", rule_id=rule_id), ephemeral=True)
        return

    await repository.set_boss_rewards_doc(user.id, dumps({ "rules": kept }))
    await ctx.response.send_message(await i18n.t(ctx.user.id, "pokemon.commands.boss.reward_rule_removed", rule_id=rule_id), ephemeral=True)


@boss_reward_group.command(name="clear", description="[Owner] Remove every reward rule from a boss")
@is_owner()
async def reward_clear(ctx: Interaction, user: User):
    if not await _require_boss(ctx, user):
        return

    await repository.set_boss_rewards_doc(user.id, dumps({ "rules": [] }))
    await ctx.response.send_message(await i18n.t(ctx.user.id, "pokemon.commands.boss.reward_cleared", user=user.mention), ephemeral=True)


@boss_reward_group.command(name="template", description="[Owner] Get an example reward document and a list of the facts you can test")
@is_owner()
async def reward_template(ctx: Interaction):
    lang = await i18n.get_user_language(ctx.user.id)
    facts = "\n".join(f"`{name}` ({kind}): {boss_rewards.fact_description(name, lang)}" for name, (kind, _) in boss_rewards.FACTS.items())
    embed = Embed(
        title=i18n.tr(lang, "pokemon.commands.boss.reward_template.title"), color=0x3B0000,
        description=i18n.tr(lang, "pokemon.commands.boss.reward_template.body", facts=facts
    )[:4000])
    await ctx.response.send_message(embed=embed, file=File(BytesIO(dumps(_TEMPLATE, indent=2).encode()), "boss-rewards-example.json"), ephemeral=True)


@boss_reward_group.command(name="claims", description="[Owner] See who has already claimed a boss's limited rewards")
@app_commands.autocomplete(rule_id=_rule_autocomplete)
@is_owner()
async def reward_claims(ctx: Interaction, user: User, rule_id: str | None = None):
    rows = await repository.list_boss_claims(user.id, rule_id)
    if not rows:
        await ctx.response.send_message(await i18n.t(ctx.user.id, "pokemon.commands.boss.no_claims"), ephemeral=True)
        return

    lang = await i18n.get_user_language(ctx.user.id)
    lines = [i18n.tr(lang, "pokemon.commands.boss.claim_line", rule_id=r['rule_id'], claimer=r['claimer_id'], claims=r['claims'], last=r['last_claimed_at'][:10]) for r in rows]
    await ctx.response.send_message("\n".join(lines)[:1900], ephemeral=True, allowed_mentions=AllowedMentions.none())


@boss_reward_group.command(name="resetclaims", description="[Owner] Let a limited reward be earned again")
@app_commands.describe(trainer="Only reset this trainer's claim (default: everyone's)")
@app_commands.autocomplete(rule_id=_rule_autocomplete)
@is_owner()
async def reward_resetclaims(ctx: Interaction, user: User, rule_id: str, trainer: User | None = None):
    n = await repository.reset_boss_claims(user.id, rule_id, trainer.id if trainer else None)
    await ctx.response.send_message(await i18n.t(ctx.user.id, "pokemon.commands.boss.claims_cleared.one" if n == 1 else "pokemon.commands.boss.claims_cleared.other", count=n, rule_id=rule_id), ephemeral=True)


@boss_reward_group.command(name="markclaimed", description="[Owner] Record that someone already claimed a limited reward")
@app_commands.autocomplete(rule_id=_rule_autocomplete)
@is_owner()
async def reward_markclaimed(ctx: Interaction, user: User, rule_id: str, trainer: User):
    await repository.claim_boss_reward(user.id, rule_id, trainer.id, scope="trainer", max_claims=None, per_days=None)
    await ctx.response.send_message(await i18n.t(ctx.user.id, "pokemon.commands.boss.reward_claim_marked", rule_id=rule_id, trainer=trainer.mention), ephemeral=True, allowed_mentions=AllowedMentions.none())


@boss_group.command(name="claim", description="Re-send any boss prize you haven't picked up yet")
async def boss_claim(ctx: Interaction):
    rows = [r for r in await repository.get_pending_boss_rewards() if r["trainer_id"] == ctx.user.id]
    if not rows:
        await ctx.response.send_message(await i18n.t(ctx.user.id, "pokemon.commands.boss.no_unclaimed_prizes"), ephemeral=True)
        return

    await ctx.response.send_message(await i18n.t(ctx.user.id, "pokemon.commands.boss.unclaimed.one" if len(rows) == 1 else "pokemon.commands.boss.unclaimed.other", count=len(rows)), ephemeral=True)
    for row in rows[:5]:
        view = boss_rewards.view_for_pending(row)
        if view is not None:
            cfg = await repository.get_boss_config(row["boss_user_id"])
            name = (cfg or {}).get("display_name", "a boss")
            await ctx.followup.send(await i18n.t(ctx.user.id, "pokemon.commands.boss.prize_from", name=name), view=view, ephemeral=True)


async def setup(bot) -> None:
    pass
