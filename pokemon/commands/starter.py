from __future__ import annotations

from datetime import datetime

from discord import ButtonStyle, Embed, Interaction, SelectOption
from discord.ui import Button, Select, View

from core import i18n

from pokemon.commands import repository, transfer
from pokemon.commands.display import POTION_EMOJI, REVIVE_EMOJI, SHINY, gender_str, poketypes, species_emoji
from pokemon.commands.groups import pokemon_group
from pokemon.commands.milestones import check_and_notify_milestones
from pokemon.commands.moveset import move_display_name, roll_initial_moveset
from pokemon.commands.spawning import has_natures, roll_gender, roll_ivs, roll_nature, roll_shiny
from pokemon.commands.species_info import base_stat_total, generation_types
from pokemon.commands.stats import iv_avg_percent
from pokemon.dex.items_repo import POKEBALL_EMOJI
from pokemon.dex.species import Species
from pokemon.dex.species import get_default_repository as get_species_repo
from pokemon.generations.ruleset import ALL_GENERATIONS, DEFAULT_GENERATION

STARTER_INFO: dict[int, dict] = {
    1: { "ids": (1, 4, 7), "names": ("Bulbasaur", "Charmander", "Squirtle"),      "gen_name": "Kanto" },
    2: { "ids": (152, 155, 158), "names": ("Chikorita", "Cyndaquil", "Totodile"), "gen_name": "Johto" },
    3: { "ids": (252, 255, 258), "names": ("Treecko", "Torchic", "Mudkip"),       "gen_name": "Hoenn" },
    4: { "ids": (387, 390, 393), "names": ("Turtwig", "Chimchar", "Piplup"),      "gen_name": "Sinnoh" },
    5: { "ids": (495, 498, 501), "names": ("Snivy", "Tepig", "Oshawott"),         "gen_name": "Unova" },
    6: { "ids": (650, 653, 656), "names": ("Chespin", "Fennekin", "Froakie"),     "gen_name": "Kalos" },
    7: { "ids": (722, 725, 728), "names": ("Rowlet", "Litten", "Popplio"),        "gen_name": "Alola" },
    8: { "ids": (810, 813, 816), "names": ("Grookey", "Scorbunny", "Sobble"),     "gen_name": "Galar" },
    9: { "ids": (906, 909, 912), "names": ("Sprigatito", "Fuecoco", "Quaxly"),    "gen_name": "Paldea" }
  #10: { "ids": (1026, 1029, 1032), "names": ("Browt", "Pombon", "Gecqua"),       "gen_name": "Windobreezia" }
}

_ROMAN = ["O", "I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X"]


def _starter_species(species_id: int, generation: int) -> Species | None:
    return get_species_repo().for_generation(species_id, generation)


def _starter_bst(species: Species, generation: int) -> int:
    ruleset = ALL_GENERATIONS.get(generation, DEFAULT_GENERATION)
    return base_stat_total(species.base_stats, ruleset.mechanics.unified_special)


def build_region_embed(lang: str = i18n.DEFAULT_LANGUAGE) -> Embed:
    lines = [
        i18n.tr(lang, "pokemon.starter.generation_line", roman=_ROMAN[g], gen_name=info['gen_name']) + "\n"
        + " · ".join(f"{species_emoji(sid)} {name}" for sid, name in zip(info["ids"], info["names"]))
        for g, info in STARTER_INFO.items()
    ]
    return Embed(title=i18n.tr(lang, "pokemon.starter.choose_region"), description=i18n.tr(lang, "pokemon.starter.region_intro") + "\n\n" + "\n\n".join(lines), color=0xF52754)


class StarterGenView(View):
    def __init__(self, user_id: int, lang: str = i18n.DEFAULT_LANGUAGE):
        super().__init__(timeout=None)
        self.user_id = user_id
        self.lang = lang
        options = [
            SelectOption(label=i18n.tr(self.lang, "pokemon.starter.gen_option", roman=_ROMAN[g], gen_name=info['gen_name']), value=str(g))
            for g, info in STARTER_INFO.items()
        ]
        sel = Select(placeholder=i18n.tr(self.lang, "pokemon.starter.choose_gen"), options=options)
        sel.callback = self._on_gen
        self.add_item(sel)

    async def interaction_check(self, ctx: Interaction) -> bool:
        lang = await i18n.get_user_language(ctx.user.id)
        if ctx.user.id != self.user_id:
            await ctx.response.send_message(i18n.tr(lang, "pokemon.starter.not_your_selection"), ephemeral=True)
            return False
        return True

    async def _on_gen(self, ctx: Interaction):
        gen = int(ctx.data["values"][0])
        view = StarterPickView(self.user_id, gen, STARTER_INFO[gen], await repository.guild_generation(ctx.guild_id), self.lang)
        await ctx.response.edit_message(embed=await view.build_embed(), view=view)


class StarterPickView(View):
    def __init__(self, user_id: int, gen: int, info: dict, generation: int, lang: str = i18n.DEFAULT_LANGUAGE):
        super().__init__(timeout=None)
        self.user_id = user_id
        self.lang = lang
        self.gen = gen
        self.info = info
        self.generation = generation
        options = []
        for i, (sid, name) in enumerate(zip(info["ids"], info["names"])):
            sp = _starter_species(sid, generation)
            types = "/".join(generation_types(sp, None, generation)) if sp else "?"
            bst = _starter_bst(sp, generation) if sp else "?"
            options.append(SelectOption(
                label=name, value=str(i), emoji=species_emoji(sid),
                description=i18n.tr(self.lang, "pokemon.starter.option_desc", types=types, bst=bst)
            ))
        sel = Select(placeholder=i18n.tr(self.lang, "pokemon.starter.choose_starter"), options=options)
        sel.callback = self._on_pick
        back = Button(label=i18n.tr(self.lang, "pokemon.starter.back"), style=ButtonStyle.gray, emoji="↩️")
        back.callback = self._back
        self.add_item(sel)
        self.add_item(back)

    async def build_embed(self) -> Embed:
        embed = Embed(
            title=i18n.tr(self.lang, "pokemon.starter.starters_title", gen=self.gen, gen_name=self.info['gen_name']),
            description=i18n.tr(self.lang, "pokemon.starter.choose_wisely"), color=0x2ECC71)
        for sid, name in zip(self.info["ids"], self.info["names"]):
            sp = _starter_species(sid, self.generation)
            if not sp:
                embed.add_field(name=name, value=i18n.tr(self.lang, "pokemon.starter.not_loaded"), inline=False)
                continue
            bs = sp.base_stats
            embed.add_field(
                name=f"{species_emoji(sid)} {name}",
                value=(f"{poketypes(generation_types(sp, None, self.generation))}\nBST: {_starter_bst(sp, self.generation)} | HP {bs.get('hp', '?')} / "
                       f"Atk {bs['atk']} / Spe {bs['spe']}"),
                inline=False)
        return embed

    async def interaction_check(self, ctx: Interaction) -> bool:
        lang = await i18n.get_user_language(ctx.user.id)
        if ctx.user.id != self.user_id:
            await ctx.response.send_message(i18n.tr(lang, "pokemon.starter.not_your_selection"), ephemeral=True)
            return False
        return True

    async def _back(self, ctx: Interaction):
        await ctx.response.edit_message(embed=build_region_embed(self.lang), view=StarterGenView(self.user_id, self.lang))

    async def _on_pick(self, ctx: Interaction):
        lang = await i18n.get_user_language(ctx.user.id)
        if await repository.has_starter(ctx.user.id):
            await ctx.response.send_message(i18n.tr(lang, "pokemon.starter.already_chosen"), ephemeral=True)
            return

        idx = int(ctx.data["values"][0])
        species_id = self.info["ids"][idx]
        name = self.info["names"][idx]
        species: Species | None = get_species_repo().get(species_id)
        if not species:
            await ctx.response.send_message(i18n.tr(lang, "pokemon.starter.data_not_loaded"), ephemeral=True)
            return

        generation = await repository.guild_generation(ctx.guild_id)
        shiny = roll_shiny(generation)
        gender = roll_gender(species)
        ivs = roll_ivs(floor=20)
        nature = roll_nature(generation)
        initial_moves = roll_initial_moveset(species_id, 5, generation)

        await repository.set_starter(ctx.user.id, species_id, datetime.now().isoformat())
        pid = await repository.add_pokemon(
            ctx.user.id, species_id, 5, ivs, nature,
            shiny=shiny, caught_guild_id=ctx.guild_id if ctx.guild else None, ball_type="Poké Ball",
            initial_moves=initial_moves, gender=gender, friendship=species.base_friendship, generation=generation
        )

        await repository.set_pokemon_favorite(ctx.user.id, pid)
        await repository.add_item(ctx.user.id, "Poké Ball", 8)
        await repository.add_item(ctx.user.id, "Potion", 5)
        await repository.add_item(ctx.user.id, "Revive", 3)
        await repository.add_pokedollars(ctx.user.id, 1500)
        await transfer.auto_add_to_team(ctx.user.id, pid)

        dex_seen = await repository.get_pokedex_seen(ctx.user.id)
        dex_seen.add(species_id)
        await repository.set_pokedex_seen(ctx.user.id, dex_seen)
        await check_and_notify_milestones(ctx.client, ctx.user.id, dex_seen)

        if ctx.guild_id is not None:
            await repository.sync_achievement_progress(ctx.client, ctx.guild_id, ctx.user.id)

        gender_txt = gender_str(gender)
        shiny_line = "\n" + i18n.tr(lang, "pokemon.starter.its_shiny") if shiny else ""
        embed = Embed(
            title=i18n.tr(
                lang, "pokemon.starter.chose", shiny=SHINY + " " if shiny else "", name=name,
                gender=gender_txt or i18n.tr(lang, "pokemon.species_info.genderless")
            ),
            description=i18n.tr(
                lang, "pokemon.starter.summary" if has_natures(generation) else "pokemon.starter.summary_no_nature",
                types=poketypes(species.types),
                iv=iv_avg_percent(ivs),
                nature=nature,
                moves=', '.join(move_display_name(m.name) for m in initial_moves),
                shiny_line=shiny_line,
                poke_ball=POKEBALL_EMOJI['Poké Ball'],
                potion_emoji=POTION_EMOJI,
                revive_emoji=REVIVE_EMOJI
            ),
            color=0xF7B71E if shiny else 0x2ECC71
        )
        await ctx.response.edit_message(embed=embed, view=None)


@pokemon_group.command(name="starter", description="Pick your starter Pokémon (one-time)")
async def pokemon_starter(ctx: Interaction):
    lang = await i18n.get_user_language(ctx.user.id)
    if await repository.has_starter(ctx.user.id):
        await ctx.response.send_message(i18n.tr(lang, "pokemon.starter.already_chosen"), ephemeral=True)
        return
    await ctx.response.send_message(embed=build_region_embed(lang), view=StarterGenView(ctx.user.id, lang), ephemeral=True)


async def setup(bot) -> None:
    pass
