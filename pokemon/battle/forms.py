from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from pokemon.commands.display import species_emoji

from ..dex.form_rules import FORM_CHANGE_RULES
from ..dex.species import get_default_repository as _species_repo
from .ability_util import set_ability
from .move_spec import MoveCategory
from .text import bt

if TYPE_CHECKING:
    from .battler import Battler
    from .context import BattleContext
    from .engine import BattleEngine

BASE_FORM = ""

AEGISLASH_ID = 681
MELOETTA_ID = 648


def effective_form_slug(battler: Battler) -> str | None:
    if battler.render_form is not None:
        return battler.render_form or None
    return battler.identity.form_slug


def _rules(battler: Battler, kind: str) -> list[dict]:
    return [r for r in FORM_CHANGE_RULES.get(battler.identity.species_id, []) if r.get("kind") == kind]


def _eligible(battler: Battler) -> bool:
    return not battler.fainted and battler.transformed_into is None and battler.side is not None


def refresh_emoji(battler: Battler) -> None:
    ident = battler.identity
    ident.emoji = str(species_emoji(ident.species_id, ident.shiny, effective_form_slug(battler)))
    battler.form_emoji_dirty = True


def set_battle_form(engine: BattleEngine, battler: Battler, slug: str | None, *, announce: bool = True) -> bool:
    species = _species_repo().get(battler.identity.species_id)
    if species is None or effective_form_slug(battler) == slug:
        return False
    form = species.form(slug) if slug else None
    if slug and form is None:
        return False
    types = list(form.types) if form else list(species.types)
    base_stats = dict(form.base_stats) if form else dict(species.base_stats)
    battler.current_species = { "types": types, "base_stats": base_stats }
    battler.render_form = slug if slug else BASE_FORM
    refresh_emoji(battler)
    if announce:
        if form is not None:
            engine.log.append(bt("forms.battler_changed_form_form", battler=battler.name, form=form.name))
        else:
            engine.log.append(bt("forms.battler_reverted_base_form", battler=battler.name))
    return True


async def reconcile(engine: BattleEngine, battle_ctx: BattleContext, *, end_of_turn: bool = False) -> None:
    for battler in engine.field.all_battlers():
        if not _eligible(battler):
            continue
        cur = effective_form_slug(battler)

        ability = battler.effective_ability()
        rules = FORM_CHANGE_RULES.get(battler.identity.species_id, [])
        lost = next(
            (r for r in rules if r["to_slug"] == cur and r.get("ability") not in (None, ability)
             and r.get("from_slug") != r["to_slug"]), None
        )
        if lost is not None and (lost["kind"] == "weather" or lost.get("below_pct") is not None):
            set_battle_form(engine, battler, lost.get("from_slug"))
            cur = effective_form_slug(battler)
        weather_rules = [r for r in _rules(battler, "weather") if r.get("ability") in (None, ability)]
        if weather_rules:
            weather = (engine.field.weather_for(battler) or "").replace("-", "_")
            target = next((r["to_slug"] for r in weather_rules if weather in r["weathers"]), None)
            if target != cur and (target is not None or any(r["to_slug"] == cur for r in weather_rules)):
                set_battle_form(engine, battler, target)
                cur = effective_form_slug(battler)

        if not end_of_turn:
            continue

        v = battler.vitals
        pct = v.hp / v.max_hp if v.max_hp > 0 else 0.0
        for rule in _rules(battler, "hp_threshold"):
            if rule["from_slug"] != cur or rule.get("ability") not in (None, ability):
                continue
            below, above = rule.get("below_pct"), rule.get("above_pct")
            if (below is not None and pct <= below) or (above is not None and pct > above):
                set_battle_form(engine, battler, rule["to_slug"])
                break

        cur = effective_form_slug(battler)
        for rule in _rules(battler, "auto_revert"):
            if rule["from_slug"] != cur:
                continue
            lo, hi = rule.get("hour_range", (0, 24))
            if not (lo <= datetime.now().hour < hi) or v.status in rule.get("revert_on_status", ()):
                set_battle_form(engine, battler, rule["to_slug"])
                break


async def primal_reversion(engine: BattleEngine, battle_ctx: BattleContext, battler: Battler) -> bool:
    ident = battler.identity
    if battler.permanent_form or battler.mega_evolved or not _eligible(battler):
        return False
    rule = next(
        (r for r in _rules(battler, "held_item") if r.get("battle_only")
         and r["item"] == ident.held_item and r["from_slug"] == effective_form_slug(battler)), None
    )
    if rule is None:
        return False

    species = _species_repo().get(ident.species_id)
    form = species.form(rule["to_slug"]) if species else None
    if form is None:
        return False

    engine.log.append(bt("forms.battler_primal_reversion_reverted", battler=battler.name))
    set_battle_form(engine, battler, form.slug, announce=False)
    battler.permanent_form = True
    if form.abilities:
        set_ability(battle_ctx, battler, form.abilities[0].name)
    return True


async def before_move(engine: BattleEngine, user: Battler, move) -> None:
    if user.identity.species_id != AEGISLASH_ID or user.effective_ability() != "stance-change" or not _eligible(user):
        return
    cur = effective_form_slug(user)
    if move.slug == "kings-shield":
        if cur == "aegislash-blade":
            set_battle_form(engine, user, None, announce=False)
            engine.log.append(bt("forms.user_changed_shield_forme", user=user.name))
    elif move.category is not MoveCategory.STATUS and cur != "aegislash-blade":
        set_battle_form(engine, user, "aegislash-blade", announce=False)
        engine.log.append(bt("forms.user_changed_blade_forme", user=user.name))


async def after_move(engine: BattleEngine, user: Battler, move) -> None:
    if move.slug != "relic-song" or user.identity.species_id != MELOETTA_ID or not _eligible(user):
        return
    if effective_form_slug(user) == "meloetta-pirouette":
        set_battle_form(engine, user, None)
    else:
        set_battle_form(engine, user, "meloetta-pirouette")
