from __future__ import annotations

from discord import Embed, Interaction, User
from discord.utils import MISSING


from core import i18n
from core.views import SimplePageView

from pokemon.commands import repository
from pokemon.commands.display import species_emoji
from pokemon.commands.groups import top_level_command
from pokemon.commands.milestones import milestone_display_lines
from pokemon.dex.species import get_default_repository as get_species_repo


def _build_pokedex_embeds(target_name: str, seen: set[int], lang: str = i18n.DEFAULT_LANGUAGE) -> list[Embed]:
    PAGE_SIZE = 21
    species_repo = get_species_repo()
    all_species = sorted(species_repo.all(), key=lambda s: s.id)
    pages = [all_species[i:i + PAGE_SIZE] for i in range(0, len(all_species), PAGE_SIZE)] or [[]]

    embeds = []
    for n, page in enumerate(pages):
        embed = Embed(color=0x2C2F33)
        if n == 0:
            embed.title = i18n.tr(lang, "pokemon.dex_progress.title", target_name=target_name)
            embed.description = i18n.tr(lang, "pokemon.dex_progress.summary", seen=len(seen), total=len(all_species)) + "\n" + "\n".join(milestone_display_lines(seen)) + "\n\u200b"
        for sp in page:
            owned = sp.id in seen
            status = i18n.tr(lang, "pokemon.dex_progress.caught") if owned else i18n.tr(lang, "pokemon.dex_progress.not_caught")
            embed.add_field(name=f"{species_emoji(sp.id)} {sp.name} `#{sp.id}`", value=status, inline=True)
        start = n * PAGE_SIZE + 1
        end = min((n + 1) * PAGE_SIZE, len(all_species))
        embed.set_footer(text=i18n.tr(lang, "pokemon.dex_progress.showing", start=start, end=end, total=len(all_species)))
        embeds.append(embed)
    return embeds


@top_level_command(name="pokedex", description="View your Pokédex, including completion milestones")
async def pokedex(ctx: Interaction, user: User = None):
    target = user or ctx.user
    seen = await repository.get_pokedex_seen(target.id)
    embeds = _build_pokedex_embeds(target.display_name, seen, await i18n.get_user_language(ctx.user.id))
    await ctx.response.send_message(
        embed=embeds[0],
        view=SimplePageView(embeds, ctx.user.id) if len(embeds) > 1 else MISSING,
        ephemeral=user is None
    )


async def setup(bot) -> None:
    pass
