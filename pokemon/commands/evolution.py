from __future__ import annotations

import asyncio
from json import loads

from discord import ButtonStyle, Embed, Interaction, SelectOption
from discord.ui import Button, Select, View

from core import i18n
from core.scheduling import spawn_task

from pokemon.commands import repository
from pokemon.commands.display import TYPE_EMOJI, pokedisplay, pokedisplay_naked, pokemon_display_name, species_emoji
from pokemon.commands.milestones import check_and_notify_milestones
from pokemon.commands.moveset import MoveSlot, move_description_lines, move_display_name, move_summary, roll_initial_moveset
from pokemon.commands.relearn import MoveLearningView, sync_keldeo_form
from pokemon.commands.spawning import pick_ability
from pokemon.commands.stats import pokemon_max_hp, pokemon_stats
from pokemon.commands.team import get_battle_team
from pokemon.commands.transfer import auto_add_to_team
from pokemon.dex.evolution import get_default_repository as get_evolution_repo
from pokemon.dex.form_rules import GENDER_FORM_SPECIES
from pokemon.dex.items_repo import TRADE_EVOLUTION_ITEMS
from pokemon.dex.learnsets_repo import get_default_repository as get_learnsets
from pokemon.dex.species import Species, carry_form_slug, get_default_repository as get_species_repo
from pokemon.dex.sprites import sprite_url
from pokemon.dex.time_slot import time_slot


_MOVE_SEP = " \u17b5 · \u17b5 "
_UNSUPPORTED_LEVEL_CONDITIONS = (
    "location", "needs_rain", "near_special_rock",
    "min_beauty", "min_steps", "min_damage_taken", "min_move_count"
)


_LEVEL_TRIGGERS = ("level-up", "in-battle-level-up")


async def check_item_evolution(pokemon: dict, item_name: str, generation: int | None = None):
    item_slug = item_name.lower().replace(" ", "-")
    for cond in get_evolution_repo().evolutions_from(pokemon["species_id"]):
        if cond.trigger == "use-item" and cond.item == item_slug and cond.allows_form(pokemon.get("form")) and cond.exists_in(generation):
            return cond
    return None


async def check_trade_evolution(pokemon: dict, partner_species_id: int | None = None, generation: int | None = None):
    held_name = pokemon.get("held_item")
    if held_name == "Everstone":
        return None
    held_slug = TRADE_EVOLUTION_ITEMS.get(held_name, {}).get("slug") if held_name else None
    for cond in get_evolution_repo().evolutions_from(pokemon["species_id"]):
        if cond.trigger != "trade" or not cond.allows_form(pokemon.get("form")) or not cond.exists_in(generation):
            continue
        if cond.held_item and cond.held_item != held_slug:
            continue
        if cond.trade_species and partner_species_id != cond.trade_species:
            continue
        return cond
    return None


async def check_level_evolutions(pokemon: dict, generation: int | None = None) -> list:
    if pokemon.get("held_item") == "Everstone":
        return []
    found: dict[int, object] = {}
    species = get_species_repo().get(pokemon["species_id"])
    known = {m["name"] for m in loads(pokemon.get("moves") or "[]")}
    held_slug = (pokemon.get("held_item") or "").lower().replace(" ", "-")
    for cond in get_evolution_repo().evolutions_from(pokemon["species_id"]):
        if cond.trigger not in _LEVEL_TRIGGERS or any(getattr(cond, f) for f in _UNSUPPORTED_LEVEL_CONDITIONS):
            continue
        if not cond.allows_form(pokemon.get("form")) or not cond.exists_in(generation):
            continue
        if cond.min_level and pokemon["level"] < cond.min_level:
            continue
        if cond.min_happiness and (pokemon.get("friendship") or 0) < cond.min_happiness:
            continue
        if cond.time_of_day and (time_slot() == "night") != (cond.time_of_day == "night"):
            continue
        if cond.held_item and cond.held_item != held_slug:
            continue
        if cond.known_move and cond.known_move not in known:
            continue
        if cond.known_move_type and not any(
                (move_summary(mv)["type_name"] or "").lower() == cond.known_move_type.lower() for mv in known):
            continue
        if cond.party_species or cond.party_type:
            party = [m for m in await get_battle_team(pokemon["owner_id"]) if m["id"] != pokemon.get("id")]
            if cond.party_species and not any(m["species_id"] == cond.party_species for m in party):
                continue
            if cond.party_type and not any(
                    cond.party_type.lower() in (t.lower() for t in (
                        get_species_repo().get(m["species_id"]).display_types(m.get("form"))
                        if get_species_repo().get(m["species_id"]) else ()))
                    for m in party):
                continue
        if cond.gender is not None and pokemon.get("gender") != {1: "female", 2: "male"}.get(cond.gender):
            continue
        if cond.relative_physical_stats is not None:
            stats = pokemon_stats(pokemon, species, generation)
            if (stats["atk"] > stats["def"]) - (stats["atk"] < stats["def"]) != cond.relative_physical_stats:
                continue
        found.setdefault(cond.to_id, cond)
    return list(found.values())


async def handle_level_up(bot, pokemon_id: int, old_level: int, new_level: int, log: list[str], generation: int | None = None) -> None:
    p = await repository.get_pokemon(pokemon_id)
    if not p:
        return
    asyncio.create_task(process_level_up(bot, pokemon_id, p["owner_id"], p["species_id"], old_level, new_level, generation))


async def _teach_moves_for_level(bot, pokemon_id: int, owner_id: int, species_id: int, level: int, generation: int | None = None) -> None:
    for mv in get_learnsets().get(species_id, generation).moves_at_exactly(level):
        await _offer_move_learn(bot, pokemon_id, owner_id, mv)


async def process_level_up(bot, pokemon_id: int, owner_id: int, species_id: int, from_level: int, to_level: int, generation: int | None = None) -> None:
    lvl = from_level + 1
    while lvl <= to_level:
        p_now = await repository.get_pokemon(pokemon_id)
        if not p_now or p_now["species_id"] != species_id:
            return
        temp = {**p_now, "level": lvl}
        conds = await check_level_evolutions(temp, generation)
        if conds:
            asyncio.create_task(offer_evolution(bot, temp, conds, resume_level=lvl, resume_to=to_level, generation=generation))
            return
        await _teach_moves_for_level(bot, pokemon_id, owner_id, species_id, lvl, generation)
        lvl += 1


class EvolutionView(View):
    def __init__(
        self, bot, pokemon_id: int, conds: list, *, has_guise_charm: bool = False,
        resume_level: int | None = None, resume_to: int | None = None, lang: str = i18n.DEFAULT_LANGUAGE,
        generation: int | None = None
    ):
        super().__init__(timeout=None)
        self.lang = lang
        self.generation = generation
        self.bot = bot
        self.pokemon_id = pokemon_id
        self.conds = conds
        self.resume_level = resume_level
        self.resume_to = resume_to
        repo = get_species_repo()

        if len(conds) == 1:
            yes_btn = Button(label=i18n.tr(self.lang, "pokemon.evolution.yes"), style=ButtonStyle.green, emoji="✅")
            yes_btn.callback = self._single_yes
            self.add_item(yes_btn)
            if has_guise_charm:
                keep_btn = Button(label=i18n.tr(self.lang, "pokemon.evolution.keep_look"), style=ButtonStyle.blurple, emoji="🪬")
                keep_btn.callback = self._single_keep
                self.add_item(keep_btn)
        else:
            options = [
                SelectOption(
                    label=(repo.get(c.to_id).name if repo.get(c.to_id) else c.to_name)[:25],
                    value=str(c.to_id), emoji=species_emoji(c.to_id, False, None)
                ) for c in conds
            ]
            sel = Select(placeholder=i18n.tr(self.lang, "pokemon.evolution.choose"), options=options)
            sel.callback = self._multi_select
            self.add_item(sel)
            if has_guise_charm:
                sel2 = Select(
                    placeholder=i18n.tr(self.lang, "pokemon.evolution.choose_keep"), options=options
                )
                sel2.callback = self._multi_select_keep
                self.add_item(sel2)

        no_btn = Button(label=i18n.tr(self.lang, "pokemon.evolution.not_now"), style=ButtonStyle.gray, emoji="❌")
        no_btn.callback = self._no
        self.add_item(no_btn)

    async def _resume(self, species_id: int) -> None:
        if self.resume_level is not None and self.resume_to is not None and self.resume_level < self.resume_to:
            p_after = await repository.get_pokemon(self.pokemon_id)
            if p_after:
                asyncio.create_task(process_level_up(
                    self.bot, self.pokemon_id, p_after["owner_id"], species_id,
                    self.resume_level, self.resume_to, self.generation
                ))

    @staticmethod
    def _new_name(species_id: int) -> str:
        sp = get_species_repo().get(species_id)
        return sp.name if sp else "?"

    async def _finish(self, ctx: Interaction, p: dict, to_species_id: int, *, keep_look: bool = False) -> None:
        lang = await i18n.get_user_language(ctx.user.id)
        display = pokemon_display_name(p)
        crumbled = False
        if keep_look and p.get("held_item") == "Guise Charm":
            await repository.set_pokemon_held_and_cosmetic(self.pokemon_id, p["species_id"], p.get("form"))
            crumbled = True
        text = i18n.tr(
            lang, "pokemon.evolution.congratulations",
            display=display,
            emoji=species_emoji(to_species_id, bool(p['shiny']), None),
            new_name=self._new_name(to_species_id)
        )
        if keep_look and not crumbled:
            text = i18n.tr(lang, "pokemon.evolution.charm_gone") + "\n" + text
        if crumbled:
            text = i18n.join_sentences(lang, text, i18n.tr(lang, "pokemon.evolution.charm_crumbled"))
        await evolve_pokemon(self.bot, self.pokemon_id, to_species_id, self.generation)
        await ctx.response.edit_message(content=text, embed=None, view=None)
        await self._resume(to_species_id)
        self.stop()

    async def _single_yes(self, ctx: Interaction):
        await self._finish(ctx, await repository.get_pokemon(self.pokemon_id), self.conds[0].to_id)

    async def _single_keep(self, ctx: Interaction):
        await self._finish(ctx, await repository.get_pokemon(self.pokemon_id), self.conds[0].to_id, keep_look=True)

    async def _multi_select(self, ctx: Interaction):
        await self._finish(ctx, await repository.get_pokemon(self.pokemon_id), int(ctx.data["values"][0]))

    async def _multi_select_keep(self, ctx: Interaction):
        await self._finish(ctx, await repository.get_pokemon(self.pokemon_id), int(ctx.data["values"][0]), keep_look=True)

    async def _no(self, ctx: Interaction):
        lang = await i18n.get_user_language(ctx.user.id)
        await ctx.response.edit_message(content=i18n.tr(lang, "pokemon.evolution.cancelled"), embed=None, view=None)
        if self.resume_level is not None and self.resume_to is not None:
            p = await repository.get_pokemon(self.pokemon_id)
            if p:
                await _teach_moves_for_level(self.bot, self.pokemon_id, p["owner_id"], p["species_id"], self.resume_level, self.generation)
                asyncio.create_task(process_level_up(
                    self.bot, self.pokemon_id, p["owner_id"], p["species_id"],
                    self.resume_level, self.resume_to, self.generation
                ))
        self.stop()


async def offer_evolution(bot, pokemon: dict, conds: list, resume_level: int | None = None,
                          resume_to: int | None = None, generation: int | None = None) -> None:
    owner_id = pokemon["owner_id"]
    lang = await i18n.get_user_language(owner_id)
    try:
        user = bot.get_user(owner_id) or await bot.fetch_user(owner_id)
        name = pokedisplay(pokemon)
        repo = get_species_repo()
        view = EvolutionView(bot, pokemon["id"], conds, has_guise_charm=pokemon.get("held_item") == "Guise Charm",
                             resume_level=resume_level, resume_to=resume_to, lang=lang, generation=generation)
        if len(conds) == 1:
            to_sp = repo.get(conds[0].to_id)
            embed = Embed(
                title=i18n.tr(lang, "pokemon.evolution.trying", name=name),
                description=i18n.tr(lang, "pokemon.evolution.wants_to", name=name, to_sp=to_sp.name if to_sp else conds[0].to_name),
                color=0xF7B71E
            )
            embed.set_thumbnail(url=sprite_url(
                conds[0].to_id, bool(pokemon["shiny"]), form_slug=carry_form_slug(repo.get(pokemon["species_id"]), pokemon.get("form"), to_sp)))
        else:
            options_desc = "\n".join(
                f"• **{species_emoji(c.to_id, pokemon['shiny'], carry_form_slug(repo.get(pokemon['species_id']), pokemon.get('form'), repo.get(c.to_id)))} {repo.get(c.to_id).name if repo.get(c.to_id) else c.to_name}**"
                for c in conds)
            embed = Embed(
                title=i18n.tr(lang, "pokemon.evolution.trying", name=name),
                description=(i18n.tr(lang, "pokemon.evolution.multiple", name=name, options_desc=options_desc)),
                color=0xF7B71E
            )
        await user.send(embed=embed, view=view)
    except Exception:
        pass


async def maybe_trigger_trade_evolution(
    bot, pokemon_id: int, partner_species_id: int | None = None, generation: int | None = None
) -> None:
    p = await repository.get_pokemon(pokemon_id)
    if not p:
        return
    cond = await check_trade_evolution(p, partner_species_id, generation)
    if not cond:
        return

    async def _do_evolve():
        lang = await i18n.get_user_language(p["owner_id"])
        old_name = pokedisplay(p)
        if cond.held_item:
            await repository.set_held_item(pokemon_id, None)
        await evolve_pokemon(bot, pokemon_id, cond.to_id, generation)
        new_sp = get_species_repo().get(cond.to_id)
        new_name = new_sp.name if new_sp else cond.to_name
        try:
            user = bot.get_user(p["owner_id"]) or await bot.fetch_user(p["owner_id"])
            await user.send(i18n.tr(lang, "pokemon.evolution.traded", old_name=old_name, new_name=new_name))
        except Exception:
            pass

    spawn_task(_do_evolve())


async def _offer_move_learn(bot, pokemon_id: int, owner_id: int, move_name: str) -> bool:
    p = await repository.get_pokemon(pokemon_id)
    if not p or p["owner_id"] != owner_id:
        return False

    lang = await i18n.get_user_language(owner_id)
    summary = move_summary(move_name)
    moves = loads(p.get("moves") or "[]")
    if any(m["name"] == move_name for m in moves):
        return False

    if len(moves) < 4:
        moves.append({"name": move_name, "pp": summary["pp"], "max_pp": summary["pp"]})
        await repository.set_pokemon_moves(pokemon_id, moves)
        await sync_keldeo_form(pokemon_id)
        try:
            user = bot.get_user(owner_id) or await bot.fetch_user(owner_id)
            await user.send(i18n.tr(
                lang, "pokemon.evolution.learned",
                pokemon=pokedisplay(p),
                display_name=summary['display_name'],
                type_emoji=TYPE_EMOJI.get(summary['type_name'], '❔'),
                type_name=summary['type_name'],
                move_sep=_MOVE_SEP,
                category=summary['category'].title(),
                base_power=summary['base_power'] or '—'
            ))
        except Exception:
            pass
        return True

    try:
        user = bot.get_user(owner_id) or await bot.fetch_user(owner_id)
        name = pokedisplay_naked(p)
        view = MoveLearningView(pokemon_id, name, moves, move_name, summary, require_max_pp=False, lang=lang)
        embed = Embed(
            title=i18n.tr(lang, "pokemon.evolution.wants_to_learn", name=name, display_name=summary['display_name']),
            description=(
                f"**{summary['display_name']}** — {TYPE_EMOJI.get(summary['type_name'], '❔')} {summary['type_name']}"
                f"{_MOVE_SEP}{summary['category'].title()}{_MOVE_SEP}{summary['base_power'] or '—'} BP"
                f"{_MOVE_SEP}{summary['pp']} PP\n"
                + "".join(f"{line}\n" for line in move_description_lines(move_name, lang))
                + "\n" + i18n.tr(lang, "pokemon.evolution.four_moves", name=name) + "\n"
                + "\n".join(f"`{i + 1}.` {move_display_name(m['name'])} ({m['pp']}/{m['max_pp']} PP)"
                            for i, m in enumerate(moves))
            ),
            color=0xF52754
        )
        await user.send(embed=embed, view=view)
        await view.wait()
        return view.learned
    except Exception:
        pass
    return False


async def try_spawn_shedinja(bot, nincada_before: dict) -> None:
    owner_id = nincada_before["owner_id"]
    if not get_species_repo().get(292):
        return
    if await repository.get_item_qty(owner_id, "Poké Ball") <= 0:
        return
    if len(await repository.get_team_slots(owner_id)) >= 6:
        return

    if not await repository.consume_item(owner_id, "Poké Ball", 1):
        return

    ivs = repository.parse_ivs(nincada_before["ivs"])
    moves = loads(nincada_before.get("moves") or "[]")
    initial_moves = None
    if moves:
        initial_moves = [MoveSlot(**m) for m in moves]
    shiny = bool(nincada_before["shiny"])
    pid = await repository.add_pokemon(
        owner_id, 292, nincada_before["level"], ivs, nincada_before.get("nature") or "Hardy",
        shiny=shiny, caught_guild_id=nincada_before.get("caught_guild_id"), ball_type="Poké Ball",
        initial_moves=initial_moves, ability="wonder-guard", gender="genderless"
    )
    await repository.set_pokemon_original_trainer(pid, nincada_before.get("original_trainer_id", owner_id))

    await auto_add_to_team(owner_id, pid)

    dex = await repository.get_pokedex_seen(owner_id)
    if 292 not in dex:
        dex.add(292)
        await repository.set_pokedex_seen(owner_id, dex)
        await check_and_notify_milestones(bot, owner_id, dex)

    lang = await i18n.get_user_language(owner_id)
    try:
        user = bot.get_user(owner_id) or await bot.fetch_user(owner_id)
        await user.send(
            i18n.tr(lang, "pokemon.evolution.shedinja", emoji=species_emoji(290, shiny), emoji2=species_emoji(292, shiny))
        )
    except Exception:
        pass


_REGION_TOKENS = ("alola", "galar", "hisui", "paldea")


def evolved_form(old_form: str | None, new_species: Species, old_species: Species | None = None) -> str | None:
    if not old_form:
        return None
    if new_species.form(old_form) is not None:
        return old_form
    if (carried := carry_form_slug(old_species, old_form, new_species)) is not None:
        return carried
    tokens = set(old_form.split("-"))
    for region in _REGION_TOKENS:
        if region in tokens:
            match = next((f.slug for f in getattr(new_species, "forms", ()) if region in f.slug.split("-") and not f.is_mega), None)
            if match:
                return match
    return None


def _evolved_ability(current: str | None, old_sp: Species | None, new_sp: Species, generation: int | None) -> str:
    repo = get_species_repo()
    if generation is not None and generation <= 2:
        if not current:
            return ""
        generation = None
    views = [generation, None] if generation is not None else [None]
    for view in views:
        old = (repo.for_generation(old_sp.id, view) or old_sp) if old_sp else None
        new = repo.for_generation(new_sp.id, view) or new_sp
        old_abilities = old.abilities if old else ()
        entry = next((a for a in old_abilities if a.name == current), None)
        same_slot = [a for a in new.abilities if entry and a.is_hidden == entry.is_hidden]
        if same_slot:
            old_same = [a for a in old_abilities if a.is_hidden == entry.is_hidden]
            return same_slot[min(old_same.index(entry), len(same_slot) - 1)].name
    return pick_ability(new_sp, generation=generation)


async def evolve_pokemon(bot, pokemon_id: int, to_species_id: int, generation: int | None = None) -> None:
    species_repo = get_species_repo()
    new_sp: Species | None = species_repo.get(to_species_id)
    if not new_sp:
        return
    p = await repository.get_pokemon(pokemon_id)
    if not p:
        return
    old_sp = species_repo.get(p["species_id"])

    old_max = pokemon_max_hp(p, old_sp, generation) if old_sp else p.get("current_hp") or 1
    new_max = pokemon_max_hp({**p, "species_id": to_species_id}, new_sp, generation)
    hp_gain = max(0, new_max - old_max)
    cur_hp = p.get("current_hp")
    new_hp = (cur_hp + hp_gain) if (cur_hp is not None and not p.get("fainted_at") and cur_hp > 0) else cur_hp

    new_ability = _evolved_ability(p.get("ability"), old_sp, new_sp, generation)

    existing = loads(p.get("moves") or "[]")
    if existing:
        new_moves = existing
    else:
        new_moves = [
            { "name": m.name, "pp": m.pp, "max_pp": m.max_pp }
            for m in roll_initial_moveset(to_species_id, p["level"], generation)
        ]
    new_form = evolved_form(p.get("form"), new_sp, old_sp)
    if to_species_id in GENDER_FORM_SPECIES:
        new_form = GENDER_FORM_SPECIES[to_species_id].get(p.get("gender"), new_form)
    await repository.evolve_pokemon_row(pokemon_id, to_species_id, new_moves, new_hp, new_ability, form=new_form)

    known = {m["name"] for m in new_moves}
    learnset = get_learnsets().get(to_species_id, generation)
    new_move_names = [
        mv for mv in learnset.moves_at_or_below(p["level"]) if mv not in known
    ] + [mv for mv in learnset.moves_at_exactly(0) if mv not in known]

    if new_move_names:
        async def _teach_evolution_moves(names: list[str]):
            for mv_name in names:
                await _offer_move_learn(bot, pokemon_id, p["owner_id"], mv_name)

        spawn_task(_teach_evolution_moves(new_move_names))

    owner_id = p["owner_id"]
    dex = await repository.get_pokedex_seen(owner_id)
    if to_species_id not in dex:
        dex.add(to_species_id)
        await repository.set_pokedex_seen(owner_id, dex)
        await check_and_notify_milestones(bot, owner_id, dex)

    if p["species_id"] == 290 and to_species_id == 291:
        spawn_task(try_spawn_shedinja(bot, p))
