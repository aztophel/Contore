from __future__ import annotations

import discord
from discord import Interaction, app_commands

from config import HOME_GUILD_ID
from core import i18n
from core.choices import ChoiceSet
from core.db import db_get_levelling_config

from pokemon.commands import repository
from pokemon.commands.groups import config_group
from pokemon.generations.ruleset import ALL_GENERATIONS, RestrictMode

RESTRICT_MODE = ChoiceSet({ RestrictMode.SPAWN_ONLY.value: "Spawn only", RestrictMode.FULL.value: "Full" })
_GENERATION_CHOICES = [
    app_commands.Choice(name=ruleset.display_name, value=number)
    for number, ruleset in sorted(ALL_GENERATIONS.items())
]

_UNTHROTTLED_GUILD_ID = HOME_GUILD_ID


async def _has_levelling_enabled(guild_id: int) -> bool:
    cfg = await db_get_levelling_config(guild_id)
    return bool(cfg.get("enabled"))


@config_group.command(name="enable", description="Enable or disable Pokémon spawning in this server")
@app_commands.default_permissions(manage_guild=True)
@app_commands.guild_only()
@app_commands.checks.has_permissions(manage_guild=True)
async def config_enable(ctx: Interaction, enabled: bool):
    lang = await i18n.get_user_language(ctx.user.id)
    cfg = await repository.get_pokemon_config(ctx.guild_id)
    cfg["enabled"] = enabled
    await repository.save_pokemon_config(ctx.guild_id, cfg)
    await ctx.response.send_message(i18n.tr(lang, "pokemon.config.spawning_on" if enabled else "pokemon.config.spawning_off"), ephemeral=True)


@config_group.command(name="channel", description="Restrict spawns to a single channel (leave blank for any)")
@app_commands.default_permissions(manage_guild=True)
@app_commands.guild_only()
@app_commands.checks.has_permissions(manage_guild=True)
async def config_channel(ctx: Interaction, channel: discord.TextChannel | None = None):
    lang = await i18n.get_user_language(ctx.user.id)
    cfg = await repository.get_pokemon_config(ctx.guild_id)
    cfg["spawn_channel"] = channel.id if channel else None
    await repository.save_pokemon_config(ctx.guild_id, cfg)
    await ctx.response.send_message(
        i18n.tr(lang, "pokemon.config.channel_set", channel_mention=channel.mention) if channel else i18n.tr(lang, "pokemon.config.channel_any"),
        ephemeral=True
    )


@config_group.command(name="rate", description="Set the message-count range between spawns")
@app_commands.default_permissions(manage_guild=True)
@app_commands.guild_only()
@app_commands.checks.has_permissions(manage_guild=True)
@app_commands.describe(
    min_messages="Lowest number of messages between spawns",
    spawn_chance="Chance for a Pokémon to spawn on any given message (0-1%)"
)
async def config_rate(ctx: Interaction, min_messages: int, spawn_chance: float):
    lang = await i18n.get_user_language(ctx.user.id)
    unthrottled = ctx.guild_id == _UNTHROTTLED_GUILD_ID
    if min_messages < 1 or spawn_chance < 0 or spawn_chance > 100:
        await ctx.response.send_message(i18n.tr(lang, "pokemon.config.illegal_values"), ephemeral=True)
        return
    if min_messages < 15 and not unthrottled:
        await ctx.response.send_message(i18n.tr(lang, "pokemon.config.min_too_low"), ephemeral=True)
        return
    if spawn_chance > 1 and not unthrottled:
        await ctx.response.send_message(i18n.tr(lang, "pokemon.config.chance_too_high"), ephemeral=True)
        return
    cfg = await repository.get_pokemon_config(ctx.guild_id)
    cfg["spawn_min"] = min_messages
    cfg["spawn_chance"] = spawn_chance / 100.0
    await repository.save_pokemon_config(ctx.guild_id, cfg)
    await ctx.response.send_message(i18n.tr(lang, "pokemon.config.rate_set", min_messages=min_messages, spawn_chance=spawn_chance), ephemeral=True)


@config_group.command(name="catchxp", description="Set how much levelling XP a catch grants (0 to disable)")
@app_commands.default_permissions(manage_guild=True)
@app_commands.guild_only()
@app_commands.checks.has_permissions(manage_guild=True)
async def config_catchxp(ctx: Interaction, xp: int):
    lang = await i18n.get_user_language(ctx.user.id)
    if not await _has_levelling_enabled(ctx.guild_id):
        await ctx.response.send_message(
            i18n.tr(lang, "pokemon.config.levelling_off"), ephemeral=True)
        return
    cfg = await repository.get_pokemon_config(ctx.guild_id)
    cfg["catch_xp"] = xp
    await repository.save_pokemon_config(ctx.guild_id, cfg)
    await ctx.response.send_message(i18n.tr(lang, "pokemon.config.catchxp_set", xp=xp), ephemeral=True)


@config_group.command(name="generation", description="Set which generation's rules govern battles here")
@app_commands.default_permissions(manage_guild=True)
@app_commands.guild_only()
@app_commands.checks.has_permissions(manage_guild=True)
@app_commands.choices(generation=_GENERATION_CHOICES)
async def config_generation(ctx: Interaction, generation: app_commands.Choice[int]):
    lang = await i18n.get_user_language(ctx.user.id)
    cfg = await repository.get_pokemon_config(ctx.guild_id)
    cfg["generation"] = generation.value
    await repository.save_pokemon_config(ctx.guild_id, cfg)
    await ctx.response.send_message(i18n.tr(lang, "pokemon.config.generation_set", generation=generation.name), ephemeral=True)


@config_group.command(
    name="dexcap",
    description="Cap which generation's Pokémon can spawn/be caught here"
)
@app_commands.default_permissions(manage_guild=True)
@app_commands.guild_only()
@app_commands.checks.has_permissions(manage_guild=True)
@app_commands.choices(generation=_GENERATION_CHOICES)
async def config_dexcap(ctx: Interaction, generation: app_commands.Choice[int] | None = None):
    lang = await i18n.get_user_language(ctx.user.id)
    cfg = await repository.get_pokemon_config(ctx.guild_id)
    cfg["dex_cap_generation"] = generation.value if generation else None
    await repository.save_pokemon_config(ctx.guild_id, cfg)
    if generation:
        await ctx.response.send_message(
            i18n.tr(lang, "pokemon.config.dexcap_set", generation=generation.name), ephemeral=True)
    else:
        await ctx.response.send_message(
            i18n.tr(lang, "pokemon.config.dexcap_match"), ephemeral=True)


@config_group.command(
    name="restrictmode",
    description="Whether an above-the-cap Pokémon can still battle here if it was brought in, not caught here"
)
@app_commands.default_permissions(manage_guild=True)
@app_commands.guild_only()
@app_commands.checks.has_permissions(manage_guild=True)
@app_commands.choices(mode=RESTRICT_MODE.choices)
async def config_restrictmode(ctx: Interaction, mode: str):
    mode = RESTRICT_MODE.resolve(mode)
    cfg = await repository.get_pokemon_config(ctx.guild_id)
    cfg["restrict_mode"] = mode
    await repository.save_pokemon_config(ctx.guild_id, cfg)
    lang = await i18n.get_user_language(ctx.user.id)
    label = i18n.tr(lang, "pokemon.config.mode_spawn_only" if mode == RestrictMode.SPAWN_ONLY.value else "pokemon.config.mode_full")
    await ctx.response.send_message(i18n.tr(lang, "pokemon.config.restrict_set", label=label), ephemeral=True)


async def setup(bot) -> None:
    pass
