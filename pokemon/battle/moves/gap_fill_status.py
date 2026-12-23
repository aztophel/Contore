# TODO: move these into proper files

from __future__ import annotations
from typing import TYPE_CHECKING

import json
import math
import random
from dataclasses import dataclass, replace

from ..basic_move import BasicMove
from ..context import MoveContext
from ..move import Move
from config import DATA_DIR
from ..move_spec import DRAIN_HEAL, LEECH_SEED_HEAL, REVIVAL_PIVOT, WISH_HEAL, Z_POWER_HEAL, MoveCategory
from ..registry import register_move
from ..status import inflict_status
from ..text import bt
from ..volatile import Substitute
from ..volatile_base import Volatile
from .call_moves import _data
from .ability_moves import _give_ability
from .misc_status import _failed
from ..abilities.field_effects import set_weather, weather_duration
from .field_effects import _FieldMove
from .protect import _protect_move

if TYPE_CHECKING:
    from ..battler import Battler


class _SelfMove(Move):
    async def get_targets(self, ctx: MoveContext) -> list:
        return [ctx.user]


@dataclass
class MagicCoatActive(Volatile):
    slug: str = "magic-coat"

    async def on_bounce_move(self, ctx: MoveContext, owner: Battler) -> bool | None:
        if owner in ctx.targets and ctx.move.category is MoveCategory.STATUS and not ctx.is_bounced:
            return True
        return None

    async def on_end_turn(self, ctx, owner: Battler) -> None:
        owner.remove(MagicCoatActive, ctx.engine.events)


@register_move("magic-coat")
class MagicCoatMove(_SelfMove):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        ctx.user.add(MagicCoatActive(), ctx.engine.events)
        ctx.log(bt("moves.gap_fill.magic_coat_shrouded", user=ctx.user.name))


@dataclass
class SnatchActive(Volatile):
    slug: str = "snatch"

    async def on_end_turn(self, ctx, owner: Battler) -> None:
        owner.remove(SnatchActive, ctx.engine.events)


_SNATCHABLE: frozenset[str] | None = None


def is_snatchable(slug: str) -> bool:
    global _SNATCHABLE
    if _SNATCHABLE is None:
        _SNATCHABLE = frozenset(json.loads((DATA_DIR / "snatch_moves.json").read_text(encoding="utf-8")))
    return slug in _SNATCHABLE


@register_move("snatch")
class SnatchMove(_SelfMove):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        ctx.user.add(SnatchActive(), ctx.engine.events)
        ctx.log(bt("moves.gap_fill.snatch_waiting", user=ctx.user.name))


@register_move("spite")
class SpiteMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        slug = target.last_move_slug
        slot = next((s for s in target.moves.slots if s.move_slug == slug), None) if slug else None
        if slot is None or slot.pp <= 0 or target.last_move_powered == "z":
            _failed(ctx)
            return
        amount = 4 if ctx.ruleset.number >= 4 else random.randint(2, 5)
        slot.pp = max(0, slot.pp - amount)
        ctx.log(bt("moves.gap_fill.spite_reduced", target=target.name, move=ctx.engine.moves.spec(slot.move_slug).display_name, amount=min(amount, slot.pp + amount)))


_NO_MIMIC = frozenset({
    "chatter", "mimic", "sketch", "struggle", "transform", "metronome", "me-first", "mirror-move", "nature-power",
    "assist", "copycat", "sleep-talk", "sketch", "counter", "mirror-coat", "encore"
})


@register_move("mimic")
class MimicMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        user = ctx.user
        slug = target.last_move_slug
        mine = [s.move_slug for s in user.moves.slots]
        if (not slug or target.last_move_powered or slug in _NO_MIMIC or slug in mine or "mimic" not in mine or user.mimic_backup is not None
                or target.is_semi_invulnerable() or slug.startswith(("max-", "g-max-"))):
            _failed(ctx)
            return
        try:
            spec = ctx.engine.moves.spec(slug)
        except KeyError:
            _failed(ctx)
            return
        index = mine.index("mimic")
        old = user.moves.slots[index]
        user.mimic_backup = (index, old)
        pp = spec.pp if ctx.ruleset.number >= 5 else min(5, spec.pp)
        user.moves.slots[index] = replace(old, move_slug=slug, pp=pp, max_pp=pp)
        ctx.log(bt("moves.gap_fill.mimic_learned", user=user.name, move=spec.display_name))


@register_move("sketch")
class SketchMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        user = ctx.user
        slug = target.last_move_slug
        mine = [s.move_slug for s in user.moves.slots]
        if not slug or target.last_move_powered or slug in ("sketch", "struggle", "chatter") or slug in mine and slug != "sketch" or "sketch" not in mine:
            _failed(ctx)
            return
        try:
            spec = ctx.engine.moves.spec(slug)
        except KeyError:
            _failed(ctx)
            return
        index = mine.index("sketch")
        user.moves.slots[index] = replace(user.moves.slots[index], move_slug=slug, pp=spec.pp, max_pp=spec.pp)
        ctx.log(bt("moves.gap_fill.sketched", user=user.name, move=spec.display_name))


@dataclass
class LockedOn(Volatile):
    target_id: object = None
    turns: int = 2
    slug: str = "lock-on"

    async def on_check_accuracy(self, ctx: MoveContext, owner: Battler) -> bool | None:
        if owner is ctx.user and any(t.id == self.target_id for t in ctx.targets):
            return True
        return None

    async def on_end_turn(self, ctx, owner: Battler) -> None:
        self.turns -= 1
        if self.turns <= 0:
            owner.remove(LockedOn, ctx.engine.events)


@register_move("lock-on")
@register_move("mind-reader")
class LockOnMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        ctx.user.add(LockedOn(target_id=target.id), ctx.engine.events)
        ctx.log(bt("moves.gap_fill.took_aim", user=ctx.user.name, target=target.name))


@dataclass
class PowderActive(Volatile):
    slug: str = "powder"

    async def on_ability_before_move(self, ctx: MoveContext, owner: Battler) -> bool | None:
        if ctx.user is not owner or (ctx.move_type or ctx.move.spec.type_name) != "Fire":
            return None
        ctx.battle.engine.log.append(bt("moves.gap_fill.powder_exploded", user=owner.name))
        if owner.effective_ability() != "magic-guard":
            owner.vitals.hp = max(0, owner.vitals.hp - max(1, owner.vitals.max_hp // 4))
            if owner.fainted:
                ctx.battle.engine.log.append(bt("common.user_fainted", user=owner.name))
        return True

    async def on_end_turn(self, ctx, owner: Battler) -> None:
        owner.remove(PowderActive, ctx.engine.events)


@register_move("powder")
class PowderMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        immune = ("Grass" in target.effective_types() and ctx.ruleset.number >= 6) or target.effective_ability() == "overcoat" \
            or target.effective_item() == "Safety Goggles"
        if immune or target.has(PowderActive):
            _failed(ctx)
            return
        target.add(PowderActive(), ctx.engine.events)
        ctx.log(bt("moves.gap_fill.covered_in_powder", target=target.name))


@dataclass
class ElectrifyActive(Volatile):
    slug: str = "electrify"

    async def on_modify_move_type(self, ctx: MoveContext, owner: Battler, move_type: str) -> str | None:
        return "Electric" if ctx.user is owner else None

    async def on_end_turn(self, ctx, owner: Battler) -> None:
        owner.remove(ElectrifyActive, ctx.engine.events)


@register_move("electrify")
class ElectrifyMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        if target.acted_this_turn or target.has(ElectrifyActive):
            _failed(ctx)
            return
        target.add(ElectrifyActive(), ctx.engine.events)
        ctx.log(bt("moves.gap_fill.electrified", target=target.name))


HEAL_BLOCK_TURNS = 5
PSYCHIC_NOISE_HEAL_BLOCK_TURNS = 2
HEAL_BLOCK_GEN4_CAUSES = frozenset({ DRAIN_HEAL, LEECH_SEED_HEAL, WISH_HEAL })
_HEAL_BLOCK_MOVES: dict[int, frozenset[str]] | None = None


def _heal_block_moves(gen: int) -> frozenset[str]:
    global _HEAL_BLOCK_MOVES
    if _HEAL_BLOCK_MOVES is None:
        raw = json.loads((DATA_DIR / "heal_block_moves.json").read_text(encoding="utf-8"))
        _HEAL_BLOCK_MOVES = { int(g): frozenset(moves) for g, moves in raw.items() }
    return _HEAL_BLOCK_MOVES[max(4, min(9, gen))]


@dataclass
class HealBlocked(Volatile):
    turns: int = HEAL_BLOCK_TURNS
    slug: str = "heal-block"
    residual_order = (20, 0)
    residual_order_gen4 = (10, 17)

    def blocks_heal(self, cause: str | None, generation: int | None) -> bool:
        if cause == Z_POWER_HEAL:
            return False
        if generation is not None and generation <= 4:
            return cause in HEAL_BLOCK_GEN4_CAUSES
        return True

    async def on_end_turn(self, ctx, owner: Battler) -> None:
        self.turns -= 1
        if self.turns <= 0:
            owner.remove(HealBlocked, ctx.engine.events)
            ctx.log(bt("moves.gap_fill.heal_block_ended", target=owner.name))


@register_move("heal-block")
class HealBlockMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        if target.has(HealBlocked):
            _failed(ctx)
            return
        target.add(HealBlocked(), ctx.engine.events)
        ctx.log(bt("moves.gap_fill.heal_blocked", target=target.name))


@register_move("psychic-noise")
class PsychicNoiseMove(BasicMove):
    async def on_secondary_effect(self, ctx: MoveContext, target: Battler) -> None:
        await super().on_secondary_effect(ctx, target)
        if target.fainted or target.has(HealBlocked) or not ctx.hits_on_target:
            return
        if await ctx.events.first("on_suppress_secondary_effect", ctx):
            return
        target.add(HealBlocked(turns=PSYCHIC_NOISE_HEAL_BLOCK_TURNS), ctx.engine.events)
        ctx.log(bt("moves.gap_fill.heal_blocked", target=target.name))


def heal_blocked_move(battler: Battler, slug: str, gen: int) -> bool:
    return battler.has(HealBlocked) and slug in _heal_block_moves(gen)


@register_move("psycho-shift")
class PsychoShiftMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        user = ctx.user
        status = user.vitals.status
        if not status or target.vitals.status:
            _failed(ctx)
            return
        if not await inflict_status(ctx, target, status, from_foe=False):
            _failed(ctx)
            return
        user.vitals.status, user.vitals.status_turns, user.vitals.toxic_counter = None, 0, 0
        ctx.log(bt("moves.gap_fill.status_shifted", user=user.name))


@register_move("purify")
class PurifyMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        if not target.vitals.status:
            _failed(ctx)
            return
        target.vitals.status, target.vitals.status_turns, target.vitals.toxic_counter = None, 0, 0
        ctx.log(bt("moves.gap_fill.status_cured", target=target.name))
        if not ctx.user.fainted and ctx.user is not target:
            healed = ctx.user.heal((ctx.user.vitals.max_hp + 1) // 2)
            if healed:
                ctx.log(bt("moves.gap_fill.user_healed", user=ctx.user.name, hp=healed))


@register_move("speed-swap")
class SpeedSwapMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        from ..battler import _PowerSplitOverride
        user = ctx.user
        mine, theirs = int(user._raw_stat("spe")), int(target._raw_stat("spe"))
        user.ensure(_PowerSplitOverride, _PowerSplitOverride).values["spe"] = theirs
        target.ensure(_PowerSplitOverride, _PowerSplitOverride).values["spe"] = mine
        ctx.log(bt("moves.gap_fill.speeds_swapped", user=user.name, target=target.name))


@register_move("doodle")
class DoodleMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        theirs = target.identity.ability_slug
        user = ctx.user
        if user.identity.ability_slug == theirs or not await _give_ability(ctx, user, theirs):
            _failed(ctx)
            return
        ally = next((b for b in user.side.active if b is not None and b is not user and not b.fainted), None) if user.side else None
        if ally is not None:
            await _give_ability(ctx, ally, theirs)


_NO_INSTRUCT = frozenset({
    "assist", "bide", "celebrate", "copycat", "focus-punch", "ice-ball", "instruct", "kings-shield", "me-first",
    "metronome", "mimic", "mirror-move", "nature-power", "obstruct", "outrage", "rollout", "shell-trap", "sketch",
    "sleep-talk", "spiky-shield", "struggle", "thrash", "transform", "petal-dance", "dynamax-cannon", "beak-blast"
})


@register_move("instruct")
class InstructMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        slug = target.last_move_slug
        slot = next((s for s in target.moves.slots if s.move_slug == slug), None) if slug else None
        if (slug is None or target.last_move_powered or slug in _NO_INSTRUCT or slug.startswith(("max-", "g-max-")) or slot is None or slot.pp <= 0
                or target.fainted):
            _failed(ctx)
            return
        ctx.log(bt("moves.gap_fill.instructed", user=ctx.user.name, target=target.name))
        foe_side = ctx.battle.field.other_side(target.side)
        targets = [b for b in foe_side.active if b is not None and not b.fainted][:1]
        slot.pp -= 1
        await ctx.engine._use_called_move(ctx, target, slug, targets=targets)


_NO_ME_FIRST = frozenset({ "chatter", "counter", "covet", "focus-punch", "me-first", "metal-burst", "mirror-coat", "struggle", "thief" })


@register_move("me-first")
class MeFirstMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        action = ctx.engine._queued.get(id(target))
        slug = getattr(action, "move_slug", None)
        if slug is None or target.acted_this_turn or slug in _NO_ME_FIRST or getattr(action, "gimmick", None) == "z" or target.dynamax_turns:
            _failed(ctx)
            return
        spec = ctx.engine.moves.spec(slug)
        if spec.category is MoveCategory.STATUS:
            _failed(ctx)
            return
        await ctx.engine._use_called_move(ctx, ctx.user, slug, targets=[target], me_first=True)


_NO_ASSIST = frozenset({
    "assist", "belch", "bestow", "bounce", "chatter", "circle-throw", "copycat", "counter", "covet", "destiny-bond", "detect",
    "dig", "dive", "dragon-tail", "endure", "feint", "fly", "focus-punch", "follow-me", "helping-hand", "me-first",
    "metronome", "mimic", "mirror-coat", "mirror-move", "nature-power", "phantom-force", "protect", "rage-powder",
    "shadow-force", "sketch", "sleep-talk", "snatch", "struggle", "switcheroo", "thief", "transform", "trick",
    "uproar", "sky-drop", "spiky-shield", "kings-shield", "baneful-bunker", "spotlight", "magic-coat"
})


@register_move("assist")
class AssistMove(_SelfMove):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        user = ctx.user
        pool: list[str] = []
        for mate in (user.side.roster if user.side else []):
            if mate is user:
                continue
            pool += [s.move_slug for s in mate.moves.slots
                     if s.move_slug not in _NO_ASSIST and not s.move_slug.startswith(("max-", "g-max-"))]
        if not pool:
            _failed(ctx)
            return
        slug = random.choice(pool)
        await ctx.engine._use_called_move(ctx, user, slug)


@register_move("revival-blessing")
class RevivalBlessingMove(_SelfMove):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        user = ctx.user
        if user.side is None or not user.side.fainted_bench() or user not in user.side.active:
            _failed(ctx)
            return
        ctx.engine._pending_pivot = { "user": user, "kind": REVIVAL_PIVOT }


@register_move("shed-tail")
class ShedTailMove(_SelfMove):
    async def on_try_use(self, ctx: MoveContext) -> str | None:
        user = ctx.user
        if user.has(Substitute) or user.side is None or not user.side.alive_bench() or user.vitals.hp <= math.ceil(user.vitals.max_hp / 2):
            return bt("common.but_failed")
        return None

    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        user = ctx.user
        user.vitals.hp -= math.ceil(user.vitals.max_hp / 2)
        ctx.engine._shed_tail_hp = math.ceil(user.vitals.max_hp / 4)
        ctx.log(bt("moves.gap_fill.shed_tail", user=user.name))


@register_move("chilly-reception")
class ChillyReceptionMove(_FieldMove):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        ctx.log(bt("moves.gap_fill.chilly_reception", user=ctx.user.name))
        if set_weather(ctx.field, "snow", ctx.user, weather_duration("snow", ctx.user)):
            ctx.log(bt("weather.start.snow"))


@dataclass
class FairyLockActive(Volatile):
    turns: int = 2
    traps_switching: bool = True
    slug: str = "fairy-lock"

    async def on_end_turn(self, ctx, owner: Battler) -> None:
        self.turns -= 1
        if self.turns <= 0:
            owner.remove(FairyLockActive, ctx.engine.events)


@register_move("fairy-lock")
class FairyLockMove(Move):
    async def get_targets(self, ctx: MoveContext) -> list:
        return [ctx.user]

    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        field = ctx.field
        if any(b.has(FairyLockActive) for b in field.all_battlers()):
            _failed(ctx)
            return
        for b in field.all_battlers():
            if not b.fainted:
                b.add(FairyLockActive(), ctx.engine.events)
        ctx.log(bt("moves.gap_fill.fairy_lock", user=ctx.user.name))


@dataclass
class GrudgeActive(Volatile):
    slug: str = "grudge"

    async def on_faint(self, ctx, owner: Battler) -> None:
        killer = owner.last_damage_from
        slug = killer.last_move_slug if killer is not None else None
        slot = next((s for s in killer.moves.slots if s.move_slug == slug), None) if slug else None
        if killer is not None and slot is not None and owner.last_damage_turn == ctx.engine.turn_number:
            slot.pp = 0
            ctx.log(bt("moves.gap_fill.grudge", killer=killer.name, move=ctx.engine.moves.spec(slug).display_name))


@register_move("grudge")
class GrudgeMove(_SelfMove):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        ctx.user.add(GrudgeActive(), ctx.engine.events)
        ctx.log(bt("moves.gap_fill.grudge_set", user=ctx.user.name))


@dataclass
class DragonCheered(Volatile):
    slug: str = "dragon-cheer"

    async def on_modify_crit_stage(self, ctx: MoveContext, owner: Battler, stage: int) -> int | None:
        if ctx.user is owner:
            return stage + (2 if "Dragon" in owner.effective_types() else 1)
        return None


@register_move("dragon-cheer")
class DragonCheerMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        if target.has(DragonCheered) or target.has(__import__("pokemon.battle.volatile", fromlist=["FocusEnergy"]).FocusEnergy):
            _failed(ctx)
            return
        target.add(DragonCheered(), ctx.engine.events)
        ctx.log(bt("moves.gap_fill.dragon_cheer", target=target.name))


@register_move("spotlight")
class SpotlightMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        from .misc_status import FollowMeActive
        target.add(FollowMeActive(), ctx.engine.events)
        ctx.log(bt("moves.gap_fill.spotlight", target=target.name))


ObstructMove = _protect_move("obstruct", "obstruct")
