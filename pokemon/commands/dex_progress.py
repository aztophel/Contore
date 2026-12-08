from __future__ import annotations

from discord import Embed, Interaction, User
from discord.utils import MISSING

from cogs.achievements import calculate_total_points
from core.views import SimplePageView
from pokemon.commands import repository
from pokemon.commands.display import species_emoji
from pokemon.commands.groups import profile_group
from pokemon.commands.milestones import milestone_display_lines
from pokemon.dex.pokedex_builder import NATIONAL_DEX_MAX
from pokemon.dex.species import get_default_repository as get_species_repo


def _build_pokedex_embeds(target_name: str, seen: set[int]) -> list[Embed]:
    PAGE_SIZE = 21
    species_repo = get_species_repo()
    all_species = sorted(species_repo.all(), key=lambda s: s.id)
    pages = [all_species[i:i + PAGE_SIZE] for i in range(0, len(all_species), PAGE_SIZE)] or [[]]

    embeds = []
    for n, page in enumerate(pages):
        embed = Embed(color=0x2C2F33)
        if n == 0:
            embed.title = f"{target_name}'s Pokédex"
            embed.description = (
                f"You've caught **{len(seen):,}** out of **{len(all_species):,}** Pokémon!\n\n"
                "**Pokédex Entry Milestones**\n" + "\n".join(milestone_display_lines(seen)) + "\n\u200b")
        for sp in page:
            owned = sp.id in seen
            status = "✅ Caught!" if owned else "❌ Not caught yet!"
            embed.add_field(name=f"{species_emoji(sp.id)} {sp.name} `#{sp.id}`", value=status, inline=True)
        start = n * PAGE_SIZE + 1
        end = min((n + 1) * PAGE_SIZE, len(all_species))
        embed.set_footer(text=f"Showing {start}–{end} out of {len(all_species):,}")
        embeds.append(embed)
    return embeds


@profile_group.command(name="dex", description="View your Pokédex, including completion milestones")
async def pokemon_dex_progress(ctx: Interaction, user: User = None):
    target = user or ctx.user
    seen = await repository.get_pokedex_seen(target.id)
    embeds = _build_pokedex_embeds(target.display_name, seen)
    await ctx.response.send_message(
        embed=embeds[0], view=SimplePageView(embeds, ctx.user.id) if len(embeds) > 1 else MISSING)


@profile_group.command(name="trainer", description="View your (or someone else's) trainer summary")
async def pokemon_trainer_card(ctx: Interaction, user: User = None):
    target = user or ctx.user
    await ctx.response.defer()

    dex = await repository.get_pokedex_seen(target.id)
    owned = await repository.get_user_pokemon(target.id)
    money = await repository.get_pokedollars(target.id)
    wins, losses = await repository.get_duel_record(target.id)
    team_ids = await repository.get_team_slots(target.id)
    ach_points = await _achievement_points(ctx.guild_id, target.id) if ctx.guild_id else 0
    member = ctx.guild.get_member(target.id) if ctx.guild else None
    total_species = len(get_species_repo().all()) or NATIONAL_DEX_MAX

    winrate = (wins / max(1, wins + losses)) * 100
    dex_pct = (len(dex) / max(1, total_species)) * 100
    shinies = sum(1 for p in owned if p["shiny"])

    embed = Embed(
        title=f"{target.display_name}'s Trainer Card",
        color=0xF7B71E,
        description=(
            f"**Pokédex:** {len(dex):,}/{total_species:,} ({dex_pct:.1f}%)\n"
            f"**Pokémon Owned:** {len(owned):,} ({shinies:,} shiny)\n"
            f"**Team Size:** {len(team_ids)}/6\n"
            f"**Pokédollars:** ₱{money:,}\n"
            f"**Duel Record:** {wins:,}W – {losses:,}L ({winrate:.1f}%)\n"
            f"**Achievement Points:** {ach_points:,}"))
    if member and member.joined_at:
        embed.set_footer(text=f"Joined {member.joined_at.strftime('%b %Y')}")
    embed.set_thumbnail(url=target.display_avatar.url)
    await ctx.followup.send(embed=embed)


async def _achievement_points(guild_id: int, user_id: int) -> int:
    return await calculate_total_points(guild_id, user_id)


async def setup(bot) -> None:
    pass
