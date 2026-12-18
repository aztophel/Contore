from __future__ import annotations

import asyncio
import time
from datetime import datetime, timedelta
from json import loads
from random import choice, randint, random, sample

from discord import AllowedMentions, Embed, Interaction, app_commands
from discord.ext import tasks

from core import i18n
from core.views import Yes

from pokemon.commands import repository
from pokemon.commands.collection import notify_breed_ready
from pokemon.commands.display import HOLDING_ITEM, pokedisplay, species_emoji
from pokemon.commands.groups import pokemon_group
from pokemon.commands.milestones import check_and_notify_milestones
from pokemon.commands.moveset import MoveSlot, move_pp
from pokemon.commands.resolve import PokemonPickView, find_pokemon_by_query, resolve_owned_pokemon, respond
from pokemon.commands.spawning import pick_ability, roll_gender, roll_ivs
from pokemon.dex.items_repo import POWER_ITEM_IV_STAT, UNINHERITABLE_BALLS, find_item
from pokemon.dex.learnsets_repo import get_default_repository as get_learnsets
from pokemon.dex.natures import NATURES
from pokemon.dex.species import Species, get_default_repository as get_species_repo
from pokemon.dex.stat_keys import STAT_KEYS
from pokemon.ui.battle_registry import ACTIVE_BATTLES

BREED_COOLDOWN_SECONDS = 21600
BREED_COST_BY_RARITY: dict[str, int] = {
    "common": 500, "uncommon": 1000, "rare": 3000, "epic": 5000, "legendary": 10000, "mythical": 10000
}
DIFFERENT_OT_DISCOUNT = 0.25

_INHERITABLE_FORM_LINES: dict[int, set[int]] = {
    201: { 201},
    422: { 422, 423 }, 423: { 422, 423 },
    412: { 412, 413 }, 413: { 412, 413 },
    550: { 550 },
    669: { 669, 670, 671 }, 670: { 669, 670, 671 }, 671: { 669, 670, 671 },
    710: { 710, 711 }, 711: { 710, 711 },
    585: { 585, 586 }, 586: { 585, 586 }
}
_GENDER_COUNTERPART_PAIRS: dict[int, tuple[int, int]] = {
    29: (29, 32), 30: (29, 32), 31: (29, 32),
    32: (29, 32), 33: (29, 32), 34: (29, 32),
    313: (313, 314), 314: (313, 314)
}
_INCENSE_BABY_OVERRIDE: dict[int, tuple[str, int]] = {
    298: ("Sea Incense", 183), 360: ("Lax Incense", 202), 406: ("Rose Incense", 315),
    433: ("Pure Incense", 358), 438: ("Rock Incense", 185), 439: ("Odd Incense", 122),
    440: ("Luck Incense", 113), 458: ("Wave Incense", 226), 446: ("Full Incense", 143)
}
_MANAPHY_PHIONE_IDS: frozenset[int] = frozenset({489, 490})

_breed_notify_tasks: dict[int, asyncio.Task] = {}


def _species_for(p: dict) -> Species | None:
    return get_species_repo().get(p["species_id"])


def _is_ditto(p: dict) -> bool:
    sp = _species_for(p)
    return bool(sp and "ditto" in sp.egg_groups)


def find_base_species_id(species_id: int) -> int:
    species_repo = get_species_repo()
    current = species_id
    seen: set[int] = set()
    while current not in seen:
        seen.add(current)
        sp = species_repo.get(current)
        if not sp or sp.prevo is None:
            return current
        current = sp.prevo
    return current


def breeding_mother(mine: dict, partner: dict) -> dict | None:
    ditto_mine, ditto_partner = _is_ditto(mine), _is_ditto(partner)
    if ditto_mine and ditto_partner:
        return None
    if ditto_mine:
        return partner
    if ditto_partner:
        return mine
    if mine.get("gender") == "female":
        return mine
    if partner.get("gender") == "female":
        return partner
    return None


def can_breed(species_a: Species, species_b: Species, gender_a: str = "genderless", gender_b: str = "genderless", lang: str = i18n.DEFAULT_LANGUAGE, generation: int | None = None) -> tuple[bool, str]:
    species_repo = get_species_repo()
    species_a = species_repo.for_generation(species_a.id, generation) or species_a
    species_b = species_repo.for_generation(species_b.id, generation) or species_b
    a_grps, b_grps = set(species_a.egg_groups), set(species_b.egg_groups)
    if (species_a.id in _MANAPHY_PHIONE_IDS and "ditto" in b_grps) or \
       (species_b.id in _MANAPHY_PHIONE_IDS and "ditto" in a_grps):
        return True, ""
    if "no-eggs" in a_grps or "no-eggs" in b_grps:
        return False, i18n.tr(lang, "pokemon.breeding.undiscovered")
    is_ditto_a, is_ditto_b = "ditto" in a_grps, "ditto" in b_grps
    if is_ditto_a or is_ditto_b:
        return True, ""
    if not (a_grps & b_grps):
        return False, i18n.tr(lang, "pokemon.breeding.no_shared_group")
    if gender_a == "genderless" or gender_b == "genderless":
        return False, i18n.tr(lang, "pokemon.breeding.need_gender")
    if gender_a == gender_b:
        return False, i18n.tr(lang, "pokemon.breeding.same_gender")
    return True, ""


def determine_egg_species(mine: dict, partner: dict) -> int:
    if mine["species_id"] in _MANAPHY_PHIONE_IDS or partner["species_id"] in _MANAPHY_PHIONE_IDS:
        if _is_ditto(mine) or _is_ditto(partner):
            return 489 # Phione

    for parent in (mine, partner):
        base = find_base_species_id(parent["species_id"])
        pair = _GENDER_COUNTERPART_PAIRS.get(base) or _GENDER_COUNTERPART_PAIRS.get(parent["species_id"])
        if pair is not None:
            return choice(pair)

    mother = breeding_mother(mine, partner)
    base_id = find_base_species_id(mother["species_id"] if mother else mine["species_id"])

    incense_data = _INCENSE_BABY_OVERRIDE.get(base_id)
    if incense_data is not None:
        required, fallback = incense_data
        if mine.get("held_item") == required or partner.get("held_item") == required:
            return base_id
        return fallback

    return base_id


def egg_ball_type(mine: dict, partner: dict) -> str:
    def _clean(ball: str | None) -> str:
        ball = ball or "Poké Ball"
        return ball if ball not in UNINHERITABLE_BALLS else "Poké Ball"

    ditto_mine, ditto_partner = _is_ditto(mine), _is_ditto(partner)
    if ditto_mine and ditto_partner:
        return "Poké Ball"
    if ditto_mine:
        return _clean(partner.get("ball_type"))
    if ditto_partner:
        return _clean(mine.get("ball_type"))

    if mine["species_id"] == partner["species_id"]:
        return _clean(choice((mine, partner)).get("ball_type"))
    if mine.get("gender") == "female":
        return _clean(mine.get("ball_type"))
    if partner.get("gender") == "female":
        return _clean(partner.get("ball_type"))
    return "Poké Ball"


def inherit_egg_nature(mine: dict, partner: dict) -> str:
    mother = breeding_mother(mine, partner)
    father = partner if (mother is not None and mother is mine) else mine

    mother_holds = bool(mother and mother.get("held_item") == "Everstone" and mother.get("nature"))
    father_holds = bool(father and father.get("held_item") == "Everstone" and father.get("nature"))
    if mother_holds and father_holds:
        return choice((mother["nature"], father["nature"]))
    if mother_holds:
        return mother["nature"]
    if father_holds:
        return father["nature"]
    return choice(NATURES)


def inherit_egg_ability(mine: dict, partner: dict, child_species: Species, generation: int | None = None) -> str:
    child_species = get_species_repo().for_generation(child_species.id, generation) or child_species
    ditto_mine, ditto_partner = _is_ditto(mine), _is_ditto(partner)
    if ditto_mine and ditto_partner:
        return pick_ability(child_species)

    if ditto_mine:
        ability_parent, ability_parent_sp = partner, _species_for(partner)
    elif ditto_partner:
        ability_parent, ability_parent_sp = mine, _species_for(mine)
    elif mine.get("gender") == "female":
        ability_parent, ability_parent_sp = mine, _species_for(mine)
    elif partner.get("gender") == "female":
        ability_parent, ability_parent_sp = partner, _species_for(partner)
    else:
        return pick_ability(child_species)

    if not ability_parent_sp:
        return pick_ability(child_species)
    parent_entry = next((a for a in ability_parent_sp.abilities if a.name == ability_parent.get("ability")), None)
    if parent_entry is None:
        return pick_ability(child_species)

    child_abilities = child_species.abilities
    if parent_entry.is_hidden:
        if random() < 0.60:
            hidden_pool = [a.name for a in child_abilities if a.is_hidden]
            if hidden_pool:
                return choice(hidden_pool)
        return pick_ability(child_species)

    if random() < 0.80:
        child_non_hidden = [a.name for a in child_abilities if not a.is_hidden]
        if parent_entry.name in child_non_hidden:
            return parent_entry.name
        parent_non_hidden = [a.name for a in ability_parent_sp.abilities if not a.is_hidden]
        try:
            idx = parent_non_hidden.index(parent_entry.name)
            if child_non_hidden:
                return child_non_hidden[min(idx, len(child_non_hidden) - 1)]
        except ValueError:
            pass

    return pick_ability(child_species)


def inherit_egg_ivs(mine: dict, partner: dict) -> dict[str, int]:
    ivs_a = repository.parse_ivs(mine.get("ivs"))
    ivs_b = repository.parse_ivs(partner.get("ivs"))
    num_slots = 5 if "Destiny Knot" in (mine.get("held_item"), partner.get("held_item")) else 3

    child_ivs = roll_ivs()
    guaranteed: dict[str, int] = {}
    for parent, parent_ivs in ((mine, ivs_a), (partner, ivs_b)):
        stat = POWER_ITEM_IV_STAT.get(parent.get("held_item"))
        if stat and stat not in guaranteed:
            guaranteed[stat] = parent_ivs[stat]
    child_ivs.update(guaranteed)

    remaining_slots = max(0, num_slots - len(guaranteed))
    remaining_stats = [s for s in STAT_KEYS if s not in guaranteed]
    for stat in sample(remaining_stats, min(remaining_slots, len(remaining_stats))):
        child_ivs[stat] = choice((ivs_a, ivs_b))[stat]
    return child_ivs


def inherit_egg_form(mine: dict, partner: dict, child_species_id: int) -> str | None:
    family = _INHERITABLE_FORM_LINES.get(child_species_id)
    if not family:
        return None

    for parent in (mine, partner):
        if parent.get("held_item") == "Everstone" and parent["species_id"] in family and parent.get("form"):
            return parent["form"]

    mother = breeding_mother(mine, partner)
    if mother and mother["species_id"] in family and mother.get("form"):
        return mother["form"]

    for parent in (mine, partner):
        if parent["species_id"] in family and parent.get("form"):
            return parent["form"]
    return None


def inherit_egg_moves(mine: dict, partner: dict, child_species: Species) -> list[dict]:
    learnset = get_learnsets().get(child_species.id)
    base_moves = learnset.moves_at_exactly(1) or learnset.moves_at_or_below(1)
    if not base_moves:
        base_moves = ["tackle"]
    base_moves = list(dict.fromkeys(base_moves))[-4:]

    egg_move_pool = set(learnset.egg_moves)
    inherited: list[str] = []
    for parent in (mine, partner):
        if _is_ditto(parent):
            continue
        for m in loads(parent.get("moves") or "[]"):
            if m["name"] in egg_move_pool and m["name"] not in inherited:
                inherited.append(m["name"])

    final = list(base_moves)
    for mv in inherited:
        if mv in final:
            continue
        if len(final) < 4:
            final.append(mv)
        else:
            final.pop(0)
            final.append(mv)

    return [{"name": name, "pp": move_pp(name), "max_pp": move_pp(name)} for name in final[-4:]]


def egg_hatch_hours(species_id: int, generation: int | None = None) -> int:
    sp = get_species_repo().for_generation(species_id, generation)
    cycles = sp.hatch_counter if sp else 20
    return max(2, round(cycles * 0.6))


def different_original_trainers(mine: dict, partner: dict) -> bool:
    return mine["original_trainer_id"] != partner["original_trainer_id"]


def breed_cost_for_species(species_id: int, *, different_ot: bool = False) -> int:
    sp = get_species_repo().get(species_id)
    rarity = sp.rarity if sp else "common"
    cost = BREED_COST_BY_RARITY.get(rarity, BREED_COST_BY_RARITY["common"])
    return round(cost * (1 - DIFFERENT_OT_DISCOUNT)) if different_ot else cost


def _with_held_item(p: dict) -> str:
    shown = pokedisplay(p)
    if p.get("held_item"):
        return f"{shown} {HOLDING_ITEM}"
    return shown


def _schedule_breed_notification(bot, owner_id: int, pokemon_id: int, ready_at_ts: float) -> None:
    old = _breed_notify_tasks.get(pokemon_id)
    if old and not old.done():
        old.cancel()
    delay = max(0.0, ready_at_ts - time.time())
    _breed_notify_tasks[pokemon_id] = asyncio.create_task(notify_breed_ready(bot, owner_id, pokemon_id, delay))


@pokemon_group.command(name="breed", description="Breed two compatible Pokémon (yours, or yours + a partner's)")
@app_commands.describe(
    your_pokemon="Pokémon ID, nickname, or species name",
    partner_pokemon="Your Pokémon (ID/nickname/species), or another trainer's Pokémon ID"
)
async def pokemon_breed(ctx: Interaction, your_pokemon: str, partner_pokemon: str):
    lang = await i18n.get_user_language(ctx.user.id)
    if ctx.user.id in ACTIVE_BATTLES:
        await ctx.response.send_message(i18n.tr(lang, "pokemon.breeding.in_battle"), ephemeral=True)
        return

    partner_pokemon = partner_pokemon.strip()
    partner = None
    if partner_pokemon.isdigit():
        partner = await repository.get_pokemon(int(partner_pokemon))
        if not partner:
            await ctx.response.send_message(i18n.tr(lang, "pokemon.breeding.partner_missing"), ephemeral=True)
            return
        if await repository.pokemon_is_gts_listed(partner["id"]):
            await ctx.response.send_message(i18n.tr(lang, "pokemon.breeding.on_gts"), ephemeral=True)
            return
    else:
        matches = await find_pokemon_by_query(ctx.user.id, partner_pokemon)
        if not matches:
            await ctx.response.send_message(
                i18n.tr(lang, "pokemon.breeding.no_partner_match", partner_pokemon=partner_pokemon), ephemeral=True
            )
            return
        if len(matches) == 1:
            partner = matches[0]
        else:
            view = PokemonPickView(ctx.user.id, matches, lang)
            await respond(
                ctx, i18n.tr(lang, "pokemon.breeding.many_matches", count=len(matches), partner_pokemon=partner_pokemon), view=view, ephemeral=True
            )
            await view.wait()
            partner = view.chosen
    if not partner:
        return

    mine = await resolve_owned_pokemon(ctx, your_pokemon)
    if not mine or mine["owner_id"] != ctx.user.id:
        await respond(ctx, i18n.tr(lang, "pokemon.breeding.no_match", your_pokemon=your_pokemon), ephemeral=True)
        return

    now = time.time()
    for parent, label in ((mine, i18n.tr(lang, "pokemon.breeding.your_pokemon")), (partner, i18n.tr(lang, "pokemon.breeding.that_pokemon"))):
        ready_at = await repository.get_breed_cooldown(parent["id"])
        if ready_at and ready_at > now:
            await respond(ctx, i18n.tr(lang, "pokemon.breeding.needs_rest", label=label, timestamp=int(ready_at)), ephemeral=True)
            return

    cross_trainer = partner["owner_id"] != ctx.user.id
    generation = await repository.guild_generation(ctx.guild_id)
    species_repo = get_species_repo()
    sp_a, sp_b = species_repo.get(mine["species_id"]), species_repo.get(partner["species_id"])
    if not sp_a or not sp_b:
        await respond(ctx, i18n.tr(lang, "pokemon.breeding.unknown_species"), ephemeral=True)
        return
    ok, reason = can_breed(sp_a, sp_b, mine.get("gender", "genderless"), partner.get("gender", "genderless"), lang, generation)
    if not ok:
        await respond(ctx, reason, ephemeral=True)
        return
    if mine["fainted_at"]:
        await respond(ctx, i18n.tr(lang, "pokemon.breeding.yours_fainted"), ephemeral=True)
        return
    if partner["fainted_at"]:
        await respond(ctx, i18n.tr(lang, "pokemon.breeding.theirs_fainted"), ephemeral=True)
        return

    predicted_child = determine_egg_species(mine, partner)
    different_ot = different_original_trainers(mine, partner)
    predicted_cost = breed_cost_for_species(predicted_child, different_ot=different_ot)
    public = await i18n.get_public_language(ctx.guild_id, ctx.user.id)
    discount_note = i18n.sentence_separator(lang) + i18n.tr(lang, "pokemon.breeding.ot_discount", discount=DIFFERENT_OT_DISCOUNT) if different_ot else ""
    public_discount_note = i18n.sentence_separator(public) + i18n.tr(public, "pokemon.breeding.ot_discount", discount=DIFFERENT_OT_DISCOUNT) if different_ot else ""
    predicted_sp = species_repo.get(predicted_child)

    balance = await repository.get_pokedollars(ctx.user.id)
    if balance < predicted_cost:
        await respond(
            ctx, i18n.tr(
            lang, "pokemon.breeding.too_poor",
            predicted_sp=predicted_sp.name if predicted_sp else '?',
            predicted_cost=predicted_cost,
            balance=balance), ephemeral=True
        )
        return

    async def make_egg(owner_id: int, my_id: int, their_id: int) -> tuple[int, int] | None:
        mine2 = await repository.get_pokemon(my_id)
        partner2 = await repository.get_pokemon(their_id)
        if not mine2 or not partner2:
            return None
        child = determine_egg_species(mine2, partner2)
        cost = breed_cost_for_species(child, different_ot=different_original_trainers(mine2, partner2))
        if not await repository.spend_pokedollars(ctx.user.id, cost):
            return None

        breed_ready_at1 = time.time() + (BREED_COOLDOWN_SECONDS * 0.75 if mine2.get("nature") == "Naughty" else 1.0)
        breed_ready_at2 = time.time() + (BREED_COOLDOWN_SECONDS * 0.75 if partner2.get("nature") == "Naughty" else 1.0)
        await repository.set_breed_cooldown(mine2["id"], breed_ready_at1)
        await repository.set_breed_cooldown(partner2["id"], breed_ready_at2)
        _schedule_breed_notification(ctx.client, mine2["owner_id"], mine2["id"], breed_ready_at1)
        _schedule_breed_notification(ctx.client, partner2["owner_id"], partner2["id"], breed_ready_at2)

        child_sp = species_repo.get(child)
        ball_type = egg_ball_type(mine2, partner2)
        child_ivs = inherit_egg_ivs(mine2, partner2)
        child_form = inherit_egg_form(mine2, partner2, child)
        child_moves = inherit_egg_moves(mine2, partner2, child_sp) if child_sp else []
        child_nature = inherit_egg_nature(mine2, partner2)
        child_ability = inherit_egg_ability(mine2, partner2, child_sp, generation) if child_sp else ""
        hatch_hours = egg_hatch_hours(child, generation)
        now2 = datetime.now()
        await repository.add_egg(
            owner_id, mine2["id"], partner2["id"], child, child_ivs, child_form, child_moves,
            now2.isoformat(), (now2 + timedelta(hours=hatch_hours)).isoformat(), ball_type, child_nature,
            child_ability, ctx.guild_id
        )
        return hatch_hours, cost

    if not cross_trainer:
        yes = Yes(
            lang=lang,
            users=[ctx.user.id],
            confirm={"embed": Embed(description=i18n.tr(lang, "pokemon.breeding.accepted"), colour=0xFFD500)},
            deny={"embed": Embed(description=i18n.tr(lang, "pokemon.breeding.cancelled"), colour=0xFF0000)}
        )
        await respond(
            ctx, i18n.tr(
            lang, "pokemon.breeding.confirm",
            pokemon=_with_held_item(mine),
            pokemon2=_with_held_item(partner),
            predicted_cost=predicted_cost,
            discount_note=discount_note,
            emoji=species_emoji(predicted_child),
            predicted_sp=predicted_sp.name if predicted_sp else '?'), view=yes, ephemeral=True
        )
        await yes.wait()
        if not yes.value:
            return
        result = await make_egg(ctx.user.id, mine["id"], partner["id"])
        if result is None:
            await respond(ctx, i18n.tr(lang, "pokemon.breeding.cant_afford_now", predicted_cost=predicted_cost), ephemeral=True)
            return
        hatch_hours, cost = result
        await respond(ctx, i18n.tr(lang, "pokemon.breeding.paid", cost=cost, hatch_hours=hatch_hours), ephemeral=True)
        return

    yes = Yes(
        lang=public,
        users=[partner["owner_id"]],
        confirm={"embed": Embed(description=i18n.tr(public, "pokemon.breeding.accepted"), colour=0xFFD500)},
        deny={"embed": Embed(description=i18n.tr(public, "pokemon.breeding.declined"), colour=0xFF0000)}
    )
    await respond(
        ctx, i18n.tr(
            public, "pokemon.breeding.request",
            owner_id=partner['owner_id'],
            requester=ctx.user.mention,
            pokemon=_with_held_item(mine),
            pokemon2=_with_held_item(partner),
            predicted_cost=predicted_cost,
            discount_note=public_discount_note
        ),
        view=yes, allowed_mentions=AllowedMentions(users=True)
    )
    await yes.wait()
    if not yes.value:
        return

    result = await make_egg(ctx.user.id, mine["id"], partner["id"])
    if result is None:
        await respond(
            ctx, i18n.tr(public, "pokemon.breeding.no_longer_possible")
        )
        return
    hatch_hours, cost = result
    await respond(
        ctx, i18n.tr(public, "pokemon.breeding.conceived", cost=cost, hatch_hours=hatch_hours),
        allowed_mentions=AllowedMentions.none()
    )


async def hatch_due_eggs(bot) -> None:
    species_repo = get_species_repo()
    for egg in await repository.get_due_eggs(datetime.now().isoformat()):
        sp = species_repo.get(egg["species_id"])
        if not sp:
            continue
        stored_moves = loads(egg["moves"]) if egg["moves"] else []
        shiny = randint(1, 4096) == 1

        initial_moves = [MoveSlot(**m) for m in stored_moves] if stored_moves else None
        await repository.add_pokemon(
            egg["owner_id"], egg["species_id"], 1, loads(egg["ivs"]),
            egg.get("nature") or choice(NATURES),
            shiny=shiny, caught_guild_id=None, ball_type=egg["ball_type"],
            initial_moves=initial_moves, ability=egg.get("ability") or pick_ability(sp),
            gender=roll_gender(sp), form=egg.get("form"), friendship=sp.base_friendship
        )
        await repository.delete_egg(egg["id"])

        dex = await repository.get_pokedex_seen(egg["owner_id"])
        if egg["species_id"] not in dex:
            dex.add(egg["species_id"])
            await repository.set_pokedex_seen(egg["owner_id"], dex)
            await check_and_notify_milestones(bot, egg["owner_id"], dex)


def start_egg_hatch_loop(bot) -> None:
    @tasks.loop(minutes=15)
    async def _loop():
        await hatch_due_eggs(bot)

    @_loop.before_loop
    async def _wait_ready():
        await bot.wait_until_ready()

    _loop.start()


async def setup(bot) -> None:
    pass
