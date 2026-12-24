from __future__ import annotations

import re
from difflib import get_close_matches

from discord import Embed, Interaction
from discord.app_commands import Choice, autocomplete, describe

from core import i18n

from pokemon.commands.display import TYPE_EMOJI
from pokemon.commands.groups import pokemon_group
from pokemon.commands.moveset import get_move_registry, move_display_name
from pokemon.dex.learnsets_repo import get_default_repository as get_learnsets
from pokemon.dex.type_chart import TYPE_COLOR

_CATEGORY_COLOR = { "physical": 0xC0392B, "special": 0x2980B9, "status": 0x27AE60 }
_CATEGORY_EMOJI = { "physical": "⚔️", "special": "✨", "status": "🌀" }


def _all_move_slugs() -> list[str]:
    registry = get_move_registry()
    slugs = list(getattr(registry, "_specs", {}).keys())
    if slugs:
        return slugs
    seen: set[str] = set()
    for sid in range(1, 722):
        ls = get_learnsets().get(sid)
        seen.update(mv for _, mv in ls.level_moves)
        seen.update(ls.egg_moves)
        seen.update(ls.tm_moves)
        seen.update(ls.tutor_moves)
        seen.update(ls.event_moves)
    return sorted(seen)


async def move_name_autocomplete(ctx: Interaction, current: str) -> list[Choice[str]]:
    cur = current.lower()
    slugs = _all_move_slugs()
    matches = [
        Choice(name=move_display_name(slug)[:100], value=slug)
        for slug in slugs if cur in move_display_name(slug).lower()
    ]
    matches.sort(key=lambda c: c.name)
    if not matches and cur.strip():
        display_to_slug = {move_display_name(slug).lower(): slug for slug in slugs}
        close = get_close_matches(cur.strip(), display_to_slug.keys(), n=10, cutoff=0.6)
        matches = [
            Choice(name=move_display_name(display_to_slug[c])[:100], value=display_to_slug[c])
            for c in close
        ]
    return matches[:25]


def _resolve_move_slug(text: str) -> str | None:
    guess = re.sub(r"[^a-z0-9]+", "-", re.sub(r"['.]", "", text.strip().lower())).strip("-")
    slugs = _all_move_slugs()

    if guess in slugs:
        return guess
    target_norm = re.sub(r"[^a-z0-9]", "", text.lower())
    for slug in slugs:
        if re.sub(r"[^a-z0-9]", "", slug) == target_norm:
            return slug
    display_to_slug = {move_display_name(slug).lower(): slug for slug in slugs}
    close = get_close_matches(text.lower().strip(), display_to_slug.keys(), n=1, cutoff=0.6)
    return display_to_slug[close[0]] if close else None


@pokemon_group.command(name="move", description="View detailed info about a Pokémon move")
@describe(move="The move to look up", ephemeral="Whether to make this move visible only to you or not")
@autocomplete(move=move_name_autocomplete)
async def pokemon_move(ctx: Interaction, move: str, ephemeral: bool = True):
    lang = await i18n.get_user_language(ctx.user.id)
    slug = _resolve_move_slug(move)
    if slug is None:
        await ctx.response.send_message(i18n.tr(lang, "pokemon.move_lookup.not_found", move=move), ephemeral=True)
        return

    registry = get_move_registry()
    try:
        spec = registry.spec(slug)
    except KeyError:
        await ctx.response.send_message(
            i18n.tr(lang, "pokemon.move_lookup.not_loaded", move=move_display_name(slug)), ephemeral=True
        )
        return

    cat = spec.category.value
    type_emoji = TYPE_EMOJI.get(spec.type_name, "❔")
    rgb = TYPE_COLOR.get(spec.type_name)
    color = (rgb[0] << 16) | (rgb[1] << 8) | rgb[2] if rgb else _CATEGORY_COLOR.get(cat, 0x5865F2)

    embed = Embed(title=f"{type_emoji} {spec.display_name}", color=color)

    power = "OHKO" if spec.is_ohko else (spec.base_power if spec.base_power else "—")
    acc = "—" if spec.always_hits or spec.accuracy is None else f"{spec.accuracy}%"

    embed.add_field(name=i18n.tr(lang, "pokemon.move_lookup.type"), value=spec.type_name, inline=True)
    embed.add_field(name=i18n.tr(lang, "pokemon.move_lookup.category"), value=f"{_CATEGORY_EMOJI.get(cat, '')} {cat.title()}", inline=True)
    embed.add_field(name=i18n.tr(lang, "pokemon.move_lookup.power"), value=str(power), inline=True)
    embed.add_field(name=i18n.tr(lang, "pokemon.move_lookup.accuracy"), value=acc, inline=True)
    embed.add_field(name="PP", value=str(spec.pp), inline=True)
    embed.add_field(name=i18n.tr(lang, "pokemon.move_lookup.priority"), value=f"{spec.priority:+d}" if spec.priority else "0", inline=True)

    if spec.min_hits != 1 or spec.max_hits != 1:
        embed.add_field(
            name=i18n.tr(lang, "pokemon.move_lookup.hits"), value=f"{spec.min_hits}–{spec.max_hits}" if spec.min_hits != spec.max_hits
            else str(spec.min_hits), inline=True
        )
    if spec.drain:
        embed.add_field(
            name=i18n.tr(lang, "pokemon.move_lookup.drain_recoil"),
            value=(i18n.tr(lang, "pokemon.move_lookup.heals", drain=spec.drain) if spec.drain > 0 else i18n.tr(lang, "pokemon.move_lookup.recoil", drain=abs(spec.drain))),
            inline=True
        )
    if spec.healing:
        embed.add_field(name=i18n.tr(lang, "pokemon.move_lookup.healing"), value=i18n.tr(lang, "pokemon.move_lookup.healing_value", healing=spec.healing), inline=True)
    if spec.ailment and spec.ailment_chance:
        embed.add_field(
            name=i18n.tr(lang, "pokemon.move_lookup.ailment_chance"), value=f"{spec.ailment_chance}% {spec.ailment.replace('_', ' ').title()}",
            inline=True
        )
    if spec.flinch_chance:
        embed.add_field(name=i18n.tr(lang, "pokemon.move_lookup.flinch_chance"), value=f"{spec.flinch_chance}%", inline=True)
    if spec.stat_changes:
        sc_lines = [f"{sc.stat.replace('-', ' ').title()} {sc.change:+d}" for sc in spec.stat_changes]
        chance = i18n.sentence_separator(lang) + i18n.tr(lang, "pokemon.move_lookup.stat_chance", stat_chance=spec.stat_chance) if spec.stat_chance else ""
        embed.add_field(name=i18n.tr(lang, "pokemon.move_lookup.stat_changes"), value="\n".join(sc_lines) + chance, inline=True)

    await ctx.response.send_message(embed=embed, ephemeral=ephemeral)


async def setup(bot) -> None:
    pass
