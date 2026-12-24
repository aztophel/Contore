from __future__ import annotations

import time
from random import betavariate, randint

from discord import Interaction
from discord.app_commands import allowed_contexts, choices, describe

from core import i18n
from core.choices import ChoiceSet
from core.text import cmd_mention

from pokemon.battle.gimmick_data import roll_wild_tera_type
from pokemon.commands import repository
from pokemon.commands.groups import pokemon_group
from pokemon.commands.reminders import schedule_hunt_notification
from pokemon.commands.spawning import LEGENDARY_MYTHICAL_LEVELS, LEVEL_RANGES_BY_RARITY, WildEncounter, roll_form, roll_gender, roll_ivs, roll_nature, roll_shiny, roll_wild_held_item, roll_wild_species
from pokemon.commands.team import get_battle_team
from pokemon.dex.species import Species
from pokemon.generations.ruleset import ALL_GENERATIONS, dex_ruleset_for
from pokemon.ui.battle_registry import ACTIVE_BATTLES
from pokemon.ui.battle_view import start_wild_encounter

HUNT_COOLDOWN_SECONDS = 3600

HUNT_AREAS: dict[str, tuple[str, ...]] = {
    "forest": ("Bug", "Grass", "Normal", "Poison", "Flying"),
    "ocean": ("Water", "Flying", "Ice"),
    "cave": ("Rock", "Ground", "Poison", "Dark", "Ghost"),
    "mountain": ("Rock", "Ground", "Fighting", "Flying", "Steel"),
    "plains": ("Normal", "Grass", "Flying", "Bug"),
    "city": ("Normal", "Electric", "Poison", "Steel", "Psychic"),
    "volcano": ("Fire", "Rock", "Ground"),
    "arctic": ("Ice", "Water", "Normal", "Rock"),
    "swamp": ("Water", "Grass", "Poison", "Bug", "Ground"),
    "sky": ("Flying", "Dragon", "Psychic"),
    "ruins": ("Psychic", "Ghost", "Rock", "Steel", "Fairy")
}


def _team_reference_level(team: list[dict]) -> int:
    levels = [p["level"] for p in team]
    return max(levels) if levels else 5


def hunt_rarity_bias(team_ref_level: int) -> dict[str, float]:
    if team_ref_level < 30:
        strength = (30 - team_ref_level) / 30
        return {
            "common": 1.0 + 1.5 * strength, "uncommon": 1.0 + 0.5 * strength,
            "rare": 1.0 - 0.35 * strength, "epic": 1.0 - 0.5 * strength
        }
    progress = min(1.0, (team_ref_level - 30) / 70)
    return {
        "rare": 1.0 + 0.3 * progress, "epic": 1.0 + 1.5 * progress,
        "legendary": 1.0 + 7.7 * progress, "mythical": 1.0 + 7.7 * progress
    }


def roll_hunt_level(species: Species, leveled_as_rarity: str, team_ref_level: int) -> tuple[int, bool]:
    fixed = LEGENDARY_MYTHICAL_LEVELS.get(species.id)
    if fixed is not None:
        return fixed, True
    lo, hi = LEVEL_RANGES_BY_RARITY.get(leveled_as_rarity, (2, 40))
    if lo == hi or leveled_as_rarity not in ("common", "uncommon") or team_ref_level >= 30:
        return (lo if lo == hi else randint(lo, hi)), False
    strength = max(0, (30 - team_ref_level) / 30)
    t = betavariate(1.0, 1.0 + 3.0 * strength)
    return max(lo, min(hi, lo + round(t * (hi - lo)))), False


def roll_hunt_encounter(
    team: list[dict], type_hints: list[str] | None, ruleset, habitat: str | None = None,
    *, rules_generation: int | None = None
) -> WildEncounter:
    rules = ALL_GENERATIONS.get(rules_generation, ruleset)
    team_ref_level = _team_reference_level(team)
    species, leveled_as = roll_wild_species(
        ruleset, type_hints=type_hints, rarity_bias=hunt_rarity_bias(team_ref_level),
        cr_neutral_legendary=team_ref_level >= 30
    )
    shiny = roll_shiny(rules.number)
    level, fixed = roll_hunt_level(species, leveled_as, team_ref_level)
    ivs = roll_ivs(rarity=species.rarity)
    nature = roll_nature(rules.number)
    gender = roll_gender(species)
    form_slug = roll_form(species, gender)
    held_item = roll_wild_held_item(species) if rules.mechanics.has_held_items else None
    return WildEncounter(
        species=species, level=level, fixed_level=fixed, shiny=shiny, ivs=ivs, nature=nature,
        gender=gender, form_slug=form_slug, held_item=held_item, leveled_as_rarity=leveled_as,
        tera_type=roll_wild_tera_type(species, form_slug), habitat=habitat
    )


AREA = ChoiceSet({ k: k.title() for k in HUNT_AREAS })


@pokemon_group.command(name="hunt", description="Go hunting for a Pokémon (1h cooldown).")
@describe(area="forest · ocean · cave · mountain · plains · city · volcano · arctic · swamp · sky · ruins")
@choices(area=AREA.choices)
@allowed_contexts(guilds=True, dms=True, private_channels=True)
async def pokemon_hunt(ctx: Interaction, area: str | None = None):
    area = AREA.resolve(area)
    lang = await i18n.get_user_language(ctx.user.id)
    if ctx.user.id in ACTIVE_BATTLES:
        await ctx.response.send_message(i18n.tr(lang, "pokemon.hunt.in_battle"), ephemeral=True)
        return
    if not await repository.has_starter(ctx.user.id):
        await ctx.response.send_message(i18n.tr(lang, "pokemon.hunt.need_starter", command=cmd_mention('pokemon starter')), ephemeral=True)
        return

    full_team = await get_battle_team(ctx.user.id)
    usable = [p for p in full_team if not p["fainted_at"]]
    if not usable:
        await ctx.response.send_message(i18n.tr(lang, "pokemon.hunt.all_fainted"), ephemeral=True)
        return

    now = time.time()
    existing_ready = await repository.get_hunt_cooldown(ctx.user.id)
    if existing_ready and existing_ready > now:
        await ctx.response.send_message(
            i18n.tr(lang, "pokemon.hunt.resting", timestamp=int(existing_ready)),
            ephemeral=True
        )
        return

    await ctx.response.defer()

    hunt_ready_at = now + HUNT_COOLDOWN_SECONDS
    await repository.set_hunt_cooldown(ctx.user.id, hunt_ready_at)
    if ctx.client:
        schedule_hunt_notification(ctx.client, ctx.user.id, hunt_ready_at)

    type_hints = HUNT_AREAS.get(area or "", [])
    cfg = await repository.get_pokemon_config(ctx.guild_id) if ctx.guild_id else {}
    ruleset = dex_ruleset_for(cfg)
    encounter = roll_hunt_encounter(usable, type_hints, ruleset, habitat=area, rules_generation=cfg.get("generation"))

    embed, file, view = await start_wild_encounter(
        ctx.client, ctx.user, full_team, encounter, channel_id=ctx.channel_id, guild_id=ctx.guild_id,
        hunt_trainer_id=ctx.user.id
    )
    view.title = embed.title = i18n.tr(view.lang, "pokemon.hunt.encounter_in", area=AREA.labels[area]) if area else i18n.tr(view.lang, "pokemon.hunt.encounter")
    message = await ctx.followup.send(embed=embed, file=file, view=view, wait=True)
    view.message = message


async def setup(bot) -> None:
    pass
