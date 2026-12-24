from __future__ import annotations

from discord import ButtonStyle, Embed, Interaction, SelectOption
from discord.app_commands import Choice, autocomplete, describe
from discord.ui import Button, Select, View

from core import i18n

from pokemon.commands import repository
from pokemon.commands.display import FAINTED, HEALTHY, HOLDING_ITEM, gender_str, pokedisplay_naked, pokemoji, pokemon_display_name
from pokemon.commands.groups import team_group
from pokemon.commands.resolve import resolve_owned_pokemon, respond
from pokemon.commands.stats import pokemon_max_hp
from pokemon.dex.items_repo import POKEBALL_EMOJI
from pokemon.dex.species import get_default_repository as get_species_repo
from pokemon.ui.battle_registry import ACTIVE_BATTLES

TEAM_COLOR = 0xF52754


async def get_battle_team(user_id: int) -> list[dict]:
    ids = await repository.get_team_slots(user_id)
    batch = await repository.get_pokemon_batch(ids) if ids else {}
    team = [batch[pid] for pid in ids if pid in batch and batch[pid]["owner_id"] == user_id]
    if team:
        return team
    owned = await repository.get_user_pokemon(user_id)
    return owned[:1]


def _team_line(
    index: int, p: dict | None, pokemon_id: int, lang: str = i18n.DEFAULT_LANGUAGE, generation: int | None = None
) -> str:
    if not p:
        return i18n.tr(lang, "pokemon.team.unavailable", index=index, pokemon_id=pokemon_id)
    species = get_species_repo().get(p["species_id"])
    mhp = pokemon_max_hp(p, species, generation) if species else p["level"]
    cur = mhp if p.get("current_hp") is None else min(p["current_hp"], mhp)
    star = "\\*" if p["favorite"] else ""
    status = i18n.tr(lang, "pokemon.team.fainted", icon=FAINTED) if p["fainted_at"] else \
        f"{HEALTHY} **{cur}/{mhp}**"
    ball = POKEBALL_EMOJI.get(p.get("ball_type", "Poké Ball"), "🔴")
    gender = gender_str(p.get("gender"))
    item = f" {HOLDING_ITEM}" if p.get("held_item") else ""
    return (
        f"{index}. {ball} **{pokedisplay_naked(p)}{star}**{item}"
        f"{f' {gender}' if gender else ''} \u200b · \u200b Lv.{p['level']} \u200b · \u200b {status}"
    )


async def render_team_embed(ctx: Interaction, slots: list[int]) -> Embed:
    lang = await i18n.get_user_language(ctx.user.id)
    generation = await repository.guild_generation(ctx.guild_id)
    lines = []
    for i, pid in enumerate(slots, 1):
        p = await repository.get_pokemon(pid)
        lines.append(_team_line(i, p, pid, lang, generation))
    return Embed(
        title=i18n.tr(lang, "pokemon.team.title", user=ctx.user.display_name, count=len(slots)),
        description="\n".join(lines) or i18n.tr(lang, "pokemon.team.empty_line"), color=TEAM_COLOR
    )


class TeamReorderView(View):
    def __init__(self, user_id: int, display_name: str, slots: list[int], pmap: dict[int, dict], lang: str = i18n.DEFAULT_LANGUAGE,
                 generation: int | None = None):
        super().__init__(timeout=None)
        self.user_id = user_id
        self.display_name = display_name
        self.slots = list(slots)
        self.pmap = pmap
        self.moving_idx: int | None = None
        self.lang = lang
        self.generation = generation
        self._step1()

    async def interaction_check(self, ctx: Interaction) -> bool:
        lang = await i18n.get_user_language(ctx.user.id)
        if ctx.user.id != self.user_id:
            await ctx.response.send_message(i18n.tr(lang, "pokemon.team.not_your_team"), ephemeral=True)
            return False
        return True

    def _short_label(self, idx: int) -> str:
        pid = self.slots[idx]
        p = self.pmap.get(pid)
        name = pokemon_display_name(p) if p else f"#{pid}"
        lvl = p["level"] if p else "?"
        return f"#{idx + 1}  {name}  Lv.{lvl}"

    def _emoji(self, idx: int):
        p = self.pmap.get(self.slots[idx])
        return pokemoji(p) if p else None

    def _embed(self, note: str = "") -> Embed:
        desc = "\n".join(_team_line(i + 1, self.pmap.get(pid), pid, self.lang, self.generation) for i, pid in enumerate(self.slots))
        if note:
            desc += f"\n\n{note}"
        return Embed(title=i18n.tr(self.lang, "pokemon.team.title", user=self.display_name, count=len(self.slots)), description=desc, color=TEAM_COLOR)

    def _step1(self):
        self.clear_items()
        sel = Select(
            placeholder=i18n.tr(self.lang, "pokemon.team.pick_move"),
            options=[
                SelectOption(label=self._short_label(i)[:25], value=str(i), emoji=self._emoji(i))
                for i in range(len(self.slots))
            ])
        sel.callback = self._pick_pokemon
        self.add_item(sel)

    async def _pick_pokemon(self, ctx: Interaction):
        lang = await i18n.get_user_language(ctx.user.id)
        self.moving_idx = int(ctx.data["values"][0])
        self.clear_items()
        sel = Select(
            placeholder=i18n.tr(lang, "pokemon.team.swap_which"),
            options=[
                SelectOption(
                    label=i18n.tr(lang, "pokemon.team.position", i=i + 1), value=str(i),
                    description=self._short_label(i)[:50], emoji=self._emoji(i)
                ) for i in range(len(self.slots)) if i != self.moving_idx
            ])
        sel.callback = self._pick_position
        back = Button(label=i18n.tr(lang, "pokemon.team.back"), style=ButtonStyle.gray, emoji="↩️")
        back.callback = self._back
        self.add_item(sel)
        self.add_item(back)
        await ctx.response.edit_message(
            embed=self._embed(i18n.tr(lang, "pokemon.team.moving", short_label=self._short_label(self.moving_idx))),
            view=self
        )

    async def _back(self, ctx: Interaction):
        self.moving_idx = None
        self._step1()
        await ctx.response.edit_message(embed=self._embed(), view=self)

    async def _pick_position(self, ctx: Interaction):
        lang = await i18n.get_user_language(ctx.user.id)
        target = int(ctx.data["values"][0])
        self.slots[self.moving_idx], self.slots[target] = self.slots[target], self.slots[self.moving_idx]
        await repository.save_team_slots(self.user_id, self.slots)
        self.moving_idx = None
        self._step1()
        await ctx.response.edit_message(embed=self._embed(i18n.tr(lang, "pokemon.team.swapped")), view=self)


async def _team_preset_autocomplete(ctx: Interaction, current: str) -> list[Choice[str]]:
    presets = await repository.get_team_presets(ctx.user.id)
    return [Choice(name=n, value=n) for n in presets if current.lower() in n.lower()][:25]


async def _refuse_if_in_battle(ctx: Interaction) -> bool:
    lang = await i18n.get_user_language(ctx.user.id)
    if ctx.user.id in ACTIVE_BATTLES:
        await ctx.response.send_message(i18n.tr(lang, "pokemon.team.in_battle"), ephemeral=True)
        return True
    return False


@team_group.command(name="view", description="View your active battle team")
async def team_view(ctx: Interaction):
    await ctx.response.send_message(
        embed=await render_team_embed(ctx, await repository.get_team_slots(ctx.user.id)), ephemeral=True)


@team_group.command(name="add", description="Add a Pokémon to your battle team")
@describe(pokemon="The Pokémon to add (ID, nickname, or species name)")
async def team_add(ctx: Interaction, pokemon: str):
    lang = await i18n.get_user_language(ctx.user.id)
    if await _refuse_if_in_battle(ctx):
        return
    slots = await repository.get_team_slots(ctx.user.id)
    if len(slots) >= 6:
        await respond(ctx, i18n.tr(lang, "pokemon.team.full"), ephemeral=True)
        return
    owned = await repository.get_user_pokemon(ctx.user.id)
    candidates = [p for p in owned if p["id"] not in slots]
    if not candidates:
        await respond(ctx, i18n.tr(lang, "pokemon.team.all_on_team"), ephemeral=True)
        return
    p = await resolve_owned_pokemon(ctx, pokemon, candidates=candidates)
    if not p:
        await respond(ctx, content=i18n.tr(lang, "pokemon.team.no_other_match", pokemon=pokemon), ephemeral=True)
        return
    slots.append(p["id"])
    await repository.save_team_slots(ctx.user.id, slots)
    await repository.mark_rejoined_team(p["id"])
    await respond(ctx, embed=await render_team_embed(ctx, slots), ephemeral=True)


@team_group.command(name="remove", description="Remove a Pokémon from your battle team")
@describe(pokemon="The Pokémon to remove (ID, nickname, or species name)")
async def team_remove(ctx: Interaction, pokemon: str):
    lang = await i18n.get_user_language(ctx.user.id)
    if await _refuse_if_in_battle(ctx):
        return
    slots = await repository.get_team_slots(ctx.user.id)
    if not slots:
        await respond(ctx, i18n.tr(lang, "pokemon.team.empty"), ephemeral=True)
        return
    team_pokemon = [p for pid in slots if (p := await repository.get_pokemon(pid))]
    p = await resolve_owned_pokemon(ctx, pokemon, candidates=team_pokemon)
    if not p:
        await respond(ctx, content=i18n.tr(lang, "pokemon.team.no_teammate", pokemon=pokemon), ephemeral=True)
        return
    slots.remove(p["id"])
    await repository.save_team_slots(ctx.user.id, slots)
    await repository.mark_left_team(p["id"])
    await respond(ctx, embed=await render_team_embed(ctx, slots), ephemeral=True)


@team_group.command(name="clear", description="Clear your entire battle team")
async def team_clear(ctx: Interaction):
    if await _refuse_if_in_battle(ctx):
        return
    old_slots = await repository.get_team_slots(ctx.user.id)
    await repository.save_team_slots(ctx.user.id, [])
    for pid in old_slots:
        await repository.mark_left_team(pid)
    await ctx.response.send_message(embed=await render_team_embed(ctx, []), ephemeral=True)


@team_group.command(name="reorder", description="Reorder your battle team")
async def team_reorder(ctx: Interaction):
    lang = await i18n.get_user_language(ctx.user.id)
    if await _refuse_if_in_battle(ctx):
        return
    slots = await repository.get_team_slots(ctx.user.id)
    if len(slots) < 2:
        await ctx.response.send_message(i18n.tr(lang, "pokemon.team.need_two"), ephemeral=True)
        return
    pmap = {pid: p for pid in slots if (p := await repository.get_pokemon(pid))}
    view = TeamReorderView(
        ctx.user.id, ctx.user.display_name, slots, pmap, lang,
        await repository.guild_generation(ctx.guild_id)
    )
    await ctx.response.send_message(embed=view._embed(), view=view, ephemeral=True)


@team_group.command(name="save", description="Save your current team as a named preset")
@describe(name="A short name for this preset (e.g. 'Rain Team')")
async def team_save_preset(ctx: Interaction, name: str):
    lang = await i18n.get_user_language(ctx.user.id)
    if await _refuse_if_in_battle(ctx):
        return
    if len(name) > 32:
        await ctx.response.send_message(i18n.tr(lang, "pokemon.team.name_too_long"), ephemeral=True)
        return
    slots = await repository.get_team_slots(ctx.user.id)
    if not slots:
        await ctx.response.send_message(i18n.tr(lang, "pokemon.team.nothing_to_save"), ephemeral=True)
        return
    await repository.save_team_preset(ctx.user.id, name, slots)
    await ctx.response.send_message(i18n.tr(lang, "pokemon.team.preset_saved", name=name, count=len(slots)), ephemeral=True)


async def _resolve_preset_name(user_id: int, typed: str) -> tuple[str | None, list[str]]:
    presets = await repository.get_team_presets(user_id)
    if typed in presets:
        return typed, []
    folded = [n for n in presets if n.casefold() == typed.casefold()]
    if len(folded) == 1:
        return folded[0], []
    return None, folded


@team_group.command(name="load", description="Swap your active team to a saved preset")
@describe(name="The preset to load")
@autocomplete(name=_team_preset_autocomplete)
async def team_load_preset(ctx: Interaction, name: str):
    lang = await i18n.get_user_language(ctx.user.id)
    if await _refuse_if_in_battle(ctx):
        return
    typed_name = name
    name, clashes = await _resolve_preset_name(ctx.user.id, name)
    if clashes:
        await ctx.response.send_message(i18n.tr(lang, "pokemon.team.ambiguous", names=', '.join(f'**`{n}`**' for n in clashes)), ephemeral=True)
        return
    slots = await repository.get_team_preset(ctx.user.id, name) if name is not None else None
    if slots is None:
        await ctx.response.send_message(i18n.tr(lang, "pokemon.team.no_preset", name=name or typed_name), ephemeral=True)
        return

    owned_ids = {p["id"] for p in await repository.get_user_pokemon(ctx.user.id)}
    valid_slots = [pid for pid in slots if pid in owned_ids][:6]
    missing = len(slots) - len(valid_slots)

    old_slots = await repository.get_team_slots(ctx.user.id)
    await repository.save_team_slots(ctx.user.id, valid_slots)
    for pid in old_slots:
        if pid not in valid_slots:
            await repository.mark_left_team(pid)
    for pid in valid_slots:
        await repository.mark_rejoined_team(pid)

    note = "\n" + i18n.tr(lang, "pokemon.team.skipped", missing=missing) if missing else ""
    await ctx.response.send_message(
        embed=await render_team_embed(ctx, valid_slots), content=i18n.tr(lang, "pokemon.team.preset_loaded", name=name, warning=note),
        ephemeral=True)


@team_group.command(name="presets", description="List your saved team presets")
async def team_list_presets(ctx: Interaction):
    lang = await i18n.get_user_language(ctx.user.id)
    presets = await repository.get_team_presets(ctx.user.id)
    if not presets:
        await ctx.response.send_message(i18n.tr(lang, "pokemon.team.no_presets"), ephemeral=True)
        return

    lines = []
    for name, slots in presets.items():
        emojis = []
        for pid in slots:
            p = await repository.get_pokemon(pid)
            emojis.append(str(pokemoji(p)) if p else "❔")
        makeup = " ".join(emojis) if emojis else i18n.tr(lang, "pokemon.team.empty_preset")
        lines.append(f"**`{name}`** — {makeup}")

    await ctx.response.send_message(
        embed=Embed(
            title=i18n.tr(lang, "pokemon.team.presets_title", user=ctx.user.display_name),
            description="\n\n".join(lines), color=TEAM_COLOR
        ),
        ephemeral=True
    )


@team_group.command(name="delete", description="Delete a saved team preset")
@describe(name="The preset to delete")
@autocomplete(name=_team_preset_autocomplete)
async def team_delete_preset(ctx: Interaction, name: str):
    lang = await i18n.get_user_language(ctx.user.id)
    typed_name = name
    name, clashes = await _resolve_preset_name(ctx.user.id, name)
    if clashes:
        await ctx.response.send_message(
            i18n.tr(lang, "pokemon.team.ambiguous", names=', '.join(f'**`{n}`**' for n in clashes)), ephemeral=True)
        return
    if name is not None and await repository.delete_team_preset(ctx.user.id, name):
        await ctx.response.send_message(i18n.tr(lang, "pokemon.team.preset_deleted", name=name), ephemeral=True)
    else:
        await ctx.response.send_message(i18n.tr(lang, "pokemon.team.no_preset_2", typed_name=typed_name), ephemeral=True)


async def setup(bot) -> None:
    pass
