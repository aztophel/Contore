from __future__ import annotations

from discord import Embed, Interaction, app_commands

from core import i18n
from core.choices import ChoiceSet

from pokemon.commands import repository
from pokemon.commands.catching import exact_catch_result
from pokemon.commands.dex_search import resolve_species, species_autocomplete
from pokemon.commands.groups import pokemon_group
from pokemon.commands.resolve import resolve_owned_pokemon
from pokemon.dex.items_repo import POKEBALL_DATA, POKEBALL_EMOJI

_BALL_NAMES = tuple(POKEBALL_DATA.keys())
BALL = ChoiceSet(_BALL_NAMES)
STATUS = ChoiceSet(("None", "Burn", "Poison", "Bad Poison", "Paralysis", "Sleep", "Freeze"))


@pokemon_group.command(name="cr", description="Calculate the exact catch probability for a Pokémon under specific conditions")
@app_commands.describe(
    pokemon="Species name or dex number",
    ball="Poké Ball to calculate odds for",
    hp_percent="Wild Pokémon's remaining HP as a percentage",
    status="Status condition currently affecting the wild Pokémon",
    level="The wild Pokémon's level",
    turn="Battle turn number",
    is_night="Whether it's currently night out",
    area="Hunt area (for Dive/Dusk Balls)",
    already_caught="Whether you've caught this species before",
    my_active_pokemon="Your active Pokémon",
    use_my_team_level="Apply the level-gap penalty using your team's strongest level"
)
@app_commands.autocomplete(pokemon=species_autocomplete)
@app_commands.choices(ball=BALL.choices, status=STATUS.choices)
async def pokemon_cr(
    ctx: Interaction,
    pokemon: str,
    ball: str | None = None,
    hp_percent: float = 100.0,
    status: str | None = None,
    turn: int = 1,
    is_night: bool = False,
    area: str | None = None,
    level: int | None = None,
    already_caught: bool | None = None,
    my_active_pokemon: str | None = None,
    use_my_team_level: bool = True
):
    species = resolve_species(pokemon)
    if species is None:
        await ctx.response.send_message(await i18n.t(ctx.user.id, "pokemon.commands.cr.no_pokemon_found", pokemon=pokemon), ephemeral=True)
        return

    ball_name = BALL.resolve(ball) or "Poké Ball"
    ball_data = POKEBALL_DATA.get(ball_name)
    if ball_data is None:
        await ctx.response.send_message(await i18n.t(ctx.user.id, "pokemon.commands.cr.invalid_ball", ball_name=ball_name), ephemeral=True)
        return

    status_name = STATUS.resolve(status)
    status_key = None if status_name in (None, "None") else status_name.lower().replace(" ", "_")
    hp_pct = max(0.0, min(100.0, hp_percent)) / 100.0

    dex_seen = await repository.get_pokedex_seen(ctx.user.id)
    caught_before = already_caught if already_caught is not None else (species.id in dex_seen)
    caught_ids = dex_seen if caught_before else (dex_seen - {species.id})

    my_pokemon = None
    if my_active_pokemon:
        resolved = await resolve_owned_pokemon(ctx, my_active_pokemon)
        if resolved and resolved["owner_id"] == ctx.user.id:
            my_pokemon = resolved

    my_ref_level = None
    if use_my_team_level and level is not None:
        team = await repository.get_user_pokemon(ctx.user.id)
        if team:
            my_ref_level = max(p["level"] for p in team)

    result = exact_catch_result(
        species, ball_name, ball_data, hp_pct=hp_pct, status=status_key,
        wild_gender=my_pokemon.get("gender", "genderless") if my_pokemon else "genderless",
        my_species_id=my_pokemon["species_id"] if my_pokemon else None,
        my_level=my_pokemon["level"] if my_pokemon else None,
        my_gender=my_pokemon.get("gender") if my_pokemon else None,
        dex_seen=caught_ids, turn=max(1, turn), is_night=is_night, habitat=(area or "").strip().lower() or None, my_ref_level=my_ref_level, wild_level=level,
        generation=await repository.guild_generation(ctx.guild_id)
    )

    lang = await i18n.get_user_language(ctx.user.id)

    def t(key: str, /, **fmt) -> str:
        return i18n.tr(lang, f"pokemon.commands.cr.{key}", **fmt)

    embed = Embed(
        title=f"{t('title')} \u200b · \u200b {POKEBALL_EMOJI.get(ball_name, '🔴')} {ball_name} \u200b · \u200b {species.name}",
        color=0x2ECC71 if result["overall_prob"] >= 0.5 else 0xE67E22 if result["overall_prob"] >= 0.15 else 0xE74C3C
    )
    embed.add_field(name=t("field.catch_rate"), value=f"{species.catch_rate}/255", inline=True)
    embed.add_field(name=t("field.hp"), value=f"{hp_percent:.0f}%", inline=True)
    embed.add_field(name=t("field.status"), value=status.value if status and status.value != "None" else "—", inline=True)
    if level is not None:
        embed.add_field(name=t("field.wild_level"), value=str(level), inline=True)
        if my_ref_level is not None:
            embed.add_field(name=t("field.reference_level"), value=str(my_ref_level), inline=True)

    if result["guaranteed"]:
        embed.description = t("guaranteed")
    else:
        crit_pct = result["crit_odds_256"] / 256 * 100
        embed.add_field(name=t("field.catch_value"), value=f"{result['a']:.2f}", inline=True)
        embed.add_field(name=t("field.critical_chance"), value=f"{crit_pct:.2f}%", inline=True)
        embed.description = (
            f"{t('overall', percent=result['overall_prob'] * 100)}\n"
            f"-# {t('normal_check', percent=result['normal_prob'] * 100)} \u200b · \u200b "
            f"{t('critical_capture', percent=result['crit_prob'] * 100)}"
        )
    await ctx.response.send_message(embed=embed, ephemeral=True)


async def setup(bot) -> None:
    pass
