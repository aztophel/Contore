from __future__ import annotations

import asyncio
from datetime import datetime
from functools import lru_cache
from re import sub, split

from discord import AllowedMentions, Embed, Interaction, PartialEmoji, User, app_commands
from discord.app_commands import Choice
from discord.utils import MISSING

from core import i18n
from core.choices import ChoiceSet
from core.imaging import generate_generic_leaderboard_card
from core.text import cmd_mention
from core.views import SimplePageView, Yes

from pokemon.commands import repository, transfer
from pokemon.commands.dex_search import resolve_species, species_autocomplete
from pokemon.commands.display import FAINTED, HOLDING_ITEM, gender_str, item_display, pokedisplay, pokedisplay_naked, pokemoji, pokemon_display_name
from pokemon.commands.evolution import maybe_trigger_trade_evolution
from pokemon.commands.groups import pokemon_group, profile_group
from pokemon.commands.milestones import check_and_notify_milestones
from pokemon.commands.resolve import resolve_owned_pokemon, respond
from pokemon.commands.choice_sets import GENDER, NATURE
from pokemon.commands.stats import iv_avg_percent
from pokemon.dex.items_repo import MEGA_STONES, POKEBALL_EMOJI
from pokemon.dex.type_chart import TYPE_ORDER
from pokemon.dex.species import EGG_GROUP_NAMES, Species, egg_group_names, get_default_repository as get_species_repo
from pokemon.ui.battle_registry import ACTIVE_BATTLES

COLLECTION_COLOR = 0xF52754

RARITIES = ("Common", "Uncommon", "Rare", "Epic", "Legendary", "Mythical")

_EGG_GROUP_ALIASES = { "field": "ground", "grass": "plant", "humanlike": "humanshape", "amorphous": "indeterminate", "undiscovered": "no-eggs", "noeggs": "no-eggs" }


def _norm(text: str) -> str:
    return sub(r"[^a-z0-9]", "", text.lower())


def _split(text: str) -> list[str]:
    return [part.strip() for part in split(r"[,/&+]", text) if part.strip()]


def _egg_group_key(name: str) -> str | None:
    n = _norm(name)
    n = _EGG_GROUP_ALIASES.get(n, n)
    return next((k for k in EGG_GROUP_NAMES if _norm(k) == n), None)


def _types_of(pokemon: dict, species: Species) -> tuple[str, ...]:
    form = species.form(pokemon["form"]) if pokemon.get("form") else None
    return tuple(form.types) if form else species.types


@lru_cache(maxsize=1)
def _all_ability_names() -> list[str]:
    return sorted({slot.name for sp in get_species_repo().all() for slot in sp.abilities})


def apply_filters(
    pokemon: list[dict], *, generation: int | None, types: str | None, ability: str | None,
    egg_groups: str | None, rarity: str | None, server_generation: int | None = None,
    lang: str = i18n.DEFAULT_LANGUAGE
) -> tuple[list[dict], str | None]:
    wanted_types: list[str] = []
    if types:
        for part in _split(types):
            match = next((t for t in TYPE_ORDER if t.lower() == part.lower()), None)
            if match is None:
                return [], i18n.tr(lang, "pokemon.collection.not_a_type", part=part)
            wanted_types.append(match)
        if len(wanted_types) > 2:
            return [], i18n.tr(lang, "pokemon.collection.two_types")

    wanted_groups: list[str] = []
    if egg_groups:
        for part in _split(egg_groups):
            key = _egg_group_key(part)
            if key is None:
                return [], i18n.tr(lang, "pokemon.collection.not_egg_group", part=part, groups=', '.join(egg_group_names(server_generation)))
            wanted_groups.append(key)
        if len(wanted_groups) > 2:
            return [], i18n.tr(lang, "pokemon.collection.two_egg_groups")

    wanted_rarity = None
    if rarity:
        wanted_rarity = next((r for r in RARITIES if r.lower() == rarity.strip().lower()), None)
        if wanted_rarity is None:
            return [], i18n.tr(lang, "pokemon.collection.not_a_rarity", rarity=rarity, rarities=', '.join(RARITIES))

    wanted_ability = _norm(ability) if ability else None
    if wanted_ability and not any(_norm(a) == wanted_ability for a in _all_ability_names()):
        return [], i18n.tr(lang, "pokemon.collection.unknown_ability", ability=ability)

    repo = get_species_repo()
    matches = []
    for p in pokemon:
        sp = repo.get(p["species_id"])
        if sp is None:
            continue
        if generation is not None and sp.generation_introduced != generation:
            continue
        if wanted_types and not all(t in _types_of(p, sp) for t in wanted_types):
            continue
        if wanted_ability and _norm(p.get("ability") or "") != wanted_ability:
            continue
        if wanted_groups and not all(g in sp.egg_groups for g in wanted_groups):
            continue
        if wanted_rarity and sp.rarity != wanted_rarity.lower():
            continue
        matches.append(p)
    return matches, None


def _csv_autocomplete(options: list[str]):
    async def autocomplete(ctx: Interaction, current: str) -> list[Choice[str]]:
        head, sep, tail = current.rpartition(",")
        prefix = f"{head.strip()}, " if sep else ""
        taken = {_norm(x) for x in _split(head)}
        query = _norm(tail)
        found = [o for o in options if _norm(o) not in taken and query in _norm(o)]
        return [Choice(name=(prefix + o)[:100], value=(prefix + o)[:100]) for o in found[:25]]
    return autocomplete


type_autocomplete = _csv_autocomplete(list(TYPE_ORDER))


async def _server_generation(ctx: Interaction) -> int:
    cfg = await repository.get_pokemon_config(ctx.guild_id) if ctx.guild_id else {}
    return cfg.get("generation", 6)


async def egg_group_autocomplete(ctx: Interaction, current: str) -> list[Choice[str]]:
    names = sorted(egg_group_names(await _server_generation(ctx)))
    return await _csv_autocomplete(names)(ctx, current)


async def ability_autocomplete(ctx: Interaction, current: str) -> list[Choice[str]]:
    q = _norm(current)
    return [Choice(name=a, value=a) for a in _all_ability_names() if q in _norm(a)][:25]


async def rarity_autocomplete(ctx: Interaction, current: str) -> list[Choice[str]]:
    return [Choice(name=r, value=r) for r in RARITIES if current.lower() in r.lower()]


async def notify_hunt_ready(bot, user_id: int, delay: float) -> None:
    await asyncio.sleep(delay)
    if not (await repository.get_notify_prefs(user_id))["notify_hunt"]:
        return
    lang = await i18n.get_user_language(user_id)
    try:
        user = bot.get_user(user_id) or await bot.fetch_user(user_id)
        await user.send(i18n.tr(lang, "pokemon.collection.hunt_ready"))
    except Exception:
        pass


async def notify_breed_ready(bot, user_id: int, pokemon_id: int, delay: float) -> None:
    await asyncio.sleep(delay)
    if not (await repository.get_notify_prefs(user_id))["notify_breed"]:
        return
    lang = await i18n.get_user_language(user_id)
    try:
        user = bot.get_user(user_id) or await bot.fetch_user(user_id)
        p = await repository.get_pokemon(pokemon_id)
        name = pokemon_display_name(p) if p else i18n.tr(lang, "pokemon.collection.your_pokemon")
        await user.send(i18n.tr(lang, "pokemon.collection.breed_ready", name=name))
    except Exception:
        pass


@pokemon_group.command(name="nickname", description="Give one of your Pokémon a nickname")
@app_commands.describe(pokemon="Pokémon ID, nickname, or species name")
async def pokemon_nickname(ctx: Interaction, pokemon: str, nickname: str | None = None):
    lang = await i18n.get_user_language(ctx.user.id)
    if ctx.user.id in ACTIVE_BATTLES:
        await ctx.response.send_message(i18n.tr(lang, "pokemon.collection.in_battle"), ephemeral=True)
        return
    p = await resolve_owned_pokemon(ctx, pokemon)
    if not p or p["owner_id"] != ctx.user.id:
        await ctx.response.send_message(i18n.tr(lang, "pokemon.collection.no_match", pokemon=pokemon), ephemeral=True)
        return
    pokemon_id = p["id"]
    old_name = pokedisplay(p)
    if nickname and len(nickname) > 32:
        await respond(ctx, i18n.tr(lang, "pokemon.collection.nickname_long"), ephemeral=True)
        return
    if not await repository.set_pokemon_nickname(pokemon_id, ctx.user.id, nickname):
        await respond(ctx, i18n.tr(lang, "pokemon.collection.not_your_id"), ephemeral=True)
        return
    await respond(
        ctx, i18n.tr(lang, "pokemon.collection.nickname_set", pokemon=old_name, nickname=nickname)
        if nickname else i18n.tr(lang, "pokemon.collection.nickname_removed", pokemon=old_name), ephemeral=True)


@pokemon_group.command(name="favorite", description="Mark a Pokémon as your favorite (shown first in your list)")
@app_commands.describe(pokemon="Pokémon ID, nickname, or species name")
async def pokemon_favorite(ctx: Interaction, pokemon: str):
    lang = await i18n.get_user_language(ctx.user.id)
    p = await resolve_owned_pokemon(ctx, pokemon)
    if not p or p["owner_id"] != ctx.user.id:
        await ctx.response.send_message(i18n.tr(lang, "pokemon.collection.no_match", pokemon=pokemon), ephemeral=True)
        return
    if not await repository.set_pokemon_favorite(ctx.user.id, p["id"]):
        await ctx.response.send_message(i18n.tr(lang, "pokemon.collection.not_yours"), ephemeral=True)
        return
    await ctx.response.send_message(i18n.tr(lang, "pokemon.collection.favorite_updated"), ephemeral=True)


@pokemon_group.command(name="release", description="Release one of your Pokémon back into the wild")
@app_commands.describe(pokemon="Pokémon ID, nickname, or species name")
async def pokemon_release(ctx: Interaction, pokemon: str):
    lang = await i18n.get_user_language(ctx.user.id)
    if ctx.user.id in ACTIVE_BATTLES:
        await ctx.response.send_message(i18n.tr(lang, "pokemon.collection.in_battle"), ephemeral=True)
        return

    p = await resolve_owned_pokemon(ctx, pokemon)
    if not p or p["owner_id"] != ctx.user.id:
        await ctx.response.send_message(i18n.tr(lang, "pokemon.collection.no_match", pokemon=pokemon), ephemeral=True)
        return
    pokemon_id = p["id"]

    flags = await repository.get_pokemon_trainer_flags(ctx.user.id)
    if flags["has_traded_away"] and len(await repository.get_user_pokemon(ctx.user.id)) <= 1:
        await respond(ctx, i18n.tr(lang, "pokemon.collection.last_pokemon"), ephemeral=True)
        return

    species = get_species_repo().get(p["species_id"])
    display = f"{pokedisplay(p)} (`#{pokemon_id}`)"

    yes = Yes(lang=lang, users=[ctx.user.id], confirm_text=i18n.tr(lang, "pokemon.collection.released", display=display), deny_text=i18n.tr(lang, "pokemon.collection.phew"))
    await respond(ctx, i18n.tr(lang, "pokemon.collection.confirm_release", display=display), view=yes, ephemeral=True)
    await yes.wait()
    if not yes.value:
        return

    if not await repository.delete_pokemon(pokemon_id, ctx.user.id):
        return  # it was already traded away or released while the confirmation was open

    slots = await repository.get_team_slots(ctx.user.id)
    if pokemon_id in slots:
        slots.remove(pokemon_id)
        await repository.save_team_slots(ctx.user.id, slots)

    remaining = await repository.get_user_pokemon(ctx.user.id)
    if species and species.rarity in ("legendary", "mythical"):
        flag = "has_legendary" if species.rarity == "legendary" else "has_mythical"
        still_has = any(
            (get_species_repo().get(r["species_id"]) or object()).rarity == species.rarity for r in remaining)
        if not still_has:
            await repository.set_trainer_flag(ctx.user.id, flag, False)

    if not remaining:
        await repository.add_item(ctx.user.id, "Poké Ball", -8)
        await repository.add_item(ctx.user.id, "Potion", -5)
        await repository.add_item(ctx.user.id, "Revive", -3)
        await repository.add_pokedollars(ctx.user.id, -1500)
        await repository.delete_starter(ctx.user.id)


@profile_group.command(name="wallet", description="View your Pokédollar balance")
@app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
async def pokemon_wallet(ctx: Interaction, user: User | None = None):
    target = user or ctx.user
    balance = await repository.get_pokedollars(target.id)
    lang = await i18n.get_user_language(ctx.user.id)
    await ctx.response.send_message(
        i18n.tr(lang, "pokemon.collection.balance_own", balance=balance)
        if target.id == ctx.user.id else i18n.tr(lang, "pokemon.collection.balance_other", user=target.mention, balance=balance), ephemeral=(user is None), allowed_mentions=AllowedMentions.none())


@profile_group.command(name="notifications", description="Toggle DMs for when your hunt/breed cooldowns finish")
@app_commands.describe(hunt="DM me when my hunt cooldown finishes", breed="DM me when a bred Pokémon can breed again")
async def pokemon_notifications(ctx: Interaction, hunt: bool | None = None, breed: bool | None = None):
    lang = await i18n.get_user_language(ctx.user.id)
    prefs = await repository.get_notify_prefs(ctx.user.id)
    if hunt is not None:
        await repository.set_notify_pref(ctx.user.id, "notify_hunt", hunt)
        prefs["notify_hunt"] = hunt
    if breed is not None:
        await repository.set_notify_pref(ctx.user.id, "notify_breed", breed)
        prefs["notify_breed"] = breed
    await ctx.response.send_message(
        i18n.tr(lang, "pokemon.collection.hunt_dms", state=i18n.tr(lang, "pokemon.collection.on" if prefs["notify_hunt"] else "pokemon.collection.off")) + "\n"
        + i18n.tr(lang, "pokemon.collection.breed_dms", state=i18n.tr(lang, "pokemon.collection.on" if prefs["notify_breed"] else "pokemon.collection.off")),
        ephemeral=True
    )


SORT = ChoiceSet(("ID", "Level", "IV", "Name", "Species", "BST"))
ORDER = ChoiceSet(("Ascending", "Descending"))


@pokemon_group.command(name="list", description="View your (or someone else's) Pokémon collection")
@app_commands.describe(
    user="Whose collection to view (leave blank for your own)",
    species="Only show Pokémon of this species", gender="Only show Pokémon of this gender",
    nature="Only show Pokémon with this nature", shiny="Only show shiny (or only non-shiny) Pokémon",
    favorite_only="Only show your favorited Pokémon", sort="How to sort the list", order="Sort direction",
    generation="Species generation", type="Type", ability="Ability",
    egg_groups="Egg group(s), comma-separated", rarity="Rarity"
)
@app_commands.autocomplete(
    species=species_autocomplete, type=type_autocomplete, ability=ability_autocomplete,
    egg_groups=egg_group_autocomplete, rarity=rarity_autocomplete
)
@app_commands.choices(gender=GENDER.choices, nature=NATURE.choices, sort=SORT.choices, order=ORDER.choices)
async def pokemon_boxes(
    ctx: Interaction, user: User | None = None, species: str | None = None,
    gender: str | None = None, nature: str | None = None,
    shiny: bool | None = None, favorite_only: bool | None = None,
    sort: str | None = None, order: str | None = None,
    generation: app_commands.Range[int, 1, 9] | None = None, type: str | None = None, ability: str | None = None,
    egg_groups: str | None = None, rarity: str | None = None
):
    await ctx.response.defer(ephemeral=(user is None))
    target = user or ctx.user
    lang = await i18n.get_user_language(ctx.user.id)
    species_repo = get_species_repo()
    owned = await repository.get_user_pokemon(target.id)
    if not owned:
        await ctx.followup.send(i18n.tr(lang, "pokemon.collection.none_caught", target_mention=target.mention), allowed_mentions=AllowedMentions.none())
        return

    species_id = None
    if species:
        sp_match = resolve_species(species)
        if sp_match is None:
            await ctx.followup.send(i18n.tr(lang, "pokemon.collection.no_species", species=species), ephemeral=True)
            return
        species_id = sp_match.id

    sort_key = SORT.resolve(sort) or "ID"
    order_desc = (ORDER.resolve(order) or "Descending") == "Descending"

    filtered = owned
    if species_id is not None:
        filtered = [p for p in filtered if p["species_id"] == species_id]
    if gender is not None:
        gkey = GENDER.resolve(gender).lower()
        filtered = [p for p in filtered if (p.get("gender") or "genderless") == gkey]
    if nature is not None:
        filtered = [p for p in filtered if p.get("nature") == NATURE.resolve(nature)]
    if shiny is not None:
        filtered = [p for p in filtered if bool(p["shiny"]) == shiny]
    if favorite_only:
        filtered = [p for p in filtered if p["favorite"]]
    if any(v is not None for v in (generation, type, ability, egg_groups, rarity)):
        filtered, problem = apply_filters(
            filtered, generation=generation, types=type, ability=ability, egg_groups=egg_groups,
            rarity=rarity, server_generation=await _server_generation(ctx), lang=lang
        )
        if problem:
            await ctx.followup.send(problem, ephemeral=True)
            return

    if not filtered:
        await ctx.followup.send(i18n.tr(lang, "pokemon.collection.no_filter_match"), ephemeral=True)
        return

    def _species_name(pid: int) -> str:
        sp = species_repo.get(pid)
        return sp.name if sp else ""

    def _sort_key(p: dict):
        if sort_key == "Level":
            return p["level"]
        if sort_key == "IV":
            return iv_avg_percent(repository.parse_ivs(p.get("ivs")))
        if sort_key == "Name":
            return (p.get("nickname") or _species_name(p["species_id"])).lower()
        if sort_key == "Species":
            return _species_name(p["species_id"]).lower()
        if sort_key == "BST":
            sp = species_repo.get(p["species_id"])
            return sp.bst if sp else 0
        return p["id"]

    filtered = sorted(filtered, key=_sort_key, reverse=order_desc)
    filtered.sort(key=lambda p: not p["favorite"])

    BOX_SIZE = 24
    boxes = [filtered[i:i + BOX_SIZE] for i in range(0, len(filtered), BOX_SIZE)]
    embeds = []
    for n, box in enumerate(boxes):
        title = (i18n.tr(lang, "pokemon.collection.title_filtered", user=target.display_name, shown=len(filtered), total=len(owned)) if len(filtered) != len(owned)
                 else i18n.tr(lang, "pokemon.collection.title_all", user=target.display_name, total=len(owned)))
        embed = Embed(title=title, color=COLLECTION_COLOR)
        embed.set_footer(text=i18n.tr(lang, "pokemon.collection.page", n=n + 1, count=len(boxes)))
        for p in box:
            star = "\\*" if p["favorite"] else ""
            ball = POKEBALL_EMOJI.get(p.get("ball_type", "Poké Ball"), "🔴")
            g = gender_str(p.get("gender")) or ""
            if g:
                g = f"{g} "
            faint = "\n" + i18n.tr(lang, "pokemon.collection.fainted", icon=FAINTED) if p["fainted_at"] else "\n\u200b"
            item_str = f" {HOLDING_ITEM}" if p.get("held_item") else ""
            name_line = f"{ball} {pokedisplay_naked(p)}{star}{item_str}\t"
            value_line = f"{g}Lv.{p['level']} \u200b · \u200b `#{p['id']}`{faint}"
            embed.add_field(name=name_line[:256], value=value_line[:1024], inline=True)
        if len(box) % 3 != 0:
            for _ in range(3 - (len(box) % 3)):
                embed.add_field(name="\u200b", value="\u200b", inline=True)
        embeds.append(embed)

    await ctx.followup.send(
        embed=embeds[0], view=SimplePageView(embeds, ctx.user.id) if len(embeds) > 1 else MISSING)


@pokemon_group.command(name="leaderboard", description="See who in this server has caught the most Pokémon")
@app_commands.describe(top="Number of users to show (default: 10)")
@app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
async def pokemon_leaderboard(ctx: Interaction, top: int = 10):
    lang = await i18n.get_user_language(ctx.user.id)
    member_ids = [m.id for m in ctx.guild.members if not m.bot]
    data = await repository.get_pokemon_leaderboard(member_ids)
    if not data:
        await ctx.response.send_message(i18n.tr(lang, "pokemon.collection.nobody_caught"))
        return

    await ctx.response.defer()
    entries = [
        (uid, i18n.tr(lang, "pokemon.collection.caught_count", count=total),
         i18n.tr(lang, "pokemon.collection.shinies.one" if shinies == 1 else "pokemon.collection.shinies.other", count=shinies))
        for uid, total, shinies in data[:top]
    ]

    try:
        f = await generate_generic_leaderboard_card(ctx.guild, entries, i18n.tr(lang, "pokemon.collection.leaderboard"), ctx.guild.name)
        await ctx.followup.send(file=f)
    except Exception as e:
        print(f"[Pokémon] leaderboard card error: {e}")
        await ctx.followup.send(i18n.tr(lang, "pokemon.collection.leaderboard_failed"))


@profile_group.command(name="eggs", description="View your pending Pokémon eggs")
async def pokemon_eggs(ctx: Interaction):
    lang = await i18n.get_user_language(ctx.user.id)
    rows = await repository.get_user_eggs(ctx.user.id)
    if not rows:
        await ctx.response.send_message(i18n.tr(lang, "pokemon.collection.no_eggs"), ephemeral=True)
        return
    now = datetime.now()
    lines = []
    for r in rows:
        hatch_dt = datetime.fromisoformat(r["hatch_at"])
        status = i18n.tr(lang, "pokemon.collection.egg_ready") if hatch_dt <= now else i18n.tr(lang, "pokemon.collection.egg_hatches", timestamp=int(hatch_dt.timestamp()))
        # TODO: manaphy egg emoji
        lines.append(i18n.tr(lang, "pokemon.collection.egg_line", emoji=PartialEmoji(name="egg", id=1582249194247291022), id=r['id'], status=status))
    await ctx.response.send_message(
        embed=Embed(title=i18n.tr(lang, "pokemon.collection.eggs_title", user=ctx.user.display_name), description="\n".join(lines), color=0xF7E4C1),
        ephemeral=True
    )


@pokemon_group.command(name="give", description="Gift one of your Pokémon to another trainer")
@app_commands.describe(pokemon="Pokémon ID, nickname, or species name")
async def pokemon_give(ctx: Interaction, user: User, pokemon: str):
    lang = await i18n.get_user_language(ctx.user.id)
    if ctx.user.id in ACTIVE_BATTLES:
        await ctx.response.send_message(i18n.tr(lang, "pokemon.collection.in_battle"), ephemeral=True)
        return
    if user.id == ctx.user.id:
        await ctx.response.send_message(i18n.tr(lang, "pokemon.collection.give_self"), ephemeral=True)
        return
    if not await repository.has_starter(ctx.user.id):
        await ctx.response.send_message(
            i18n.tr(lang, "pokemon.collection.not_started", command=cmd_mention('pokemon starter')),
            ephemeral=True)
        return
    if not await repository.has_starter(user.id):
        await ctx.response.send_message(
            i18n.tr(
            lang, "pokemon.collection.partner_not_started",
            user_mention=user.mention,
            command=cmd_mention('pokemon starter')),
            ephemeral=True
        )
        return

    p = await resolve_owned_pokemon(ctx, pokemon)
    if not p or p["owner_id"] != ctx.user.id:
        await ctx.response.send_message(i18n.tr(lang, "pokemon.collection.no_match", pokemon=pokemon), ephemeral=True)
        return
    pokemon_id = p["id"]

    flags = await repository.get_pokemon_trainer_flags(ctx.user.id)
    if flags["has_traded_away"] and len(await repository.get_user_pokemon(ctx.user.id)) <= 1:
        await respond(ctx, i18n.tr(lang, "pokemon.collection.give_last"), ephemeral=True)
        return

    species = get_species_repo().get(p["species_id"])
    public = await i18n.get_public_language(ctx.guild_id, ctx.user.id)
    species_name = species.name if species else i18n.tr(lang, "pokemon.collection.unknown")
    yes = Yes(
        lang=public,
        users=[user.id],
        confirm={ "embed": Embed(colour=0xFFD500, description=i18n.tr(public, "pokemon.collection.gift_accepted", user_mention=user.mention, species_name=species_name)) },
        deny={ "embed": Embed(colour=0xFF0000, description=i18n.tr(public, "pokemon.collection.gift_declined", user_mention=user.mention)) },
        allow_cancel=True, cancel_users=[ctx.user.id],
        cancel={ "embed": Embed(colour=0x888888, description=i18n.tr(public, "pokemon.collection.gift_retracted", user_mention=ctx.user.mention)) },
        timeout=None
    )
    await respond(
        ctx, i18n.tr(
            public, "pokemon.collection.gift_offer",
            recipient=user.mention,
            giver=ctx.user.mention,
            emoji=pokemoji(p),
            species_name=species_name,
            pokemon_id=pokemon_id
        ),
        view=yes, allowed_mentions=AllowedMentions(users=True)
    )
    await yes.wait()
    if not yes.value:
        return

    if await repository.pokemon_is_gts_listed(pokemon_id) or not await repository.transfer_pokemon(pokemon_id, ctx.user.id, user.id):
        await ctx.followup.send(i18n.tr(public, "pokemon.trading.invalid"))
        return
    base_friendship = species.base_friendship if species else 70
    await transfer.apply_transfer_friendship(base_friendship, pokemon_id, ctx.user.id, user.id)
    dex_seen = await repository.get_pokedex_seen(user.id)
    dex_seen.add(p["species_id"])
    await repository.set_pokedex_seen(user.id, dex_seen)
    await check_and_notify_milestones(ctx.client, user.id, dex_seen)

    if p.get("held_item") in MEGA_STONES:
        stone = item_display(p["held_item"])
        if await repository.has_item(user.id, p["held_item"], exclude_pokemon_id=pokemon_id):
            await repository.set_held_item(pokemon_id, None)
            await ctx.followup.send(i18n.tr(public, "pokemon.collection.stone_destroyed", stone=stone))

    await transfer.auto_add_received_to_team(user.id, pokemon_id)
    await maybe_trigger_trade_evolution(ctx.client, pokemon_id)


async def setup(bot) -> None:
    pass
