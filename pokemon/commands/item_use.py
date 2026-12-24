from __future__ import annotations

from json import loads

from discord import ButtonStyle, Embed, Interaction, SelectOption, TextStyle
from discord.app_commands import Choice, autocomplete, choices, describe
from discord.ui import Button, Modal, Select, TextInput, View, button
from discord.utils import MISSING

from core import i18n
from core.choices import ChoiceSet
from core.text import cmd_mention
from core.scheduling import spawn_task

from pokemon.battle.gimmick_data import DYNAMAX_MAX_LEVEL, MAX_CANDY, MAX_SOUP, TERA_SHARD, TERA_SHARDS_PER_CHANGE, TERA_TYPES, fixed_tera_type, gmax_move_for
from pokemon.commands import repository
from pokemon.commands.display import item_display, item_display_plural, pokedisplay, pokedisplay_naked, pokemoji, pokemon_display_name
from pokemon.commands.evolution import _offer_move_learn, check_item_evolution, evolve_pokemon
from pokemon.commands.groups import item_group, pokemon_group
from pokemon.commands.moveset import move_display_name, move_pp
from pokemon.commands.resolve import resolve_owned_pokemon, respond as _respond, strip_item_label
from pokemon.commands.spawning import has_natures
from pokemon.commands.stats import iv_avg_percent, pokemon_max_hp
from pokemon.dex.form_rules import resolve_item_form_change
from pokemon.dex.natures import NATURES, NATURE_MODS
from pokemon.dex.items_repo import BATTLE_ITEMS, CUSTOM_TRAINING_ITEMS, EV_BERRIES, EV_VITAMINS, EVOLUTION_ITEMS, FORM_ITEMS, HELD_FORM_ITEMS, TRADE_EVOLUTION_ITEMS
from pokemon.dex.learnsets_repo import get_default_repository as get_learnsets
from pokemon.dex.species import get_default_repository as get_species_repo
from pokemon.dex.stat_keys import STAT_KEYS, STAT_LABEL, STAT_SHORT
from pokemon.ui.battle_registry import ACTIVE_BATTLES


ROTOM_ID = 479


def _move_pp_ups_cap(ups: int) -> int:
    return max(0, min(3, ups))


def _boosted_max_pp(base_pp: int, ups: int) -> int:
    ups = _move_pp_ups_cap(ups)
    return base_pp + (base_pp * ups) // 5


class DNASplicersChoiceView(View):
    def __init__(self, kyurem_id: int, lang: str = i18n.DEFAULT_LANGUAGE):
        super().__init__(timeout=None)
        self.kyurem_id = kyurem_id
        self.lang = lang
        w = Button(label=i18n.tr(self.lang, "pokemon.item_use.fuse_white"), style=ButtonStyle.primary, emoji="⬜")
        b = Button(label=i18n.tr(self.lang, "pokemon.item_use.fuse_black"), style=ButtonStyle.danger, emoji="⬛")
        w.callback = self._fuse_white
        b.callback = self._fuse_black
        self.add_item(w)
        self.add_item(b)

    async def _fuse_white(self, ctx: Interaction):
        await self._fuse(ctx, "kyurem-white", "White Kyurem", 643)

    async def _fuse_black(self, ctx: Interaction):
        await self._fuse(ctx, "kyurem-black", "Black Kyurem", 644)

    async def _fuse(self, ctx: Interaction, target_form: str, form_name: str, partner_sid: int):
        lang = await i18n.get_user_language(ctx.user.id)
        species = get_species_repo().get(646)
        if not species or not species.form(target_form):
            await ctx.response.edit_message(content=i18n.tr(lang, "pokemon.item_use.form_not_loaded", form_name=form_name), view=None)
            return
        user_pokemon = await repository.get_user_pokemon(ctx.user.id)
        partner = next((q for q in user_pokemon if q["species_id"] == partner_sid and not q.get("fainted_at")), None)
        if not partner:
            await ctx.response.edit_message(content=i18n.tr(lang, "pokemon.item_use.partner_missing"), view=None)
            return
        await repository.set_pokemon_form(self.kyurem_id, target_form)
        await repository.fuse_partner(self.kyurem_id, partner["id"])
        slots = await repository.get_team_slots(ctx.user.id)
        if partner["id"] in slots:
            slots.remove(partner["id"])
            await repository.save_team_slots(ctx.user.id, slots)
        pname = "Reshiram" if partner_sid == 643 else "Zekrom"
        await ctx.response.edit_message(content=i18n.tr(lang, "pokemon.item_use.fused", pname=pname, form_name=form_name), view=None)


def _nature_blurb(nature: str, lang: str = i18n.DEFAULT_LANGUAGE) -> str:
    mods = NATURE_MODS.get(nature)
    return i18n.tr(lang, "pokemon.item_use.neutral") if not mods else f"+{STAT_SHORT[mods[0]]}, −{STAT_SHORT[mods[1]]}"


class NatureCapsuleView(View):
    def __init__(self, user_id: int, pokemon_id: int, current: str, lang: str = i18n.DEFAULT_LANGUAGE):
        super().__init__(timeout=180)
        self.user_id, self.pokemon_id, self.current = user_id, pokemon_id, current
        self.lang = lang
        options = [SelectOption(label=f"{n} ({_nature_blurb(n, lang)})", value=n) for n in NATURES if n != current]
        select = Select(placeholder=i18n.tr(self.lang, "pokemon.item_use.choose_nature"), options=options[:25])
        select.callback = self._on_pick
        self.add_item(select)

    async def interaction_check(self, ctx: Interaction) -> bool:
        lang = await i18n.get_user_language(ctx.user.id)
        if ctx.user.id != self.user_id:
            await ctx.response.send_message(i18n.tr(lang, "pokemon.item_use.not_for_you"), ephemeral=True)
            return False
        return True

    async def _on_pick(self, ctx: Interaction) -> None:
        lang = await i18n.get_user_language(ctx.user.id)
        nature = ctx.data["values"][0]
        p = await repository.get_pokemon(self.pokemon_id)
        if p is None or p["owner_id"] != self.user_id or self.user_id in ACTIVE_BATTLES:
            await ctx.response.edit_message(content=i18n.tr(lang, "pokemon.item_use.nature_locked"), view=None)
            return
        if await repository.get_item_qty(self.user_id, "Nature Capsule") <= 0:
            await ctx.response.edit_message(content=i18n.tr(lang, "pokemon.item_use.no_capsules"), view=None)
            return
        if not await repository.consume_item(self.user_id, "Nature Capsule", 1):
            await ctx.response.edit_message(content=await i18n.t(self.user_id, "pokemon.item_use.dont_have", item=item_display("Nature Capsule")), embed=None, view=None)
            return
        await repository.set_pokemon_nature(self.pokemon_id, nature)
        await ctx.response.edit_message(
            content=i18n.tr(
            lang, "pokemon.item_use.nature_changed",
            pokemon=pokedisplay_naked(p),
            current=self.current,
            nature=nature,
            blurb=_nature_blurb(nature, lang)),
            view=None
        )
        self.stop()


class TeraShardView(View):
    def __init__(self, user_id: int, pokemon_id: int, current: str | None, lang: str = i18n.DEFAULT_LANGUAGE):
        super().__init__(timeout=180)
        self.user_id, self.pokemon_id, self.current = user_id, pokemon_id, current
        self.lang = lang
        options = [SelectOption(label=t, value=t) for t in TERA_TYPES if t != current]
        select = Select(placeholder=i18n.tr(self.lang, "pokemon.item_use.choose_tera_type"), options=options[:25])
        select.callback = self._on_pick
        self.add_item(select)

    async def interaction_check(self, ctx: Interaction) -> bool:
        lang = await i18n.get_user_language(ctx.user.id)
        if ctx.user.id != self.user_id:
            await ctx.response.send_message(i18n.tr(lang, "pokemon.item_use.not_for_you"), ephemeral=True)
            return False
        return True

    async def _on_pick(self, ctx: Interaction) -> None:
        lang = await i18n.get_user_language(ctx.user.id)
        tera = ctx.data["values"][0]
        p = await repository.get_pokemon(self.pokemon_id)
        if tera not in TERA_TYPES or p is None or p["owner_id"] != self.user_id or self.user_id in ACTIVE_BATTLES:
            await ctx.response.edit_message(content=i18n.tr(lang, "pokemon.item_use.tera_locked"), view=None)
            return
        if await repository.get_item_qty(self.user_id, TERA_SHARD) < TERA_SHARDS_PER_CHANGE:
            await ctx.response.edit_message(
                content=i18n.tr(lang, "pokemon.item_use.need_tera_shards", count=TERA_SHARDS_PER_CHANGE, item=item_display_plural(TERA_SHARD)),
                view=None
            )
            return
        if not await repository.consume_item(self.user_id, TERA_SHARD, TERA_SHARDS_PER_CHANGE):
            await ctx.response.edit_message(content=await i18n.t(self.user_id, "pokemon.item_use.dont_have", item=item_display(TERA_SHARD)), embed=None, view=None)
            return
        await repository.set_pokemon_tera_type(self.pokemon_id, tera)
        await ctx.response.edit_message(
            content=i18n.tr(
                lang, "pokemon.item_use.tera_changed", pokemon=pokedisplay_naked(p),
                current=self.current or i18n.tr(lang, "pokemon.item_use.tera_none"), tera=tera
            ),
            view=None
        )
        self.stop()


class RotomCatalogView(View):
    def __init__(self, user_id: int, pokemon_id: int, species, current_form: str | None, lang: str = i18n.DEFAULT_LANGUAGE):
        super().__init__(timeout=180)
        self.user_id, self.pokemon_id = user_id, pokemon_id
        self.lang = lang
        options = [SelectOption(label=species.name, value="__base__", emoji="🔌")] + [
            SelectOption(label=f.name, value=f.slug) for f in species.forms if not f.is_battle_only and not f.is_mega
        ]
        options = [o for o in options if (o.value if o.value != "__base__" else None) != current_form]
        self.names = {o.value: o.label for o in options}
        select = Select(placeholder=i18n.tr(self.lang, "pokemon.item_use.choose_appliance"), options=options[:25])
        select.callback = self._on_pick
        self.add_item(select)

    async def interaction_check(self, ctx: Interaction) -> bool:
        lang = await i18n.get_user_language(ctx.user.id)
        if ctx.user.id != self.user_id:
            await ctx.response.send_message(i18n.tr(lang, "pokemon.item_use.not_for_you"), ephemeral=True)
            return False
        return True

    async def _on_pick(self, ctx: Interaction) -> None:
        lang = await i18n.get_user_language(ctx.user.id)
        value = ctx.data["values"][0]
        p = await repository.get_pokemon(self.pokemon_id)
        if p is None or p["owner_id"] != self.user_id or self.user_id in ACTIVE_BATTLES:
            await ctx.response.edit_message(content=i18n.tr(lang, "pokemon.item_use.rotom_locked"), view=None)
            return
        await repository.set_pokemon_form(self.pokemon_id, None if value == "__base__" else value)
        await ctx.response.edit_message(content=i18n.tr(lang, "pokemon.item_use.rotom_possessed", pokemon=pokedisplay_naked(p), names=self.names[value]), view=None)
        self.stop()


async def _handle_dna_splicers(ctx: Interaction, p: dict) -> tuple[bool, str]:
    lang = await i18n.get_user_language(ctx.user.id)
    if p.get("form") in ("kyurem-white", "kyurem-black"):
        partner_id = await repository.unfuse_partner(p["id"])
        await repository.set_pokemon_form(p["id"], None)
        suffix = i18n.sentence_separator(lang) + i18n.tr(lang, "pokemon.item_use.absorbed_returned") if partner_id else ""
        return True, i18n.tr(lang, "pokemon.item_use.separated", suffix=suffix)

    user_pokemon = await repository.get_user_pokemon(ctx.user.id)
    reshiram = next((q for q in user_pokemon if q["species_id"] == 643 and not q.get("fainted_at")), None)
    zekrom = next((q for q in user_pokemon if q["species_id"] == 644 and not q.get("fainted_at")), None)
    if not reshiram and not zekrom:
        return False, i18n.tr(lang, "pokemon.item_use.need_partner")
    if reshiram and zekrom:
        view = DNASplicersChoiceView(p["id"], lang)
        await ctx.response.send_message(i18n.tr(lang, "pokemon.item_use.choose_partner"), view=view, ephemeral=True)
        return True, ""

    partner = reshiram or zekrom
    form, pname = ("kyurem-white", "Reshiram") if reshiram else ("kyurem-black", "Zekrom")
    species = get_species_repo().get(646)
    if not species or not species.form(form):
        return False, i18n.tr(lang, "pokemon.item_use.fusion_not_loaded")

    await repository.set_pokemon_form(p["id"], form)
    await repository.fuse_partner(p["id"], partner["id"])
    slots = await repository.get_team_slots(ctx.user.id)
    if partner["id"] in slots:
        slots.remove(partner["id"])
        await repository.save_team_slots(ctx.user.id, slots)
    fname = "White" if reshiram else "Black"
    return True, i18n.tr(lang, "pokemon.item_use.fused_absorbed", pname=pname, fname=fname)


class PPUpMoveSelectView(View):
    def __init__(self, user_id: int, pokemon_id: int, item: str, moves: list[dict], lang: str = i18n.DEFAULT_LANGUAGE):
        super().__init__(timeout=60)
        self.user_id, self.pokemon_id, self.item = user_id, pokemon_id, item
        self.lang = lang
        options = []
        for i, mv in enumerate(moves):
            base_pp = move_pp(mv["name"])
            ups = _move_pp_ups_cap(mv.get("pp_ups", 0))
            if ups >= 3:
                continue
            target_ups = 3 if item == "PP Max" else ups + 1
            options.append(SelectOption(
                label=move_display_name(mv["name"])[:25], value=str(i),
                description=i18n.tr(
                    self.lang, "pokemon.item_use.pp_option",
                    max_pp=mv['max_pp'],
                    boosted_max_pp=_boosted_max_pp(base_pp, target_ups),
                    ups=ups)[:100]
                ))
        if not options:
            options = [SelectOption(label=i18n.tr(self.lang, "pokemon.item_use.no_eligible"), value="__none__")]
        sel = Select(placeholder=i18n.tr(self.lang, "pokemon.item_use.choose_move"), options=options)
        sel.callback = self._on_select
        self.add_item(sel)

    async def interaction_check(self, ctx: Interaction) -> bool:
        lang = await i18n.get_user_language(ctx.user.id)
        if ctx.user.id != self.user_id:
            await ctx.response.send_message(i18n.tr(lang, "pokemon.item_use.not_your_pokemon"), ephemeral=True)
            return False
        return True

    async def _on_select(self, ctx: Interaction):
        lang = await i18n.get_user_language(ctx.user.id)
        val = ctx.data["values"][0]
        if val == "__none__":
            await ctx.response.edit_message(content=i18n.tr(lang, "pokemon.item_use.no_eligible_2"), view=None)
            return
        idx = int(val)
        if await repository.get_item_qty(self.user_id, self.item) <= 0:
            await ctx.response.edit_message(content=i18n.tr(lang, "pokemon.item_use.no_longer_have", item=self.item), view=None)
            return
        p = await repository.get_pokemon(self.pokemon_id)
        if not p or p["owner_id"] != self.user_id:
            await ctx.response.edit_message(content=i18n.tr(lang, "pokemon.item_use.pokemon_gone"), view=None)
            return
        moves = loads(p.get("moves") or "[]")
        if idx >= len(moves):
            await ctx.response.edit_message(content=i18n.tr(lang, "pokemon.item_use.move_gone"), view=None)
            return
        mv = moves[idx]
        base_pp = move_pp(mv["name"])
        cur_ups = _move_pp_ups_cap(mv.get("pp_ups", 0))
        new_ups = 3 if self.item == "PP Max" else _move_pp_ups_cap(cur_ups + 1)
        if new_ups <= cur_ups:
            await ctx.response.edit_message(content=i18n.tr(lang, "pokemon.item_use.move_maxed"), view=None)
            return
        old_max = mv["max_pp"]
        new_max = _boosted_max_pp(base_pp, new_ups)
        gained = new_max - old_max
        mv["max_pp"], mv["pp"], mv["pp_ups"] = new_max, min(new_max, mv["pp"] + gained), new_ups
        if not await repository.consume_item(self.user_id, self.item, 1):
            await ctx.response.edit_message(content=await i18n.t(self.user_id, "pokemon.item_use.dont_have", item=item_display(self.item)), embed=None, view=None)
            return
        await repository.set_pokemon_moves(self.pokemon_id, moves)
        await ctx.response.edit_message(
            content=i18n.tr(
                lang, "pokemon.item_use.pp_used",
                item=self.item,
                move=move_display_name(mv['name']),
                new_max=new_max,
                new_ups=new_ups
            ),
            view=None
        )


class IVBoosterView(View):
    def __init__(self, user_id: int, pokemon_id: int, pname: str, ivs: dict, lang: str = i18n.DEFAULT_LANGUAGE):
        super().__init__(timeout=None)
        self.lang = lang
        self._confirm.label = i18n.tr(lang, "pokemon.item_use.confirm")
        self._cancel.label = i18n.tr(lang, "pokemon.item_use.cancel")
        self.user_id = user_id
        self.pokemon_id = pokemon_id
        self.pname = pname
        self.ivs = dict(ivs)
        self.pool = 10
        self._build_select()

    def _build_select(self):
        for item in list(self.children):
            if isinstance(item, Select):
                self.remove_item(item)
        if self.pool > 0:
            options = [
                SelectOption(label=f"{STAT_LABEL[stat]}: {self.ivs[stat]} → {self.ivs[stat] + 1}", value=stat)
                for stat in STAT_KEYS if self.ivs[stat] < 31
            ]
            if options:
                sel = Select(placeholder=i18n.tr(self.lang, "pokemon.item_use.spend_point", pool=self.pool), options=options)
                sel.callback = self._on_pick
                self.add_item(sel)

    def build_embed(self) -> Embed:
        lines = [f"**{STAT_LABEL[s]:<7}** {self.ivs[s]:>2}/31" for s in STAT_KEYS]
        embed = Embed(
            title=i18n.tr(self.lang, "pokemon.item_use.iv_title", pname=self.pname),
            description="\n".join(lines) + "\n\n" + i18n.tr(self.lang, "pokemon.item_use.iv_remaining", pool=self.pool), color=0xF52754
        )
        embed.set_footer(text=i18n.tr(self.lang, "pokemon.item_use.iv_footer"))
        return embed

    async def interaction_check(self, ctx: Interaction) -> bool:
        lang = await i18n.get_user_language(ctx.user.id)
        if ctx.user.id != self.user_id:
            await ctx.response.send_message(i18n.tr(lang, "pokemon.item_use.not_your_pokemon"), ephemeral=True)
            return False
        return True

    async def _on_pick(self, ctx: Interaction):
        lang = await i18n.get_user_language(ctx.user.id)
        stat = ctx.data["values"][0]
        if self.pool <= 0:
            await ctx.response.send_message(i18n.tr(lang, "pokemon.item_use.no_points"), ephemeral=True)
            return
        self.ivs[stat] = min(31, self.ivs[stat] + 1)
        self.pool -= 1
        self._build_select()
        await ctx.response.edit_message(embed=self.build_embed(), view=self)

    @button(label="Confirm", style=ButtonStyle.success, emoji="✅")
    async def _confirm(self, ctx: Interaction, _: Button):
        lang = await i18n.get_user_language(ctx.user.id)
        if self.pool == 10:
            await ctx.response.send_message(i18n.tr(lang, "pokemon.item_use.nothing_spent"), ephemeral=True)
            return
        if await repository.get_item_qty(self.user_id, "IV Booster") <= 0:
            await ctx.response.edit_message(content=i18n.tr(lang, "pokemon.item_use.no_iv_booster"), embed=None, view=None)
            return
        p = await repository.get_pokemon(self.pokemon_id)
        if not p or p["owner_id"] != self.user_id:
            await ctx.response.edit_message(content=i18n.tr(lang, "pokemon.item_use.pokemon_gone"), embed=None, view=None)
            return
        if not await repository.consume_item(self.user_id, "IV Booster", 1):
            await ctx.response.edit_message(content=await i18n.t(self.user_id, "pokemon.item_use.dont_have", item=item_display("IV Booster")), embed=None, view=None)
            return
        await repository.set_pokemon_ivs(self.pokemon_id, self.ivs)
        await ctx.response.edit_message(
            content=i18n.tr(lang, "pokemon.item_use.ivs_updated", pname=self.pname, iv=iv_avg_percent(self.ivs)),
            embed=None, view=None
        )
        self.stop()

    @button(label="Cancel", style=ButtonStyle.danger, emoji="✖️")
    async def _cancel(self, ctx: Interaction, _: Button):
        lang = await i18n.get_user_language(ctx.user.id)
        await ctx.response.edit_message(content=i18n.tr(lang, "pokemon.item_use.iv_cancelled"), embed=None, view=None)
        self.stop()


def ev_stat_cap(generation: int | None) -> int:
    return 255 if generation is not None and generation <= 5 else 252


class EVStatInputModal(Modal):
    def __init__(self, view: EVReorganizeView, stat: str):
        super().__init__(title=i18n.tr(view.lang, "pokemon.item_use.set_evs", stat_label=STAT_LABEL[stat]))
        self.view_ref = view
        self.stat = stat
        current = view.evs[stat]
        other_total = view.total_used - current
        remaining_room = min(view.cap, 510 - other_total)
        self.input = TextInput(
            label=i18n.tr(
                view.lang, "pokemon.item_use.ev_input",
                stat_label=STAT_LABEL[stat],
                remaining_room=remaining_room,
                current=current
            ),
            style=TextStyle.short, default=str(current), max_length=3
        )
        self.add_item(self.input)

    async def on_submit(self, ctx: Interaction):
        lang = await i18n.get_user_language(ctx.user.id)
        raw = self.input.value.strip()
        if not raw.isdigit():
            await ctx.response.send_message(i18n.tr(lang, "pokemon.item_use.whole_number"), ephemeral=True)
            return
        val = int(raw)
        cap = self.view_ref.cap
        if val < 0 or val > cap:
            await ctx.response.send_message(i18n.tr(lang, "pokemon.item_use.ev_range", cap=cap), ephemeral=True)
            return
        other_total = self.view_ref.total_used - self.view_ref.evs[self.stat]
        if other_total + val > 510:
            room = max(0, 510 - other_total)
            await ctx.response.send_message(
                i18n.tr(lang, "pokemon.item_use.ev_over_cap", room=room),
                ephemeral=True
            )
            return
        self.view_ref.evs[self.stat] = val
        self.view_ref.total_used = sum(self.view_ref.evs.values())
        self.view_ref._build_select()
        await ctx.response.edit_message(embed=self.view_ref.build_embed(), view=self.view_ref)


class EVReorganizeView(View):
    def __init__(self, user_id: int, pokemon_id: int, pname: str, current_evs: dict, lang: str = i18n.DEFAULT_LANGUAGE, cap: int = 252):
        super().__init__(timeout=None)
        self.lang = lang
        self.cap = cap
        self._save.label = i18n.tr(lang, "pokemon.item_use.save")
        self._reset.label = i18n.tr(lang, "pokemon.item_use.reset")
        self._cancel.label = i18n.tr(lang, "pokemon.item_use.cancel")
        self.user_id = user_id
        self.pokemon_id = pokemon_id
        self.pname = pname
        self.original_evs = dict(current_evs)
        self.evs = dict(self.original_evs)
        self.total_used = sum(self.evs.values())
        self._build_select()

    def _build_select(self):
        for item in list(self.children):
            if isinstance(item, Select):
                self.remove_item(item)
        options = [
            SelectOption(label=f"{STAT_LABEL[stat]}: {self.evs[stat]}/{self.cap}", value=stat)
            for stat in STAT_KEYS
        ]
        sel = Select(placeholder=i18n.tr(self.lang, "pokemon.item_use.choose_stat"), options=options)
        sel.callback = self._on_pick_stat
        self.add_item(sel)

    def build_embed(self) -> Embed:
        lines = []
        for stat in STAT_KEYS:
            v = self.evs[stat]
            filled = min(20, v * 20 // self.cap)
            bar = "█" * filled + "░" * (20 - filled)
            lines.append(f"**{STAT_LABEL[stat]:<7}** `{bar}` {v:>3}/{self.cap}")
        remaining = 510 - self.total_used
        embed = Embed(
            title=i18n.tr(self.lang, "pokemon.item_use.ev_title", pname=self.pname),
            description="\n".join(lines) + "\n\n" + i18n.tr(self.lang, "pokemon.item_use.ev_totals", total_used=self.total_used, remaining=remaining),
            color=0xF52754
        )
        embed.set_footer(text=i18n.tr(self.lang, "pokemon.item_use.ev_footer"))
        return embed

    async def interaction_check(self, ctx: Interaction) -> bool:
        lang = await i18n.get_user_language(ctx.user.id)
        if ctx.user.id != self.user_id:
            await ctx.response.send_message(i18n.tr(lang, "pokemon.item_use.not_your_pokemon"), ephemeral=True)
            return False
        return True

    async def _on_pick_stat(self, ctx: Interaction):
        stat = ctx.data["values"][0]
        await ctx.response.send_modal(EVStatInputModal(self, stat))

    @button(label="Save", style=ButtonStyle.success, emoji="✅")
    async def _save(self, ctx: Interaction, _: Button):
        lang = await i18n.get_user_language(ctx.user.id)
        if await repository.get_item_qty(self.user_id, "EV Reorganizer") <= 0:
            await ctx.response.edit_message(content=i18n.tr(lang, "pokemon.item_use.no_reorganizer"), embed=None, view=None)
            return
        p = await repository.get_pokemon(self.pokemon_id)
        if not p or p["owner_id"] != self.user_id:
            await ctx.response.edit_message(content=i18n.tr(lang, "pokemon.item_use.pokemon_gone"), embed=None, view=None)
            return
        if self.total_used > 510:
            await ctx.response.send_message(i18n.tr(lang, "pokemon.item_use.ev_exceed"), ephemeral=True)
            return
        if not await repository.consume_item(self.user_id, "EV Reorganizer", 1):
            await ctx.response.send_message(await i18n.t(self.user_id, "pokemon.item_use.dont_have", item=item_display("EV Reorganizer")), ephemeral=True)
            return
        await repository.set_pokemon_evs(self.pokemon_id, self.evs)
        breakdown = " / ".join(f"{STAT_LABEL[k]} {v}" for k, v in self.evs.items() if v) or i18n.tr(lang, "pokemon.item_use.all_zero")
        await ctx.response.edit_message(
            content=i18n.tr(lang, "pokemon.item_use.evs_saved", pname=self.pname, total_used=self.total_used, breakdown=breakdown),
            embed=None, view=None
        )
        self.stop()

    @button(label="Reset", style=ButtonStyle.gray, emoji="↩️")
    async def _reset(self, ctx: Interaction, _: Button):
        self.evs = dict(self.original_evs)
        self.total_used = sum(self.evs.values())
        self._build_select()
        await ctx.response.edit_message(embed=self.build_embed(), view=self)

    @button(label="Cancel", style=ButtonStyle.danger, emoji="✖️")
    async def _cancel(self, ctx: Interaction, _: Button):
        lang = await i18n.get_user_language(ctx.user.id)
        await ctx.response.edit_message(content=i18n.tr(lang, "pokemon.item_use.ev_cancelled"), embed=None, view=None)
        self.stop()


_USABLE_FORM_ITEMS = tuple(n for n in FORM_ITEMS if n not in HELD_FORM_ITEMS)


async def _item_use_autocomplete(ctx: Interaction, current: str) -> list[Choice[str]]:
    qties = await repository.get_item_qties(ctx.user.id)
    usable_catalogs = (
        BATTLE_ITEMS, EV_VITAMINS, EV_BERRIES, CUSTOM_TRAINING_ITEMS, EVOLUTION_ITEMS,
        TRADE_EVOLUTION_ITEMS, _USABLE_FORM_ITEMS,
    )
    names = {n for cat in usable_catalogs for n in cat} | {"DNA Splicers", "PP Up", "PP Max"}
    current = strip_item_label(current)
    options = []
    for name in sorted(names):
        qty = qties.get(name, 0)
        if qty > 0 and current.lower() in name.lower():
            options.append(Choice(name=f"{name} (×{qty})", value=name))
    for name, qty in qties.items():
        if name.startswith("TM: ") and qty > 0 and current.lower() in move_display_name(name[4:]).lower():
            options.append(Choice(name=f"{move_display_name(name[4:])} (×{qty})", value=name))
    return options[:25]


@item_group.command(name="use", description="Use any item from your bag on one of your Pokémon")
@describe(
    pokemon="The Pokémon to use the item on (ID, nickname, or species name)", item="The item to use",
    item2="Another item to use", item3="Another item to use"
)
@autocomplete(item=_item_use_autocomplete, item2=_item_use_autocomplete, item3=_item_use_autocomplete)
async def item_use(ctx: Interaction, pokemon: str, item: str, item2: str | None = None, item3: str | None = None):
    lang = await i18n.get_user_language(ctx.user.id)
    if ctx.user.id in ACTIVE_BATTLES:
        await ctx.response.send_message(
            i18n.tr(lang, "pokemon.item_use.use_in_battle"),
            ephemeral=True
        )
        return

    p = await resolve_owned_pokemon(ctx, pokemon)
    if not p or p["owner_id"] != ctx.user.id:
        await _respond(ctx, i18n.tr(lang, "pokemon.item_use.no_match", pokemon=pokemon), ephemeral=True)
        return

    names = [n for n in (item, item2, item3) if n]
    if len(names) == 1:
        await _use_item(ctx, p, names[0], _respond)
        return

    lines: list[str] = []

    async def respond(ctx: Interaction, content: str | None = None, **kwargs) -> None:
        if content and not kwargs.keys() & { "view", "embed" }:
            lines.append(content)
        elif ctx.response.is_done():
            await ctx.followup.send(content or MISSING, **kwargs)
        else:
            await ctx.response.send_message(content, **kwargs)

    for name in names:
        fresh = await repository.get_pokemon(p["id"])
        if not fresh or fresh["owner_id"] != ctx.user.id:
            lines.append(i18n.tr(lang, "pokemon.item_use.no_longer_yours"))
            break
        await _use_item(ctx, fresh, name, respond)
    if lines:
        text = "\n".join(lines)
        if ctx.response.is_done():
            await ctx.followup.send(text, ephemeral=True)
        else:
            await ctx.response.send_message(text, ephemeral=True)


async def _use_item(ctx: Interaction, p: dict, item: str, respond) -> None:
    lang = await i18n.get_user_language(ctx.user.id)
    pokemon_id = p["id"]
    species = get_species_repo().get(p["species_id"])
    if not species:
        await respond(ctx, i18n.tr(lang, "pokemon.item_use.unknown_species"), ephemeral=True)
        return
    generation = await repository.guild_generation(ctx.guild_id)
    mx = pokemon_max_hp(p, species, generation)

    item_clean = strip_item_label(item)
    all_named = (
        list(BATTLE_ITEMS) + list(EV_VITAMINS) + list(EV_BERRIES) + list(CUSTOM_TRAINING_ITEMS)
        + list(EVOLUTION_ITEMS) + list(TRADE_EVOLUTION_ITEMS) + list(_USABLE_FORM_ITEMS) + ["DNA Splicers"]
    )
    matched = next((n for n in all_named if n.lower() == item_clean.lower()), None)
    if not matched and item_clean.startswith("TM: "):
        matched = item_clean
    if not matched:
        qties = await repository.get_item_qties(ctx.user.id)
        matched = next(
            (n for n, q in qties.items()
             if q > 0 and n.startswith("TM: ") and move_display_name(n[4:]).lower() == item_clean.lower()), None
        )
    if not matched:
        await respond(ctx, i18n.tr(lang, "pokemon.item_use.not_usable"), ephemeral=True)
        return
    item_clean = matched

    if await repository.get_item_qty(ctx.user.id, item_clean) <= 0:
        await respond(ctx, i18n.tr(lang, "pokemon.item_use.have_none", item=item_display_plural(item_clean)), ephemeral=True)
        return

    if item_clean == "DNA Splicers" and species.id == 646:
        ok, msg = await _handle_dna_splicers(ctx, p)
        if msg:
            await respond(ctx, msg, ephemeral=True)
        return

    if item_clean == "Rotom Catalog":
        if species.id != ROTOM_ID:
            await respond(ctx, i18n.tr(lang, "pokemon.item_use.rotom_only"), ephemeral=True)
            return
        await respond(
            ctx, i18n.tr(lang, "pokemon.item_use.which_appliance", pokemon=pokedisplay(p)),
            view=RotomCatalogView(ctx.user.id, pokemon_id, species, p.get("form"), lang),
            ephemeral=True
        )
        return

    if item_clean in FORM_ITEMS:
        new_form, consume, err = resolve_item_form_change(species.id, p.get("form"), p.get("status_cond"), item_clean, lang=lang)
        if err:
            await respond(ctx, err, ephemeral=True)
            return
        if consume:
            if await repository.get_item_qty(ctx.user.id, item_clean) <= 0:
                await respond(ctx, i18n.tr(lang, "pokemon.item_use.dont_have", item=item_display(item_clean)), ephemeral=True)
                return
            if not await repository.consume_item(ctx.user.id, item_clean, 1):
                await respond(ctx, await i18n.t(ctx.user.id, "pokemon.item_use.dont_have", item=item_display(item_clean)), ephemeral=True)
                return
        await repository.set_pokemon_form(pokemon_id, new_form)
        new_form_obj = species.form(new_form) if new_form else None
        form_name = new_form_obj.name if new_form_obj else species.name
        msg = i18n.tr(lang, "pokemon.item_use.form_changed", pokemon=pokedisplay_naked(p), form_name=form_name) if new_form else \
            i18n.tr(lang, "pokemon.item_use.form_reverted", pokemon=pokedisplay_naked(p))
        await respond(ctx, msg, ephemeral=True)
        return

    if item_clean in EVOLUTION_ITEMS or item_clean in TRADE_EVOLUTION_ITEMS:
        evo = await check_item_evolution(p, item_clean, generation)
        if not evo:
            await respond(
                ctx, i18n.tr(lang, "pokemon.item_use.no_evolution", item=item_display_plural(item_clean), pokemon=pokedisplay(p)),
                ephemeral=True
            )
            return
        if not await repository.consume_item(ctx.user.id, item_clean, 1):
            await respond(ctx, await i18n.t(ctx.user.id, "pokemon.item_use.dont_have", item=item_display(item_clean)), ephemeral=True)
            return
        old_emoji, old_name = pokemoji(p), pokemon_display_name(p)
        await evolve_pokemon(ctx.client, pokemon_id, evo.to_id, generation)
        new_sp = get_species_repo().get(evo.to_id)
        embed = Embed(
            title=i18n.tr(
                lang, "pokemon.item_use.evolved",
                old_emoji=old_emoji,
                old_name=old_name,
                new_sp=new_sp.name if new_sp else evo.to_name
            ),
            color=0xF7B71E
        )
        await respond(ctx, embed=embed)
        return

    if item_clean in EV_VITAMINS:
        evs = repository.parse_evs(p.get("evs"))
        stat = EV_VITAMINS[item_clean]["stat"]
        total = sum(evs.values())
        if evs[stat] >= 100:
            await respond(ctx, i18n.tr(lang, "pokemon.item_use.vitamin_maxed", evs=evs[stat]), ephemeral=True)
            return
        if total >= 510:
            await respond(ctx, i18n.tr(lang, "pokemon.item_use.ev_capped"), ephemeral=True)
            return
        gain = min(10, 100 - evs[stat], 510 - total)
        if not await repository.consume_item(ctx.user.id, item_clean, 1):
            await respond(ctx, await i18n.t(ctx.user.id, "pokemon.item_use.dont_have", item=item_display(item_clean)), ephemeral=True)
            return
        evs[stat] = evs[stat] + gain
        await repository.set_pokemon_evs(pokemon_id, evs)
        await respond(
            ctx, i18n.tr(
                lang, "pokemon.item_use.vitamin_used",
                item=item_display(item_clean),
                pokemon=pokedisplay(p),
                stat_label=STAT_LABEL[stat],
                evs=evs[stat],
                total=sum(evs.values())
            ),
            ephemeral=True
        )
        return

    if item_clean in EV_BERRIES:
        evs = repository.parse_evs(p.get("evs"))
        stat = EV_BERRIES[item_clean]["stat"]
        if evs[stat] <= 0:
            await respond(ctx, i18n.tr(lang, "pokemon.item_use.no_evs_remove"), ephemeral=True)
            return
        if not await repository.consume_item(ctx.user.id, item_clean, 1):
            await respond(ctx, await i18n.t(ctx.user.id, "pokemon.item_use.dont_have", item=item_display(item_clean)), ephemeral=True)
            return
        evs[stat] = max(0, evs[stat] - 10)
        await repository.set_pokemon_evs(pokemon_id, evs)
        await respond(
            ctx,
            i18n.tr(lang, "pokemon.item_use.berry_used", item=item_display(item_clean), stat_label=STAT_LABEL[stat], evs=evs[stat]),
            ephemeral=True
        )
        return

    if item_clean == "EV Reorganizer":
        evs = repository.parse_evs(p.get("evs"))
        if sum(evs.values()) <= 0:
            await respond(ctx, i18n.tr(lang, "pokemon.item_use.no_evs_reorganize", pokemon=pokedisplay(p)), ephemeral=True)
            return
        view = EVReorganizeView(ctx.user.id, pokemon_id, pokedisplay_naked(p), evs, lang, ev_stat_cap(generation))
        await respond(ctx, embed=view.build_embed(), view=view, ephemeral=True)
        return

    if item_clean == "IV Booster":
        ivs = repository.parse_ivs(p["ivs"])
        if all(v >= 31 for v in ivs.values()):
            await respond(ctx, i18n.tr(lang, "pokemon.item_use.perfect_ivs"), ephemeral=True)
            return
        view = IVBoosterView(ctx.user.id, pokemon_id, pokedisplay_naked(p), ivs, lang)
        await respond(ctx, embed=view.build_embed(), view=view, ephemeral=True)
        return

    if item_clean == "Nature Capsule":
        if not has_natures(generation):
            await respond(ctx, i18n.tr(lang, "pokemon.item_use.no_natures"), ephemeral=True)
            return
        if species.rarity not in ("legendary", "mythical"):
            await respond(ctx, i18n.tr(lang, "pokemon.item_use.capsule_legend_only"), ephemeral=True)
            return
        await respond(
            ctx,
            i18n.tr(lang, "pokemon.item_use.which_nature", pokemon=pokedisplay(p), nature=p['nature']),
            view=NatureCapsuleView(ctx.user.id, pokemon_id, p["nature"], lang), ephemeral=True
        )
        return

    if item_clean == MAX_CANDY:
        level = int(p.get("dynamax_level") or 0)
        if level >= DYNAMAX_MAX_LEVEL:
            await respond(ctx, i18n.tr(lang, "pokemon.item_use.max_candy_maxed", pokemon=pokedisplay(p)), ephemeral=True)
            return
        if not await repository.consume_item(ctx.user.id, item_clean, 1):
            await respond(ctx, await i18n.t(ctx.user.id, "pokemon.item_use.dont_have", item=item_display(item_clean)), ephemeral=True)
            return
        await repository.set_pokemon_dynamax_level(pokemon_id, level + 1)
        await respond(
            ctx, i18n.tr(
                lang, "pokemon.item_use.max_candy_used", item=item_display(item_clean), pokemon=pokedisplay(p),
                level=level + 1, max=DYNAMAX_MAX_LEVEL
            ),
            ephemeral=True
        )
        return

    if item_clean == MAX_SOUP:
        if gmax_move_for(species.id, p.get("form")) is None:
            await respond(ctx, i18n.tr(lang, "pokemon.item_use.no_gmax_form", pokemon=pokedisplay(p)), ephemeral=True)
            return
        has = bool(p.get("gigantamax"))
        if not await repository.consume_item(ctx.user.id, item_clean, 1):
            await respond(ctx, await i18n.t(ctx.user.id, "pokemon.item_use.dont_have", item=item_display(item_clean)), ephemeral=True)
            return
        await repository.set_pokemon_gigantamax(pokemon_id, not has)
        await respond(
            ctx, i18n.tr(
                lang, "pokemon.item_use.max_soup_removed" if has else "pokemon.item_use.max_soup_added",
                item=item_display(item_clean), pokemon=pokedisplay(p)
            ),
            ephemeral=True
        )
        return

    if item_clean == TERA_SHARD:
        if fixed_tera_type(species, p.get("form")):
            await respond(ctx, i18n.tr(lang, "pokemon.item_use.tera_fixed", pokemon=pokedisplay(p)), ephemeral=True)
            return
        if await repository.get_item_qty(ctx.user.id, item_clean) < TERA_SHARDS_PER_CHANGE:
            await respond(
                ctx, i18n.tr(
                    lang, "pokemon.item_use.tera_shards_needed", count=TERA_SHARDS_PER_CHANGE,
                    item=item_display_plural(item_clean)
                ),
                ephemeral=True
            )
            return
        await respond(
            ctx,
            i18n.tr(
                lang, "pokemon.item_use.which_tera", pokemon=pokedisplay(p),
                current=p.get("tera_type") or i18n.tr(lang, "pokemon.item_use.tera_none"),
                count=TERA_SHARDS_PER_CHANGE
            ),
            view=TeraShardView(ctx.user.id, pokemon_id, p.get("tera_type"), lang), ephemeral=True
        )
        return

    if item_clean == "Ability Capsule":
        non_hidden = [a.name for a in species.abilities if not a.is_hidden]
        current_ability = p.get("ability")
        if len(non_hidden) < 2:
            await respond(
                ctx, i18n.tr(lang, "pokemon.item_use.no_second_ability", pokemon=pokedisplay(p)),
                ephemeral=True
            )
            return
        if current_ability not in non_hidden:
            await respond(
                ctx, i18n.tr(lang, "pokemon.item_use.ability_locked", pokemon=pokedisplay(p)),
                ephemeral=True
            )
            return
        new_ability = next(a for a in non_hidden if a != current_ability)
        if not await repository.consume_item(ctx.user.id, item_clean, 1):
            await respond(ctx, await i18n.t(ctx.user.id, "pokemon.item_use.dont_have", item=item_display(item_clean)), ephemeral=True)
            return
        await repository.set_pokemon_ability(pokemon_id, new_ability)
        await respond(
            ctx, i18n.tr(
                lang, "pokemon.item_use.ability_changed",
                item=item_display(item_clean),
                pokemon=pokedisplay(p),
                current_ability=current_ability.replace('-', ' ').title(),
                new_ability=new_ability.replace('-', ' ').title()
            ),
            ephemeral=True
        )
        return

    if item_clean in ("PP Up", "PP Max"):
        moves = loads(p.get("moves") or "[]")
        if not moves:
            await respond(ctx, i18n.tr(lang, "pokemon.item_use.no_moves_upgrade"), ephemeral=True)
            return
        view = PPUpMoveSelectView(ctx.user.id, pokemon_id, item_clean, moves, lang)
        await respond(ctx, i18n.tr(lang, "pokemon.item_use.which_move", item_clean=item_clean), view=view, ephemeral=True)
        return

    if item_clean in ("Revive", "Max Revive"):
        if not p["fainted_at"]:
            await respond(ctx, i18n.tr(lang, "pokemon.item_use.not_fainted"), ephemeral=True)
            return
        new_hp = None if item_clean == "Max Revive" else mx // 2
        if not await repository.consume_item(ctx.user.id, item_clean, 1):
            await respond(ctx, await i18n.t(ctx.user.id, "pokemon.item_use.dont_have", item=item_display(item_clean)), ephemeral=True)
            return
        if new_hp is None or new_hp >= mx:
            await repository.set_hurt_at(pokemon_id, None)
        await repository.revive_pokemon(pokemon_id, new_hp)
        await respond(
            ctx, i18n.tr(
                lang, "pokemon.item_use.revived",
                item=item_display(item_clean),
                pokemon=pokedisplay(p),
                new_hp=new_hp if new_hp is not None else mx,
                mx=mx
            ),
            ephemeral=True
        )
        return

    if item_clean in BATTLE_ITEMS:
        if p["fainted_at"]:
            await respond(ctx, i18n.tr(lang, "pokemon.item_use.fainted_item", item=item_display(item_clean)), ephemeral=True)
            return
        d = BATTLE_ITEMS[item_clean]
        if d.get("type") not in ("heal", "full", "cure", "pp", "pp_all"):
            await respond(ctx, i18n.tr(lang, "pokemon.item_use.not_outside_battle", item=item_display(item_clean)), ephemeral=True)
            return
        cur = min(p["current_hp"], mx) if p["current_hp"] is not None else mx
        status = p.get("status_cond")
        if d["type"] in ("heal", "full") and cur >= mx and not (d["type"] == "full" and status):
            await respond(ctx, i18n.tr(lang, "pokemon.item_use.full_hp"), ephemeral=True)
            return
        if d["type"] == "cure" and status != d["cures"] and d["cures"] != "all":
            await respond(ctx, i18n.tr(lang, "pokemon.item_use.no_cure", item=item_display(item_clean), status=status.title()), ephemeral=True)
            return

        if not await repository.consume_item(ctx.user.id, item_clean, 1):
            await respond(ctx, await i18n.t(ctx.user.id, "pokemon.item_use.dont_have", item=item_display(item_clean)), ephemeral=True)
            return
        parts = []
        moves = loads(p.get("moves") or "[]")
        if d["type"] in ("heal", "full"):
            healed = min(d["hp"], mx - cur)
            cur = min(mx, cur + d["hp"])
            parts.append(i18n.tr(lang, "pokemon.item_use.restored_hp", healed=healed))
            if d["type"] == "full" and status:
                status = None
                parts.append(i18n.tr(lang, "pokemon.item_use.cured_all"))
        elif d["type"] == "cure":
            status = None
            parts.append(i18n.tr(lang, "pokemon.item_use.cured_all_conditions") if d['cures'] == 'all' else i18n.tr(lang, "pokemon.item_use.cured_one", condition=d['cures']))
        elif d["type"] == "pp":
            if not moves:
                await respond(ctx, i18n.tr(lang, "pokemon.item_use.no_moves", pokemon=pokedisplay(p)), ephemeral=True)
                return
            mv = min(moves, key=lambda m: m["pp"])
            mv["pp"] = min(mv["max_pp"], mv["pp"] + d["pp"])
            parts.append(i18n.tr(lang, "pokemon.item_use.restored_pp", move=move_display_name(mv['name'])))
            await repository.set_pokemon_moves(pokemon_id, moves)
            await repository.set_pp_reset(pokemon_id, None)
        elif d["type"] == "pp_all":
            for mv in moves:
                mv["pp"] = min(mv["max_pp"], mv["pp"] + d["pp"])
            parts.append(i18n.tr(lang, "pokemon.item_use.restored_pp_all"))
            await repository.set_pokemon_moves(pokemon_id, moves)
            await repository.set_pp_reset(pokemon_id, None)

        if cur >= mx:
            await repository.set_hurt_at(pokemon_id, None)
        await repository.set_pokemon_hp_status(pokemon_id, cur, status)
        joined = ", ".join(parts)
        await respond(ctx, i18n.join_sentences(
            lang, i18n.tr(lang, "pokemon.item_use.used_on", item=item_display(item_clean), pokemon=pokedisplay(p)), joined[:1].upper() + joined[1:] + "."
        ), ephemeral=True)
        return

    if item_clean.startswith("TM: "):
        move_name = item_clean[4:]
        species_tms = get_learnsets().get(p["species_id"], await repository.guild_generation(ctx.guild_id)).tm_moves
        if move_name not in species_tms:
            await respond(ctx, i18n.tr(lang, "pokemon.item_use.cant_learn_tm", move=move_display_name(move_name), pokemon=pokedisplay(p)), ephemeral=True)
            return

        async def handle_move_learn():
            learned = await _offer_move_learn(ctx.client, pokemon_id, ctx.user.id, move_name)
            if learned:
                await repository.add_item(ctx.user.id, item_clean, -1)

        await respond(ctx, i18n.tr(lang, "pokemon.item_use.used_on_2", move=move_display_name(move_name), pokemon=pokedisplay(p)), ephemeral=True)
        spawn_task(handle_move_learn())
        return

    await respond(ctx, i18n.tr(lang, "pokemon.item_use.cant_use", item=item_display(item_clean)), ephemeral=True)

HEAL_ITEM = ChoiceSet((
    "Potion", "Super Potion", "Hyper Potion", "Max Potion", "Full Restore", "Revive", "Max Revive", "Antidote",
    "Burn Heal", "Ice Heal", "Awakening", "Paralyze Heal", "Full Heal", "Ether", "Max Ether", "Elixir", "Max Elixir"
))


def plan_auto_heal(qties: dict[str, int], cur: int, mx: int, status: str | None) -> tuple[list[tuple[str, int]], int, str | None]:
    uses: list[tuple[str, int]] = []
    if status:
        cures = "poison" if status == "bad_poison" else status
        cure = next((n for n, d in BATTLE_ITEMS.items() if d["type"] == "cure" and d["cures"] == cures and qties.get(n, 0) > 0), None) \
            or next((n for n, d in BATTLE_ITEMS.items() if d["type"] == "cure" and d["cures"] == "all" and qties.get(n, 0) > 0), None)
        if cure:
            uses.append((cure, 1))
            status = None

    missing = mx - cur
    potions = sorted(((n, d["hp"]) for n, d in BATTLE_ITEMS.items() if d["type"] == "heal"), key=lambda x: -x[1])
    for name, hp in potions:
        count = min(qties.get(name, 0), missing // hp)
        if count > 0:
            uses.append((name, count))
            missing -= count * hp
    return uses, mx - missing, status


@pokemon_group.command(name="heal", description="Heal one of your Pokémon using items from your bag")
@describe(
    pokemon="The Pokémon to heal (ID, nickname, or species name)",
    item="Specific item to use (leave blank to auto-select from your bag)"
)
@choices(item=HEAL_ITEM.choices)
async def pokemon_heal(ctx: Interaction, pokemon: str, item: str | None = None):
    item = HEAL_ITEM.resolve(item)
    lang = await i18n.get_user_language(ctx.user.id)
    if ctx.user.id in ACTIVE_BATTLES:
        await _respond(ctx, i18n.tr(lang, "pokemon.item_use.in_battle"), ephemeral=True)
        return

    p = await resolve_owned_pokemon(ctx, pokemon)
    if not p or p["owner_id"] != ctx.user.id:
        await _respond(ctx, i18n.tr(lang, "pokemon.item_use.no_match", pokemon=pokemon), ephemeral=True)
        return

    if item is not None:
        await _use_item(ctx, p, item, _respond)
        return

    if p["fainted_at"]:
        for revive in ("Revive", "Max Revive"):
            if await repository.get_item_qty(ctx.user.id, revive) > 0:
                await _use_item(ctx, p, revive, _respond)
                return
        await _respond(ctx, i18n.tr(lang, "pokemon.item_use.no_revive", item=item_display_plural('Revive'), command=cmd_mention('pokemon shop')), ephemeral=True)
        return

    species = get_species_repo().get(p["species_id"])
    if not species:
        await _respond(ctx, i18n.tr(lang, "pokemon.item_use.unknown_species"), ephemeral=True)
        return
    mx = pokemon_max_hp(p, species, await repository.guild_generation(ctx.guild_id))
    cur = min(p["current_hp"], mx) if p["current_hp"] is not None else mx
    status = p.get("status_cond")
    if cur >= mx and not status:
        await _respond(ctx, i18n.tr(lang, "pokemon.item_use.topped_off", pokemon=pokedisplay(p)), ephemeral=True)
        return

    uses, new_hp, new_status = plan_auto_heal(await repository.get_item_qties(ctx.user.id), cur, mx, status)
    if not uses:
        await _respond(
            ctx, i18n.tr(lang, "pokemon.item_use.would_overheal", pokemon=pokedisplay(p)), ephemeral=True
        )
        return

    if not await repository.consume_items(ctx.user.id, dict(uses)):
        await _respond(ctx, await i18n.t(ctx.user.id, "pokemon.item_use.dont_have", item=item_display(uses[0][0])), ephemeral=True)
        return
    if new_hp >= mx:
        await repository.set_hurt_at(p["id"], None)
    await repository.set_pokemon_hp_status(p["id"], new_hp, new_status)
    log = [i18n.tr(lang, "pokemon.item_use.used_count", count=count, item=item_display(name)) if count > 1 else i18n.tr(lang, "pokemon.item_use.used", item=item_display(name)) for name, count in uses]
    await _respond(
        ctx, f"{pokedisplay(p)}:\n" + "\n".join(log) + "\n" + i18n.tr(lang, "pokemon.item_use.now_at", new_hp=new_hp, mx=mx)
        + (i18n.tr(lang, "pokemon.item_use.no_status") if not new_status else i18n.tr(lang, "pokemon.item_use.still_status", new_status=new_status)), ephemeral=True
    )


async def setup(bot) -> None:
    pass
