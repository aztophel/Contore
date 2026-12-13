from __future__ import annotations

import json
import random

from config import DATA_DIR

from ..context import MoveContext
from ..move import Move
from ..registry import register_move
from ..volatile import Encore
from ..text import bt

_DATA: dict | None = None


def _data(gen: int) -> dict:
    global _DATA
    if _DATA is None:
        raw = json.loads((DATA_DIR / "call_move_data.json").read_text(encoding="utf-8"))
        _DATA = {int(g): {k: (v if k in ("metronome_pool", "type_order") else frozenset(v)) for k, v in d.items()} for g, d in raw.items()}
    return _DATA[max(3, min(9, gen))]


def _failed(ctx) -> None:
    ctx.log(bt("common.but_failed"))


async def _call(ctx: MoveContext, slug: str, targets=()) -> None:
    ctx.called_move_used = True
    await ctx.engine._use_called_move(ctx, ctx.user, slug, targets)


@register_move("metronome")
class MetronomeMove(Move):
    async def get_targets(self, ctx: MoveContext) -> list:
        return [ctx.user]

    async def on_hit(self, ctx: MoveContext, target) -> None:
        gen = ctx.ruleset.number
        pool = list(_data(gen)["metronome_pool"])
        if gen in (3, 4):
            d = _data(gen)
            known = {s.move_slug for s in ctx.user.moves.slots} if gen == 4 else set()
            pool = [m for m in pool if m not in known and not (ctx.field.gravity and m in d["gravity"])]
        if not pool:
            _failed(ctx); return
        await _call(ctx, random.choice(pool))


@register_move("nature-power")
class NaturePowerMove(Move):
    async def get_targets(self, ctx: MoveContext) -> list:
        if ctx.ruleset.number <= 5:
            return [ctx.user]
        return await super().get_targets(ctx)

    async def on_hit(self, ctx: MoveContext, target) -> None:
        gen = ctx.ruleset.number
        if gen <= 5:
            slug = {3: "swift", 4: "tri-attack", 5: "earthquake"}[gen]
            await _call(ctx, slug)
            return
        slug = {"electric": "thunderbolt", "grassy": "energy-ball", "misty": "moonblast", "psychic": "psychic"}.get(ctx.field.terrain, "tri-attack")
        await _call(ctx, slug, [target])


@register_move("sleep-talk")
class SleepTalkMove(Move):
    def can_use_while_asleep(self) -> bool:
        return True

    async def get_targets(self, ctx: MoveContext) -> list:
        return [ctx.user]

    async def on_try_use(self, ctx: MoveContext):
        user = ctx.user
        if user.vitals.status != "sleep" and user.effective_ability() != "comatose":
            return bt("common.but_failed")
        if ctx.ruleset.number == 4:
            if user.has(Encore):
                return bt("common.but_failed")
        return None

    async def on_hit(self, ctx: MoveContext, target) -> None:
        d = _data(ctx.ruleset.number)
        slots = [s for s in ctx.user.moves.slots if s.move_slug and s.move_slug not in d["nosleeptalk"] and s.move_slug not in d["charge"]]
        if not slots:
            _failed(ctx); return
        chosen = random.choice(slots)
        if ctx.ruleset.number == 3 and chosen.pp <= 0:
            ctx.log(bt("moves.call_moves.user_has_no_pp", user=ctx.user.name, spec=ctx.engine.moves.spec(chosen.move_slug).display_name))
            return
        await _call(ctx, chosen.move_slug)


@register_move("copycat")
class CopycatMove(Move):
    async def get_targets(self, ctx: MoveContext) -> list:
        return [ctx.user]

    async def on_hit(self, ctx: MoveContext, target) -> None:
        last = ctx.engine.last_move_global
        if last is None:
            return
        d = _data(ctx.ruleset.number)
        if last in d["failcopycat"] or (ctx.ruleset.number == 4 and ctx.field.gravity and last in d["gravity"]):
            _failed(ctx); return
        await _call(ctx, last)


_NO_MIRROR_GEN3 = frozenset((
    "assist curse doomdesire focuspunch futuresight magiccoat metronome mimic mirrormove naturepower psychup roleplay sketch sleeptalk spikes spitup taunt teeterdance transform").split())
_NO_MIRROR_GEN4 = frozenset((
    "acupressure aromatherapy assist chatter copycat counter curse doomdesire feint focuspunch futuresight gravity hail haze healbell helpinghand lightscreen luckychant magiccoat mefirst "
    "metronome mimic mirrorcoat mirrormove mist mudsport naturepower perishsong psychup raindance reflect roleplay safeguard sandstorm sketch sleeptalk snatch spikes spitup stealthrock "
    "struggle sunnyday tailwind toxicspikes transform watersport").split())


@register_move("mirror-move")
class MirrorMoveMove(Move):
    async def on_hit(self, ctx: MoveContext, target) -> None:
        if ctx.ruleset.number <= 4:
            hits = getattr(ctx.user, "attacked_by", None)
            if not hits:
                _failed(ctx); return
            source, slug = hits[-1]
            no_mirror = _NO_MIRROR_GEN3 if ctx.ruleset.number == 3 else _NO_MIRROR_GEN4
            if (not source.last_move_slug or slug.replace("-", "") in no_mirror
                    or slug not in {s.move_slug for s in source.moves.slots}):
                _failed(ctx); return
            await _call(ctx, slug)
            return
        last = target.last_move_slug
        if not last or last not in _data(ctx.ruleset.number)["mirror"]:
            _failed(ctx); return
        await _call(ctx, last, [target])
