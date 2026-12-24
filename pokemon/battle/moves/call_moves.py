from __future__ import annotations
from typing import TYPE_CHECKING

from json import loads
from random import choice

from config import DATA_DIR

from ..context import MoveContext
from ..move import Move, SelfMove
from ..registry import register_move
from ..volatile import Encore
from ..text import bt
from ..move_spec import MoveCategory
import random

if TYPE_CHECKING:
    from collections.abc import Sequence
    from ..context import Context
    from ..battler import Battler

_DATA: dict | None = None


def _data(gen: int) -> dict:
    global _DATA
    if _DATA is None:
        raw = loads((DATA_DIR / "call_move_data.json").read_text(encoding="utf-8"))
        _DATA = { int(g): { k: (v if k in ("metronome_pool", "type_order") else frozenset(v)) for k, v in d.items() } for g, d in raw.items() }
    return _DATA[max(1, min(9, gen))]


def _is_real_move(ctx: Context, slug: str) -> bool:
    try:
        ctx.engine.moves.spec(slug)
    except KeyError:
        return False
    return True


def _failed(ctx: Context) -> None:
    ctx.log(bt("common.but_failed"))


async def _call(ctx: MoveContext, slug: str, targets: Sequence[Battler] = ()) -> None:
    ctx.called_move_used = True
    await ctx.engine._use_called_move(ctx, ctx.user, slug, targets)


@register_move("metronome")
class MetronomeMove(Move):
    async def get_targets(self, ctx: MoveContext) -> list:
        return [ctx.user]

    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        gen = ctx.ruleset.number
        pool = list(_data(gen)["metronome_pool"])
        if gen in (3, 4):
            d = _data(gen)
            known = {s.move_slug for s in ctx.user.moves.slots} if gen == 4 else set()
            pool = [m for m in pool if m not in known and not (ctx.field.gravity and m in d["gravity"])]
        if not pool:
            _failed(ctx)
            return
        await _call(ctx, choice(pool))


@register_move("nature-power")
class NaturePowerMove(Move):
    async def get_targets(self, ctx: MoveContext) -> list:
        if ctx.ruleset.number <= 5:
            return [ctx.user]
        return await super().get_targets(ctx)

    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        gen = ctx.ruleset.number
        if gen <= 5:
            slug = {3: "swift", 4: "tri-attack", 5: "earthquake"}.get(gen, "swift")
            await _call(ctx, slug)
            return
        slug = { "electric": "thunderbolt", "grassy": "energy-ball", "misty": "moonblast", "psychic": "psychic" }.get(ctx.field.terrain or "", "tri-attack")
        await _call(ctx, slug, [target])


@register_move("sleep-talk")
class SleepTalkMove(Move):
    def can_use_while_asleep(self) -> bool:
        return True

    async def get_targets(self, ctx: MoveContext) -> list:
        return [ctx.user]

    async def on_try_use(self, ctx: MoveContext) -> str | None:
        user = ctx.user
        if user.vitals.status != "sleep" and user.effective_ability() != "comatose":
            return bt("common.but_failed")
        if ctx.ruleset.number == 4:
            if user.has(Encore):
                return bt("common.but_failed")
        return None

    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        d = _data(ctx.ruleset.number)
        slots = [s for s in ctx.user.moves.slots if s.move_slug and s.move_slug not in d["nosleeptalk"] and s.move_slug not in d["charge"]]
        if not slots:
            _failed(ctx)
            return
        chosen = choice(slots)
        if ctx.ruleset.number == 3 and chosen.pp <= 0:
            ctx.log(bt("moves.call_moves.user_has_no_pp", user=ctx.user.name, spec=ctx.engine.moves.spec(chosen.move_slug).display_name))
            return
        await _call(ctx, chosen.move_slug)


@register_move("copycat")
class CopycatMove(Move):
    async def get_targets(self, ctx: MoveContext) -> list:
        return [ctx.user]

    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        last = ctx.engine.last_move_global
        if last is None:
            return
        d = _data(ctx.ruleset.number)
        generated = ctx.engine.last_move_global_powered == "z" or not _is_real_move(ctx, last)
        if generated or last in d["failcopycat"] or (ctx.ruleset.number == 4 and ctx.field.gravity and last in d["gravity"]):
            _failed(ctx)
            return
        await _call(ctx, last)


_NO_MIRROR_GEN3 = frozenset({
    "assist", "curse", "doom-desire", "focus-punch", "future-sight", "magic-coat",
    "metronome", "mimic", "mirror-move", "nature-power", "psych-up", "role-play",
    "sketch", "sleep-talk", "spikes", "spit-up", "taunt", "teeter-dance", "transform"
})
_NO_MIRROR_GEN4 = frozenset({
    "acupressure", "aromatherapy", "assist", "chatter", "copycat", "counter",
    "curse", "doom-desire", "feint", "focus-punch", "future-sight", "gravity",
    "hail", "haze", "heal-bell", "helping-hand", "light-screen", "lucky-chant",
    "magic-coat", "me-first", "metronome", "mimic", "mirror-coat", "mirror-move",
    "mist", "mud-sport", "nature-power", "perish-song", "psych-up", "rain-dance",
    "reflect", "role-play", "safeguard", "sandstorm", "sketch", "sleep-talk",
    "snatch", "spikes", "spit-up", "stealth-rock", "struggle", "sunny-day",
    "tailwind", "toxic-spikes", "transform", "water-sport"
})


@register_move("mirror-move")
class MirrorMoveMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        if ctx.ruleset.number <= 4:
            hits = getattr(ctx.user, "attacked_by", None)
            if not hits:
                _failed(ctx)
                return
            source, slug = hits[-1]
            no_mirror = _NO_MIRROR_GEN3 if ctx.ruleset.number == 3 else _NO_MIRROR_GEN4
            if (not source.last_move_slug or slug in no_mirror
                    or slug not in {s.move_slug for s in source.moves.slots}):
                _failed(ctx)
                return
            await _call(ctx, slug)
            return
        last = target.last_move_slug
        if not last or target.last_move_powered or last not in _data(ctx.ruleset.number)["mirror"]:
            _failed(ctx)
            return
        await _call(ctx, last, [target])


_NO_INSTRUCT = frozenset({
    "assist", "bide", "celebrate", "copycat", "focus-punch", "ice-ball", "instruct", "kings-shield", "me-first",
    "metronome", "mimic", "mirror-move", "nature-power", "obstruct", "outrage", "rollout", "shell-trap", "sketch",
    "sleep-talk", "spiky-shield", "struggle", "thrash", "transform", "petal-dance", "dynamax-cannon", "beak-blast", "hold-hands"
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
    "uproar", "sky-drop", "spiky-shield", "kings-shield", "baneful-bunker", "spotlight", "magic-coat", "hold-hands"
})


@register_move("assist")
class AssistMove(SelfMove):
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
