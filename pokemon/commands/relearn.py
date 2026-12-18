from __future__ import annotations

from json import loads

from discord import ButtonStyle, Interaction, SelectOption, app_commands
from discord.ui import Button, Select, View

from core import i18n

from pokemon.commands import repository
from pokemon.commands.display import TYPE_EMOJI, pokedisplay, pokemon_display_name
from pokemon.commands.groups import pokemon_group
from pokemon.commands.moveset import move_display_name, move_summary
from pokemon.commands.resolve import resolve_owned_pokemon, respond
from pokemon.dex.learnsets_repo import get_default_repository as get_learnsets
from pokemon.dex.species import Species
from pokemon.dex.species import get_default_repository as get_species_repo
from pokemon.ui.battle_registry import ACTIVE_BATTLES

RELEARN_COST = 0


KELDEO_ID = 647


async def sync_keldeo_form(pokemon_id: int) -> None:
    p = await repository.get_pokemon(pokemon_id)
    if not p or p["species_id"] != KELDEO_ID:
        return
    knows_secret_sword = any(m["name"] == "secret-sword" for m in loads(p.get("moves") or "[]"))
    form = "keldeoresolute" if knows_secret_sword else None
    if p.get("form") != form:
        await repository.set_pokemon_form(pokemon_id, form)


def relearnable_moves(p: dict, species: Species, generation: int | None = None) -> list[str]:
    learnable = get_learnsets().get(species.id, generation).moves_at_or_below(p["level"])
    known = {m["name"] for m in loads(p.get("moves") or "[]")}
    return sorted({mv for mv in learnable if mv not in known})


class MoveLearningView(View):
    def __init__(
        self, pokemon_id: int, pokemon_name: str, current_moves: list[dict],
        new_move_name: str, new_move_summary: dict, *, require_max_pp: bool = False,
        lang: str = i18n.DEFAULT_LANGUAGE
    ):
        super().__init__(timeout=None)
        self.pokemon_id = pokemon_id
        self.pokemon_name = pokemon_name
        self.current_moves = current_moves
        self.new_move_name = new_move_name
        self.new_summary = new_move_summary
        self.require_max_pp = require_max_pp
        self.learned = False
        self.lang = lang

        options = []
        for i, m in enumerate(current_moves):
            summary = move_summary(m["name"])
            power = summary["base_power"] if summary["base_power"] else "—"
            options.append(SelectOption(
                label=i18n.tr(self.lang, "pokemon.relearn.forget", move=move_display_name(m['name'])), value=str(i),
                emoji=TYPE_EMOJI.get(summary["type_name"], "❔"),
                description=f"\u200b · \u200b {power} BP \u200b · \u200b PP {m['pp']}/{m['max_pp']}"
            ))
        options.append(SelectOption(label=i18n.tr(self.lang, "pokemon.relearn.dont_learn", move=move_display_name(new_move_name)), value="skip"))
        sel = Select(placeholder=i18n.tr(self.lang, "pokemon.relearn.replace_which"), options=options)
        sel.callback = self._on_select
        self.add_item(sel)

    async def _on_select(self, ctx: Interaction):
        lang = await i18n.get_user_language(ctx.user.id)
        val = ctx.data["values"][0]
        if val == "skip":
            await ctx.response.edit_message(
                content=i18n.tr(
            lang, "pokemon.relearn.did_not_learn",
            pokemon_name=self.pokemon_name,
            display_name=self.new_summary['display_name']),
                embed=None, view=None)
            self.stop()
            return

        idx = int(val)
        if any(m["name"] == self.new_move_name for i, m in enumerate(self.current_moves) if i != idx):
            await ctx.response.edit_message(
                content=i18n.tr(
            lang, "pokemon.relearn.already_knows",
            pokemon_name=self.pokemon_name,
            move=move_display_name(self.new_move_name)),
                embed=None, view=None)
            self.stop()
            return

        mv = self.current_moves[idx]
        if self.require_max_pp and mv["pp"] < mv["max_pp"]:
            await ctx.response.edit_message(
                content=i18n.tr(lang, "pokemon.relearn.pp_not_recovered", move=move_display_name(mv['name'])),
                embed=None, view=None
            )
            self.stop()
            return

        old_move = mv["name"]
        self.current_moves[idx] = {
            "name": self.new_move_name,
            "pp": self.new_summary["pp"],
            "max_pp": self.new_summary["pp"]
        }
        await repository.set_pokemon_moves(self.pokemon_id, self.current_moves)
        await sync_keldeo_form(self.pokemon_id)
        await ctx.response.edit_message(
            content=i18n.tr(
            lang, "pokemon.relearn.forgot_learned",
            pokemon_name=self.pokemon_name,
            move=move_display_name(old_move),
            display_name=self.new_summary['display_name']),
            embed=None, view=None
        )
        self.learned = True
        self.stop()


class MoveRelearnView(View):
    def __init__(self, user_id: int, pokemon_id: int, moves: list[str], lang: str = i18n.DEFAULT_LANGUAGE):
        super().__init__(timeout=None)
        self.lang = lang
        self.user_id, self.pokemon_id = user_id, pokemon_id
        options = []
        for mv in moves[:25]:
            summary = move_summary(mv)
            power = summary["base_power"] if summary["base_power"] else "—"
            options.append(SelectOption(
                label=move_display_name(mv)[:25], value=mv,
                emoji=TYPE_EMOJI.get(summary["type_name"], "❔"),
                description=f"{power} BP \u200b · \u200b {summary['category'].title()}"[:100]
            ))
        sel = Select(placeholder=i18n.tr(self.lang, "pokemon.relearn.choose_relearn"), options=options)
        sel.callback = self._on_select
        self.add_item(sel)

    async def interaction_check(self, ctx: Interaction) -> bool:
        lang = await i18n.get_user_language(ctx.user.id)
        if ctx.user.id != self.user_id:
            await ctx.response.send_message(i18n.tr(lang, "pokemon.relearn.not_your_pokemon"), ephemeral=True)
            return False
        return True

    async def _on_select(self, ctx: Interaction):
        lang = await i18n.get_user_language(ctx.user.id)
        move_name = ctx.data["values"][0]
        if await repository.get_pokedollars(self.user_id) < RELEARN_COST:
            await ctx.response.edit_message(content=i18n.tr(lang, "pokemon.relearn.cant_afford", relearn_cost=RELEARN_COST), view=None)
            return
        p = await repository.get_pokemon(self.pokemon_id)
        if not p or p["owner_id"] != self.user_id:
            await ctx.response.edit_message(content=i18n.tr(lang, "pokemon.relearn.pokemon_gone"), view=None)
            return
        moves = loads(p.get("moves") or "[]")
        if any(m["name"] == move_name for m in moves):
            await ctx.response.edit_message(content=i18n.tr(lang, "pokemon.relearn.knows_already"), view=None)
            return

        summary = move_summary(move_name)
        if not await repository.spend_pokedollars(self.user_id, RELEARN_COST):
            await ctx.response.edit_message(content=i18n.tr(lang, "pokemon.relearn.cant_afford", relearn_cost=RELEARN_COST), view=None)
            return
        name = pokedisplay(p)

        if len(moves) < 4:
            moves.append({"name": move_name, "pp": summary["pp"], "max_pp": summary["pp"]})
            await repository.set_pokemon_moves(self.pokemon_id, moves)
            await sync_keldeo_form(self.pokemon_id)
            await ctx.response.edit_message(content=i18n.tr(lang, "pokemon.relearn.learned", name=name, display_name=summary['display_name']), view=None)
            return

        learn_view = MoveLearningView(self.pokemon_id, name, moves, move_name, summary, require_max_pp=True, lang=lang)
        await ctx.response.edit_message(
            content=i18n.tr(lang, "pokemon.relearn.make_room", name=name, display_name=summary['display_name']),
            view=learn_view
        )


class MoveReorderView(View):
    def __init__(self, user_id: int, pokemon_id: int, title: str, moves: list[dict], selected: int = 0, lang: str = i18n.DEFAULT_LANGUAGE):
        super().__init__(timeout=300)
        self.user_id, self.pokemon_id, self.title, self.moves, self.selected = user_id, pokemon_id, title, moves, selected
        self.lang = lang
        self._build()

    def _build(self) -> None:
        self.clear_items()
        options = [
            SelectOption(
                label=f"{i + 1}. {move_display_name(m['name'])}"[:100], value=str(i), default=i == self.selected,
                description=f"PP {m['pp']}/{m['max_pp']}"
            ) for i, m in enumerate(self.moves)
        ]
        select = Select(placeholder=i18n.tr(self.lang, "pokemon.relearn.pick_move"), options=options)
        select.callback = self._on_select
        self.add_item(select)
        for label, emoji, delta in ((i18n.tr(self.lang, "pokemon.relearn.up"), "⬆️", -1), (i18n.tr(self.lang, "pokemon.relearn.down"), "⬇️", 1)):
            target = self.selected + delta
            btn = Button(label=label, emoji=emoji, style=ButtonStyle.blurple, disabled=not 0 <= target < len(self.moves))
            btn.callback = self._shove(delta)
            self.add_item(btn)
        done = Button(label=i18n.tr(self.lang, "pokemon.relearn.done"), emoji="✅", style=ButtonStyle.green)
        done.callback = self._on_done
        self.add_item(done)

    def render(self) -> str:
        lines = [f"{'▶' if i == self.selected else '▫️'} **{i + 1}.** {move_display_name(m['name'])}" for i, m in enumerate(self.moves)]
        return i18n.tr(self.lang, "pokemon.relearn.moves_title", title=self.title) + "\n" + "\n".join(lines)

    async def interaction_check(self, ctx: Interaction) -> bool:
        lang = await i18n.get_user_language(ctx.user.id)
        if ctx.user.id != self.user_id:
            await ctx.response.send_message(i18n.tr(lang, "pokemon.relearn.not_for_you"), ephemeral=True)
            return False
        return True

    async def _on_select(self, ctx: Interaction) -> None:
        self.selected = int(ctx.data["values"][0])
        self._build()
        await ctx.response.edit_message(content=self.render(), view=self)

    def _shove(self, delta: int):
        async def callback(ctx: Interaction) -> None:
            lang = await i18n.get_user_language(ctx.user.id)
            if ctx.user.id in ACTIVE_BATTLES:
                await ctx.response.edit_message(content=i18n.tr(lang, "pokemon.relearn.in_battle"), view=None)
                return
            target = self.selected + delta
            if 0 <= target < len(self.moves):
                self.moves[self.selected], self.moves[target] = self.moves[target], self.moves[self.selected]
                self.selected = target
                await repository.set_pokemon_moves(self.pokemon_id, self.moves)
            self._build()
            await ctx.response.edit_message(content=self.render(), view=self)
        return callback

    async def _on_done(self, ctx: Interaction) -> None:
        lang = await i18n.get_user_language(ctx.user.id)
        await ctx.response.edit_message(content=self.render().replace("▶", "▫️") + "\n\n" + i18n.tr(lang, "pokemon.relearn.order_saved"), view=None)
        self.stop()


@pokemon_group.command(name="moves", description="Reorder a Pokémon's moves")
@app_commands.describe(pokemon="Pokémon ID, nickname, or species name")
async def pokemon_reorder(ctx: Interaction, pokemon: str):
    lang = await i18n.get_user_language(ctx.user.id)
    if ctx.user.id in ACTIVE_BATTLES:
        await ctx.response.send_message(i18n.tr(lang, "pokemon.relearn.in_battle"), ephemeral=True)
        return
    p = await resolve_owned_pokemon(ctx, pokemon)
    if not p or p["owner_id"] != ctx.user.id:
        await respond(ctx, i18n.tr(lang, "pokemon.relearn.no_match", pokemon=pokemon), ephemeral=True)
        return
    moves = loads(p.get("moves") or "[]")
    if len(moves) < 2:
        await respond(ctx, i18n.tr(lang, "pokemon.relearn.need_two", pokemon=pokedisplay(p)), ephemeral=True)
        return
    view = MoveReorderView(ctx.user.id, p["id"], f"{pokemon_display_name(p)}", moves, lang=lang)
    await respond(ctx, view.render(), view=view, ephemeral=True)


@pokemon_group.command(name="relearn", description="Have one of your Pokémon relearn a previously learnable move")
@app_commands.describe(pokemon="Pokémon ID, nickname, or species name")
async def pokemon_relearn(ctx: Interaction, pokemon: str):
    lang = await i18n.get_user_language(ctx.user.id)
    if ctx.user.id in ACTIVE_BATTLES:
        await ctx.response.send_message(i18n.tr(lang, "pokemon.relearn.in_battle"), ephemeral=True)
        return
    p = await resolve_owned_pokemon(ctx, pokemon)
    if not p or p["owner_id"] != ctx.user.id:
        await ctx.response.send_message(i18n.tr(lang, "pokemon.relearn.no_match", pokemon=pokemon), ephemeral=True)
        return

    species = get_species_repo().get(p["species_id"])
    if not species:
        await respond(ctx, i18n.tr(lang, "pokemon.relearn.unknown_species"), ephemeral=True)
        return

    moves = relearnable_moves(p, species, await repository.guild_generation(ctx.guild_id))
    if not moves:
        await respond(
            ctx, i18n.tr(lang, "pokemon.relearn.nothing_forgotten", name=pokemon_display_name(p)),
            ephemeral=True
        )
        return

    balance = await repository.get_pokedollars(ctx.user.id)
    if balance < RELEARN_COST:
        await respond(ctx, i18n.tr(lang, "pokemon.relearn.too_poor", relearn_cost=RELEARN_COST, balance=balance), ephemeral=True)
        return

    view = MoveRelearnView(ctx.user.id, p["id"], moves, lang)
    await respond(
        ctx, i18n.tr(
            lang, "pokemon.relearn.offer", pokemon=pokedisplay(p),
            cost_note=i18n.tr(lang, "pokemon.relearn.relearn_cost_note", cost=RELEARN_COST) if RELEARN_COST > 0 else ""
        ),
        view=view, ephemeral=True
    )


async def setup(bot) -> None:
    pass
