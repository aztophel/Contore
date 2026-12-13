from __future__ import annotations

import re
from io import BytesIO
from json import dumps, loads

from discord import AllowedMentions, Attachment, Embed, File, Interaction, User, app_commands
from discord.app_commands import Choice

from core import i18n
from core.text import cmd_mention
from core.permissions import is_owner

from pokemon.battle.ai.profile import PRESETS, TRAITS, PersonalityError, parse_personality, trait_help
from pokemon.commands import boss_rewards, repository
from pokemon.commands.dex_search import resolve_species, species_autocomplete
from pokemon.commands.display import pokedisplay_naked, species_emoji
from pokemon.commands.groups import boss_admin_group, boss_reward_group, pokemon_group
from pokemon.commands.leveling import total_xp_for_level
from pokemon.commands.move_lookup import _resolve_move_slug
from pokemon.commands.moveset import move_display_name, move_pp
from pokemon.commands.spawning import NATURES
from pokemon.commands.stats import pokemon_max_hp
from pokemon.dex.species import get_default_repository as get_species_repo
from pokemon.dex.stat_keys import CANONICAL_STAT, STAT_KEYS
from pokemon.ui.battle_view import start_boss_encounter

boss_group = app_commands.Group(name="boss", description="Boss battles", parent=pokemon_group)

_BOSS_PID_START = -1


_boss_user_ids_cache: set[int] | None = None


async def _boss_user_ids() -> set[int]:
    global _boss_user_ids_cache
    if _boss_user_ids_cache is None:
        _boss_user_ids_cache = set(await repository.get_all_boss_user_ids())
    return _boss_user_ids_cache


def _invalidate_cache() -> None:
    global _boss_user_ids_cache
    _boss_user_ids_cache = None


async def is_boss(user_id: int) -> bool:
    return user_id in await _boss_user_ids()


def _boss_pokedata(slot_index: int, row: dict) -> dict:
    species_repo = get_species_repo()
    species = species_repo.get(row["species_id"])
    growth_rate = species.growth_rate if species else "medium"
    moves = loads(row["moves"]) if isinstance(row["moves"], str) else row["moves"]
    ivs = {k: 31 for k in STAT_KEYS}
    stored_ivs = loads(row["ivs"]) if isinstance(row["ivs"], str) else row["ivs"]
    ivs.update(stored_ivs or {})
    evs = loads(row["evs"]) if isinstance(row["evs"], str) else (row["evs"] or {})

    # TODO: allow modifying a boss pokemon's tera type
    #       also allow changing the boss's team per server generation,
    #       so servers with the generation limit set to e.g. 1 dont have to fight
    #       generation 6, 7, 8, 9, etc mons with just generation 1 mons
    p = {
        "id": _BOSS_PID_START - slot_index,
        "owner_id": row["boss_user_id"],
        "species_id": row["species_id"],
        "form": None,
        "nickname": row.get("nickname"),
        "gender": row.get("gender", "genderless"),
        "level": row["level"],
        "xp": float(total_xp_for_level(row["level"], growth_rate)),
        "current_hp": None,
        "fainted_at": None,
        "hurt_at": None,
        "pp_reset_at": None,
        "ivs": dumps(ivs),
        "evs": dumps(evs),
        "nature": row.get("nature", "Hardy"),
        "ability": row.get("ability"),
        "shiny": row.get("shiny", 0),
        "cosmetic_species_id": None,
        "cosmetic_form": None,
        "caught_at": None,
        "caught_guild_id": None,
        "ball_type": "Cherish Ball",
        "held_item": row.get("held_item"),
        "moves": dumps(moves),
        "friendship": 255,
        "status_cond": None,
        "favorite": 0,
        "team_left_at": None
    }
    p["current_hp"] = pokemon_max_hp(p, species) if species else 1
    return p


async def get_boss_team(user_id: int) -> list[dict]:
    rows = await repository.get_boss_team_slots(user_id)
    return [_boss_pokedata(i, row) for i, row in enumerate(rows)]


async def start_boss_battle(
    bot, challengers: list[User], boss_user_id: int, boss_team: list[dict], *,
    format: str, allow_items: bool, channel_id: int, guild_id: int | None
):
    return await start_boss_encounter(
        bot, challengers, boss_user_id, boss_team, format=format, allow_items=allow_items,
        channel_id=channel_id, guild_id=guild_id
    )


def _validated_personality(text: str | None) -> str | None:
    if text is not None:
        parse_personality(text)
    return text


_AI_DESCRIBE = dict(
    goodness="How well the boss plays: 1.0 = always its best move, 0.5 = random, 0.0 = always its worst move",
    personality="Preset (" + ", ".join(PRESETS) + "), 'random', or traits like 'aggression=0.8,caution=0.2'"
)


async def personality_autocomplete(ctx: Interaction, current: str) -> list[Choice[str]]:
    head, tail = _PERSONALITY_TOKEN.match(current).groups()
    head = head or ""
    if "=" in tail:
        return [Choice(name=current[:100], value=current[:100])] if current else []
    tail = tail.lower()
    lang = await i18n.get_user_language(ctx.user.id)
    traits = [f"{head}{t}=" for t in TRAITS if t.startswith(tail)]
    if head:
        return [Choice(name=o[:100], value=o[:100]) for o in traits[:25]]
    presets = [o for o in (*PRESETS, "random", *(f"random:{p}" for p in PRESETS)) if tail in o]
    return ([Choice(name=f"{o} — {_preset_blurb(o, lang)}"[:100], value=o) for o in presets]
            + [Choice(name=o, value=o) for o in traits])[:25]


_PERSONALITY_TOKEN = re.compile(r"^(.*[\s,;])?([^\s,;]*)$", re.DOTALL)


async def _bad_personality(user_id: int, error: ValueError) -> str:
    lang = await i18n.get_user_language(user_id)
    if isinstance(error, PersonalityError):
        detail = i18n.tr(lang, f"pokemon.commands.boss.personality_error.{error.key}", **error.params)
    else:
        detail = str(error)
    return i18n.tr(lang, "pokemon.commands.boss.bad_personality", error=detail)


def _preset_blurb(option: str, lang: str) -> str:
    if option == "random":
        return i18n.tr(lang, "pokemon.commands.boss.preset_random")
    if option.startswith("random:"):
        return i18n.tr(lang, "pokemon.commands.boss.preset_random_variation", preset=option.split(':', 1)[1])
    traits = PRESETS[option]
    top = sorted(TRAITS, key=lambda t: getattr(traits, t), reverse=True)[:3]
    return ", ".join(f"{t} {getattr(traits, t):.1f}" for t in top)


@boss_admin_group.command(name="set", description="[Owner] Set a user up as a boss battle (or update their theming)")
@app_commands.describe(**_AI_DESCRIBE)
@app_commands.autocomplete(personality=personality_autocomplete)
@is_owner()
async def boss_set(
    ctx: Interaction, user: User, display_name: str,
    accept_label: str = "CHALLENGE", decline_label: str = "BACK DOWN", challenge_line: str = "You will fail.",
    goodness: app_commands.Range[float, 0.0, 1.0] | None = None, personality: str | None = None
):
    try:
        personality = _validated_personality(personality)
    except ValueError as ex:
        await ctx.response.send_message(await _bad_personality(ctx.user.id, ex), ephemeral=True)
        return
    await repository.upsert_boss_config(
        user.id, display_name=display_name, accept_label=accept_label, decline_label=decline_label,
        challenge_line=challenge_line, configured_by=ctx.user.id, ai_goodness=goodness, ai_personality=personality
    )
    _invalidate_cache()
    await ctx.response.send_message(
        await i18n.t(ctx.user.id, "pokemon.commands.boss.set_done", user=user.mention, display_name=display_name, cmd_mention=cmd_mention('pokeboss addmon')), ephemeral=True
    )


@boss_admin_group.command(name="ai", description="[Owner] Show or change a boss's AI goodness and personality")
@app_commands.describe(user="The boss", **_AI_DESCRIBE)
@app_commands.autocomplete(personality=personality_autocomplete)
@is_owner()
async def boss_ai(ctx: Interaction, user: User, goodness: app_commands.Range[float, 0.0, 1.0] | None = None, personality: str | None = None):
    try:
        personality = _validated_personality(personality)
    except ValueError as ex:
        await ctx.response.send_message(await _bad_personality(ctx.user.id, ex), ephemeral=True)
        return
    if goodness is not None or personality is not None:
        if not await repository.set_boss_ai(user.id, goodness=goodness, personality=personality):
            await ctx.response.send_message(await i18n.t(ctx.user.id, "pokemon.commands.boss.not_a_boss", user=user.mention), ephemeral=True)
            return
    cfg = await repository.get_boss_config(user.id)
    if not cfg:
        await ctx.response.send_message(await i18n.t(ctx.user.id, "pokemon.commands.boss.not_a_boss", user=user.mention), ephemeral=True)
        return
    shown = parse_personality(cfg.get("ai_personality") or "balanced")
    lang = await i18n.get_user_language(ctx.user.id)
    traits = "\n".join(i18n.tr(lang, "pokemon.commands.boss.trait_line", trait=f"{t:<16}", value=getattr(shown, t), help=trait_help(t, lang)) for t in TRAITS)
    note = "" if (cfg.get("ai_personality") or "").lower().find("random") < 0 else \
        "\n" + i18n.tr(lang, "pokemon.commands.boss.ai_random_note")
    await ctx.response.send_message(
        i18n.tr(lang, "pokemon.commands.boss.ai_summary", name=cfg['display_name'], goodness=cfg.get('ai_goodness', 1.0),
                personality=cfg.get('ai_personality') or 'balanced', note=note, traits=traits), ephemeral=True
    )


@boss_admin_group.command(name="unset", description="[Owner] Remove a user's boss-battle configuration")
@app_commands.describe(user="The user to remove boss status from")
@is_owner()
async def boss_unset(ctx: Interaction, user: User):
    if await repository.delete_boss_config(user.id):
        _invalidate_cache()
        await ctx.response.send_message(await i18n.t(ctx.user.id, "pokemon.commands.boss.unset_done", user=user.mention), ephemeral=True)
    else:
        await ctx.response.send_message(await i18n.t(ctx.user.id, "pokemon.commands.boss.unset_not_a_boss", user=user.mention), ephemeral=True)


@boss_admin_group.command(name="list", description="[Owner] List every configured boss battle")
@is_owner()
async def boss_list(ctx: Interaction):
    ids = await repository.get_all_boss_user_ids()
    if not ids:
        await ctx.response.send_message(await i18n.t(ctx.user.id, "pokemon.commands.boss.list_empty"), ephemeral=True)
        return
    lines = []
    for uid in ids:
        cfg = await repository.get_boss_config(uid)
        team = await repository.get_boss_team_slots(uid)
        lines.append(await i18n.t(ctx.user.id, "pokemon.commands.boss.list_line", id=uid, name=cfg['display_name'], count=len(team)))
    await ctx.response.send_message(
        embed=Embed(title=await i18n.t(ctx.user.id, "pokemon.commands.boss.list_title"), description="\n".join(lines), color=0x3B0000),
        ephemeral=True
    )


@boss_admin_group.command(name="addmon", description="[Owner] Add a Pokémon to a boss's team")
@app_commands.describe(
    species="Species name/dex number",
    moves="Up to 4 moves, comma-separated", nature="Nature",
    ability="Ability (defaults to the species' first standard ability)",
    gender="Gender", evs="EVs as 'stat:value' pairs",
    ivs="IVs as 'stat:value' pairs",
    force="Force a mon through, regardless of legality"
)
@app_commands.autocomplete(species=species_autocomplete)
@app_commands.choices(
    nature=[Choice(name=n, value=n) for n in NATURES],
    gender=[Choice(name=n, value=n) for n in ("Male", "Female", "Genderless")]
)
@is_owner()
async def boss_addmon(
    ctx: Interaction, user: User, species: str, level: app_commands.Range[int, 1, 255], moves: str,
    nickname: str | None = None, held_item: str | None = None, nature: Choice[str] | None = None,
    ability: str | None = None, gender: Choice[str] | None = None, evs: str | None = None, ivs: str | None = None,
    shiny: bool = False, force: bool = False
):
    cfg = await repository.get_boss_config(user.id)
    if not cfg:
        await ctx.response.send_message(await i18n.t(ctx.user.id, "pokemon.commands.boss.not_set_up", user=user.mention, cmd_mention=cmd_mention('pokeboss set')), ephemeral=True)
        return

    sp = resolve_species(species)
    if not sp:
        await ctx.response.send_message(await i18n.t(ctx.user.id, "pokemon.commands.boss.no_species", species=species), ephemeral=True)
        return

    existing = await repository.get_boss_team_slots(user.id)
    if len(existing) >= 6:
        await ctx.response.send_message(await i18n.t(ctx.user.id, "pokemon.commands.boss.team_full", cfg=cfg['display_name']), ephemeral=True)
        return

    move_names = [m.strip() for m in moves.split(",") if m.strip()][:4]
    if not move_names and not force:
        await ctx.response.send_message(await i18n.t(ctx.user.id, "pokemon.commands.boss.need_a_move"), ephemeral=True)
        return

    resolved_moves = []
    for m in move_names:
        slug = _resolve_move_slug(m)
        if not slug:
            await ctx.response.send_message(await i18n.t(ctx.user.id, "pokemon.commands.boss.move_unresolved", m=m), ephemeral=True)
            return
        resolved_moves.append({ "name": slug, "pp": move_pp(slug), "max_pp": move_pp(slug) })

    def _parse_stat_pairs(text: str | None) -> dict[str, int]:
        out = {}
        if not text:
            return out
        for pair in text.split():
            if ":" not in pair:
                continue
            k, v = pair.split(":", 1)
            k = CANONICAL_STAT.get(k.lower(), k.lower())
            if k in STAT_KEYS:
                out[k] = int(v)
        return out

    ev_dict = _parse_stat_pairs(evs)
    if sum(ev_dict.values()) > 510 and not force:
        await ctx.response.send_message(await i18n.t(ctx.user.id, "pokemon.commands.boss.evs_too_high"), ephemeral=True)
        return
    iv_dict = {k: 31 for k in STAT_KEYS}
    iv_dict.update(_parse_stat_pairs(ivs))

    ability_slug = None
    if ability:
        ability_slug = ability.strip().lower().replace(" ", "-")
        if ability_slug not in { a.name for a in sp.abilities } and not force:
            await ctx.response.send_message(await i18n.t(ctx.user.id, "pokemon.commands.boss.bad_ability", sp=sp.name, ability=ability), ephemeral=True)
            return
    elif sp.abilities:
        ability_slug = next((a.name for a in sp.abilities if not a.is_hidden), sp.abilities[0].name)

    gender_key = gender.value.lower() if gender else "genderless"

    slot = await repository.add_boss_team_slot(
        user.id, species_id=sp.id, level=level, nickname=nickname, gender=gender_key, moves=resolved_moves,
        held_item=held_item, nature=(nature.value if nature else "Hardy"), ability=ability_slug,
        evs=ev_dict, ivs=iv_dict, shiny=shiny
    )

    move_list = ", ".join(move_display_name(m["name"]) for m in resolved_moves)
    await ctx.response.send_message(
        await i18n.t(ctx.user.id, "pokemon.commands.boss.mon_added", name=nickname or sp.name, level=level, species=sp.name, boss=cfg['display_name'], number=slot + 1, moves=move_list), ephemeral=True
    )


@boss_admin_group.command(name="removemon", description="[Owner] Remove a Pokémon from a boss's team")
@app_commands.describe(user="The boss to remove from", slot="Team slot to remove (1-6, see /pokemon boss team)")
@is_owner()
async def boss_removemon(ctx: Interaction, user: User, slot: app_commands.Range[int, 1, 6]):
    if await repository.remove_boss_team_slot(user.id, slot - 1):
        await ctx.response.send_message(await i18n.t(ctx.user.id, "pokemon.commands.boss.slot_removed", slot=slot, user=user.mention), ephemeral=True)
    else:
        await ctx.response.send_message(await i18n.t(ctx.user.id, "pokemon.commands.boss.slot_empty", user=user.mention, slot=slot), ephemeral=True)


@boss_group.command(name="team", description="View a configured boss's current team")
@app_commands.describe(user="The boss to view")
async def boss_team(ctx: Interaction, user: User):
    cfg = await repository.get_boss_config(user.id)
    if not cfg:
        await ctx.response.send_message(await i18n.t(ctx.user.id, "pokemon.commands.boss.not_a_boss", user=user.mention), ephemeral=True)
        return
    team = await get_boss_team(user.id)
    if not team:
        await ctx.response.send_message(await i18n.t(ctx.user.id, "pokemon.commands.boss.no_team", cfg=cfg['display_name']), ephemeral=True)
        return
    lang = await i18n.get_user_language(ctx.user.id)
    lines = [
        i18n.tr(lang, "pokemon.commands.boss.team_line_item" if p.get("held_item") else "pokemon.commands.boss.team_line",
                number=i + 1, emoji=species_emoji(p['species_id'], True), name=pokedisplay_naked(p), level=p['level'],
                nature=p['nature'], held_item=p.get("held_item"))
        for i, p in enumerate(team)
    ]
    await ctx.response.send_message(
        embed=Embed(title=i18n.tr(lang, "pokemon.commands.boss.team_title", boss=cfg['display_name'], count=len(team)), description="\n".join(lines), color=0x3B0000),
        ephemeral=True
    )


_TEMPLATE = {
    "rules": [
        { "id": "payout", "description": "50k-100k every time it's beaten", "on": "win", "rewards": [{ "type": "money", "min": 50000, "max": 100000 }] },
        { "id": "first-clear", "description": "the first trainer ever to win picks one of the boss's Pokémon at Lv.125", "on": "win", "recipients": "first", "limit": { "scope": "boss", "max": 1 }, "rewards": [{ "type": "boss_pokemon", "mode": "choose", "count": 1, "level": 125 }] },
        { "id": "flawless", "description": "no Pokémon fainted and no items: a Rare-ish prize, once per trainer per week", "on": "win", "when": { "all": [{ "fact": "fainted", "op": "==", "value": 0 }, { "fact": "items_used", "op": "==", "value": 0 }]}, "limit": { "scope": "trainer", "per_days": 7 }, "rewards": [{ "type": "item", "item": "Max Revive", "qty": 2 }] }
    ]
}


async def _require_boss(ctx: Interaction, user: User) -> dict | None:
    cfg = await repository.get_boss_config(user.id)
    if not cfg:
        await ctx.response.send_message(await i18n.t(ctx.user.id, "pokemon.commands.boss.not_set_up", user=user.mention, cmd_mention=cmd_mention('pokeboss set')), ephemeral=True)
    return cfg


async def _error_text(user_id: int, errors: list[str]) -> str:
    lang = await i18n.get_user_language(user_id)
    shown = "\n".join(f"• {e}" for e in errors[:12])
    more = "\n" + i18n.tr(lang, "pokemon.commands.boss.reward_errors_more", count=len(errors) - 12) if len(errors) > 12 else ""
    return i18n.tr(lang, "pokemon.commands.boss.reward_errors", errors=shown, more=more)[:1900]


async def _rule_autocomplete(ctx: Interaction, current: str) -> list[Choice[str]]:
    user = getattr(ctx.namespace, "user", None)
    if user is None:
        return []

    rules, _ = boss_rewards.parse_document(await repository.get_boss_rewards_doc(user.id))
    return [Choice(name=r["id"][:100], value=r["id"]) for r in rules
            if isinstance(r, dict) and current.lower() in str(r.get("id", "")).lower()][:25]


@boss_reward_group.command(name="show", description="[Owner] Show a boss's reward rules")
@is_owner()
async def reward_show(ctx: Interaction, user: User):
    if not await _require_boss(ctx, user):
        return

    doc = await repository.get_boss_rewards_doc(user.id)
    pretty = dumps(loads(doc), indent=2, ensure_ascii=False)
    if len(pretty) < 1800:
        await ctx.response.send_message(f"```json\n{pretty}\n```", ephemeral=True)
    else:
        await ctx.response.send_message(file=File(BytesIO(pretty.encode()), "rewards.json"), ephemeral=True)


@boss_reward_group.command(name="set", description="[Owner] Replace a boss's reward rules with a JSON document")
@app_commands.describe(user="The boss", file="A .json file with the reward document", json="...or paste the JSON here")
@is_owner()
async def reward_set(ctx: Interaction, user: User, file: Attachment | None = None, json: str | None = None):
    if not await _require_boss(ctx, user):
        return
    if (file is None) == (json is None):
        await ctx.response.send_message(await i18n.t(ctx.user.id, "pokemon.commands.boss.reward_need_file_or_json", cmd_mention=cmd_mention('pokeboss reward template')), ephemeral=True)
        return

    text = json if json is not None else (await file.read()).decode("utf-8", "replace")
    rules, errors = boss_rewards.parse_document(text, lang=await i18n.get_user_language(ctx.user.id))
    if errors:
        await ctx.response.send_message(await _error_text(ctx.user.id, errors), ephemeral=True)
        return

    await repository.set_boss_rewards_doc(user.id, dumps({"rules": rules}))
    await ctx.response.send_message(await i18n.t(ctx.user.id, "pokemon.commands.boss.reward_saved.one" if len(rules) == 1 else "pokemon.commands.boss.reward_saved.other", count=len(rules), user=user.mention), ephemeral=True)


@boss_reward_group.command(name="add", description="[Owner] Add (or replace, by id) a single reward rule")
@app_commands.describe(user="The boss", rule="One rule as a JSON object")
@is_owner()
async def reward_add(ctx: Interaction, user: User, rule: str):
    if not await _require_boss(ctx, user):
        return

    try:
        new_rule = loads(rule)
    except ValueError as e:
        await ctx.response.send_message(await i18n.t(ctx.user.id, "pokemon.commands.boss.invalid_json", e=e), ephemeral=True)
        return

    existing, _ = boss_rewards.parse_document(await repository.get_boss_rewards_doc(user.id))
    replaced = isinstance(new_rule, dict) and any(r.get("id") == new_rule.get("id") for r in existing)
    merged = [r for r in existing if not (isinstance(new_rule, dict) and r.get("id") == new_rule.get("id"))] + [new_rule]
    rules, errors = boss_rewards.parse_document({"rules": merged}, lang=await i18n.get_user_language(ctx.user.id))
    if errors:
        await ctx.response.send_message(await _error_text(ctx.user.id, errors), ephemeral=True)
        return

    await repository.set_boss_rewards_doc(user.id, dumps({"rules": rules}))
    await ctx.response.send_message(await i18n.t(ctx.user.id, "pokemon.commands.boss.reward_rule_replaced" if replaced else "pokemon.commands.boss.reward_rule_added", rule=new_rule['id'], count=len(rules)), ephemeral=True)


@boss_reward_group.command(name="remove", description="[Owner] Remove one reward rule")
@app_commands.autocomplete(rule_id=_rule_autocomplete)
@is_owner()
async def reward_remove(ctx: Interaction, user: User, rule_id: str):
    if not await _require_boss(ctx, user):
        return

    rules, _ = boss_rewards.parse_document(await repository.get_boss_rewards_doc(user.id))
    kept = [r for r in rules if r.get("id") != rule_id]
    if len(kept) == len(rules):
        await ctx.response.send_message(await i18n.t(ctx.user.id, "pokemon.commands.boss.no_such_rule", rule_id=rule_id), ephemeral=True)
        return

    await repository.set_boss_rewards_doc(user.id, dumps({ "rules": kept }))
    await ctx.response.send_message(await i18n.t(ctx.user.id, "pokemon.commands.boss.reward_rule_removed", rule_id=rule_id), ephemeral=True)


@boss_reward_group.command(name="clear", description="[Owner] Remove every reward rule from a boss")
@is_owner()
async def reward_clear(ctx: Interaction, user: User):
    if not await _require_boss(ctx, user):
        return

    await repository.set_boss_rewards_doc(user.id, dumps({ "rules": [] }))
    await ctx.response.send_message(await i18n.t(ctx.user.id, "pokemon.commands.boss.reward_cleared", user=user.mention), ephemeral=True)


@boss_reward_group.command(name="template", description="[Owner] Get an example reward document and a list of the facts you can test")
@is_owner()
async def reward_template(ctx: Interaction):
    lang = await i18n.get_user_language(ctx.user.id)
    facts = "\n".join(f"`{name}` ({kind}): {boss_rewards.fact_description(name, lang)}" for name, (kind, _) in boss_rewards.FACTS.items())
    embed = Embed(title=i18n.tr(lang, "pokemon.commands.boss.reward_template.title"), color=0x3B0000,
                  description=i18n.tr(lang, "pokemon.commands.boss.reward_template.body", facts=facts)[:4000])
    await ctx.response.send_message(embed=embed, file=File(BytesIO(dumps(_TEMPLATE, indent=2).encode()), "boss-rewards-example.json"), ephemeral=True)


@boss_reward_group.command(name="claims", description="[Owner] See who has already claimed a boss's limited rewards")
@app_commands.autocomplete(rule_id=_rule_autocomplete)
@is_owner()
async def reward_claims(ctx: Interaction, user: User, rule_id: str | None = None):
    rows = await repository.list_boss_claims(user.id, rule_id)
    if not rows:
        await ctx.response.send_message(await i18n.t(ctx.user.id, "pokemon.commands.boss.no_claims"), ephemeral=True)
        return

    lang = await i18n.get_user_language(ctx.user.id)
    lines = [i18n.tr(lang, "pokemon.commands.boss.claim_line", rule_id=r['rule_id'], claimer=r['claimer_id'], claims=r['claims'], last=r['last_claimed_at'][:10]) for r in rows]
    await ctx.response.send_message("\n".join(lines)[:1900], ephemeral=True, allowed_mentions=AllowedMentions.none())


@boss_reward_group.command(name="resetclaims", description="[Owner] Let a limited reward be earned again")
@app_commands.describe(trainer="Only reset this trainer's claim (default: everyone's)")
@app_commands.autocomplete(rule_id=_rule_autocomplete)
@is_owner()
async def reward_resetclaims(ctx: Interaction, user: User, rule_id: str, trainer: User | None = None):
    n = await repository.reset_boss_claims(user.id, rule_id, trainer.id if trainer else None)
    await ctx.response.send_message(await i18n.t(ctx.user.id, "pokemon.commands.boss.claims_cleared.one" if n == 1 else "pokemon.commands.boss.claims_cleared.other", count=n, rule_id=rule_id), ephemeral=True)


@boss_reward_group.command(name="markclaimed", description="[Owner] Record that someone already claimed a limited reward")
@app_commands.autocomplete(rule_id=_rule_autocomplete)
@is_owner()
async def reward_markclaimed(ctx: Interaction, user: User, rule_id: str, trainer: User):
    await repository.claim_boss_reward(user.id, rule_id, trainer.id, scope="trainer", max_claims=None, per_days=None)
    await ctx.response.send_message(await i18n.t(ctx.user.id, "pokemon.commands.boss.reward_claim_marked", rule_id=rule_id, trainer=trainer.mention), ephemeral=True, allowed_mentions=AllowedMentions.none())


@boss_group.command(name="claim", description="Re-send any boss prize you haven't picked up yet")
async def boss_claim(ctx: Interaction):
    rows = [r for r in await repository.get_pending_boss_rewards() if r["trainer_id"] == ctx.user.id]
    if not rows:
        await ctx.response.send_message(await i18n.t(ctx.user.id, "pokemon.commands.boss.no_unclaimed_prizes"), ephemeral=True)
        return

    await ctx.response.send_message(await i18n.t(ctx.user.id, "pokemon.commands.boss.unclaimed.one" if len(rows) == 1 else "pokemon.commands.boss.unclaimed.other", count=len(rows)), ephemeral=True)
    for row in rows[:5]:
        view = boss_rewards.view_for_pending(row)
        if view is not None:
            cfg = await repository.get_boss_config(row["boss_user_id"])
            name = (cfg or {}).get("display_name", "a boss")
            await ctx.followup.send(await i18n.t(ctx.user.id, "pokemon.commands.boss.prize_from", name=name), view=view, ephemeral=True)


async def setup(bot) -> None:
    pass
