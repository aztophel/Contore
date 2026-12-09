from __future__ import annotations

from json import loads
from typing import TYPE_CHECKING

from config import DATA_DIR

from .battler import Battler
from .context import MoveContext
from .items import is_unstealable
from .move_spec import MoveFlag
from .volatile_base import GastroAcid

if TYPE_CHECKING:
    from .field import Field
    from .context import Context

MOLD_BREAKER_SLUGS: frozenset[str] = frozenset({
    "mold-breaker", "teravolt", "turboblaze"
})

MOLD_BREAKER_SUPPRESSED: frozenset[str] = frozenset({
    "battle-armor", "big-pecks", "bulletproof", "clear-body", "contrary",
    "damp", "dry-skin", "filter", "flash-fire", "flower-gift", "flower-veil",
    "fur-coat", "grass-pelt", "heatproof", "heavy-metal", "hyper-cutter",
    "immunity", "inner-focus", "insomnia", "keen-eye", "leaf-guard",
    "levitate", "light-metal", "lightning-rod", "limber", "magic-bounce",
    "magma-armor", "marvel-scale", "motor-drive", "multiscale", "oblivious",
    "overcoat", "own-tempo", "sand-veil", "sap-sipper", "shell-armor",
    "shield-dust", "simple", "snow-cloak", "solid-rock", "soundproof",
    "sticky-hold", "storm-drain", "sturdy", "suction-cups", "sweet-veil",
    "tangled-feet", "thick-fat", "unaware", "vital-spirit", "volt-absorb",
    "water-absorb", "water-veil", "white-smoke", "wonder-guard", "wonder-skin"
})

ABILITY_CANT_BE_GIVEN: frozenset[str] = frozenset({
    "flower-gift", "forecast", "illusion", "imposter", "trace", "multitype",
    "rks-system", "stance-change", "schooling", "comatose", "shields-down",
    "disguise", "battle-bond", "power-construct", "zen-mode", "power-of-alchemy"
    "receiver",
})

ABILITY_CANT_BE_OVERWRITTEN: frozenset[str] = frozenset({
    "multitype", "rks-system", "schooling", "comatose", "shields-down",
    "disguise", "stance-change", "battle-bond", "power-construct", "zen-mode"
})

WEATHER_SUPPRESSING_SLUGS: frozenset[str] = frozenset({"air-lock", "cloud-nine"})

ABILITY_STATUS_IMMUNITY: dict[str, frozenset[str]] = {
    "immunity": frozenset({"poison", "bad_poison"}),
    "insomnia": frozenset({"sleep"}),
    "vital-spirit": frozenset({"sleep"}),
    "limber": frozenset({"paralysis"}),
    "water-veil": frozenset({"burn"}),
    "magma-armor": frozenset({"freeze"}),
    "own-tempo": frozenset(),
    "sweet-veil": frozenset({"sleep"}),
    "pastel-veil": frozenset({"poison", "bad_poison"}),
    "comatose": frozenset({"sleep", "poison", "bad_poison", "burn", "paralysis", "freeze"})
}

FULL_STAT_DROP_IMMUNITY_SLUGS: frozenset[str] = frozenset({
    "clear-body", "white-smoke", "full-metal-body"
})

PER_STAT_DROP_IMMUNITY: dict[str, str] = {
    "atk": "hyper-cutter",
    "def": "big-pecks",
    "acc": "keen-eye"
}

_ABILITY_FLAGS: dict[str, frozenset[str]] | None = None


def attacker_breaks_mold(ctx: MoveContext) -> bool:
    user = ctx.user
    if user is None:
        return False
    if user.has(GastroAcid):
        return False
    return user.identity.ability_slug in MOLD_BREAKER_SLUGS


def defender_ability_active(ctx: MoveContext, is_attacker_ability: bool) -> bool:
    if not is_attacker_ability:
        return True
    return not attacker_breaks_mold(ctx)


def weather_suppressed(field: Field) -> bool:
    return any(
        b.identity.ability_slug in WEATHER_SUPPRESSING_SLUGS
        for b in field.all_battlers()
    )


def ability_flag(slug: str | None, flag: str) -> bool:
    global _ABILITY_FLAGS
    if _ABILITY_FLAGS is None:
        raw = loads((DATA_DIR / "ability_flags.json").read_text(encoding="utf-8"))
        _ABILITY_FLAGS = {k: frozenset(v) for k, v in raw.items()}
    return bool(slug) and flag in _ABILITY_FLAGS.get(slug, ())


def set_ability(ctx: MoveContext, owner: Battler, new_slug: str) -> None:
    engine = ctx.engine
    registry = engine.abilities
    events = engine.events
    old_slug = owner.identity.ability_slug
    if owner.illusion is not None and new_slug != "illusion":
        owner.illusion = None
        engine.log.append(f"**{owner.name}**'s illusion wore off!")
    if owner._orig_ability_slug is None:
        owner._orig_ability_slug = old_slug
    if old_slug:
        old_instance = registry.get(old_slug)
        owner.remove(type(old_instance), events)
    owner.identity.ability_slug = new_slug
    new_instance = registry.get(new_slug)
    owner.add(new_instance, events)


def lose_held_item(owner: Battler, ctx: MoveContext = None, taken: bool = False) -> None:
    if owner.identity.ability_slug == "unburden":
        owner.unburden_active = True
    item = owner.identity.held_item
    owner.identity.held_item = None
    if ctx is not None:
        ctx.engine.sync_ability_and_item(owner)
    if item and not taken:
        owner.last_item = item
        owner.used_item_this_turn = True
        if ctx is not None:
            _symbiosis(owner, ctx)


def _symbiosis(user: Battler, ctx: MoveContext) -> None:
    if ctx.ruleset.number < 6:
        return
    eng = ctx.engine
    pivot = eng._pending_pivot
    if ctx.ruleset.number >= 7 and pivot is not None and pivot.get("user") is user:
        return
    for ally in ctx.field.allies_of(user):
        if ally.fainted or ally.identity.ability_slug != "symbiosis" or not ally.identity.held_item or user.identity.held_item:
            continue

        gift = ally.identity.held_item
        if is_unstealable(gift):
            continue
        lose_held_item(ally, ctx, taken=True)
        user.identity.held_item = gift
        user.unburden_active = False
        eng.sync_ability_and_item(user)
        ctx.log(f"**{ally.name}** shared its **{gift}** with **{user.name}**!")
        return


async def ally_blocks(ctx: Context, target: Battler, kind: str) -> bool:
    field = ctx.field
    for b in field.side_of(target).active:
        if b is not None and not b.fainted and await b.consult_first("on_ally_block", ctx, target, kind):
            return True
    return False


def makes_contact(ctx: MoveContext) -> bool:
    if not ctx.move.has_flag(MoveFlag.CONTACT):
        return False
    return not (ctx.move.has_flag(MoveFlag.PUNCH) and ctx.user.effective_item() == "Punching Glove")
