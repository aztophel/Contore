from __future__ import annotations

from random import randint
from dataclasses import dataclass

from ..dex.stat_keys import CORE_STAGE_KEYS
from .ability_util import makes_contact, set_ability
from .gimmick_data import MAX_GUARD_BYPASS
from .battler import Battler, MoveSlot
from .context import Context, BattleContext, MoveContext
from .move_spec import LEECH_SEED_HEAL, MoveCategory, MoveFlag, MoveTarget, bypasses_substitute_move
from .stats import apply_stat_change
from .status import inflict_status
from .volatile_base import Confusion, UproarActive, Volatile
from .text import bt


@dataclass
class Substitute(Volatile):
    hp: int = 0
    slug: str = "substitute"

    async def on_try_primary_hit(self, ctx: MoveContext, owner: Battler) -> bool | None:
        move = ctx.move
        if ctx.user is owner:
            return None
        if bypasses_substitute_move(move.slug, ctx.ruleset.number):
            return None
        if move.spec.target is MoveTarget.OPPONENTS_FIELD:
            return None
        if ctx.ruleset.number >= 6 and await ctx.events.first("on_bypass_substitute", ctx):
            return None
        if move.category is MoveCategory.STATUS:
            return True
        return None


@dataclass
class LeechSeed(Volatile):
    source_id: str = ""
    slug: str = "leech-seed"

    async def on_end_turn(self, ctx: BattleContext, owner: Battler) -> None:
        if owner.fainted:
            return
        source = ctx.field.battler_by_id(self.source_id)
        if source is None or source.fainted:
            return
        drain = owner.gen1_residual() if ctx.ruleset.number == 1 else max(1, owner.vitals.max_hp // 8)
        drain = await owner.consult_reduce("on_indirect_damage", ctx, drain, "leech-seed")
        if drain <= 0:
            return
        dealt = min(drain, owner.vitals.hp)
        owner.vitals.hp -= dealt
        ctx.log(bt("volatile.owner_health_sapped_leech", owner=owner.name))
        if ctx.ruleset.number <= 4:
            gain = await source.consult_reduce("on_modify_incoming_drain", ctx, dealt)
            gain = await owner.consult_reduce("on_modify_drain", ctx, gain)
        else:
            gain = await owner.consult_reduce("on_modify_drain", ctx, dealt)
            if gain > 0:
                gain = await source.consult_reduce("on_modify_incoming_drain", ctx, gain)
        if gain > 0:
            source.heal(gain, cause=LEECH_SEED_HEAL)
        elif gain < 0:
            source.vitals.hp = max(0, source.vitals.hp + gain)
            ctx.log(bt("volatile.source_hurt_liquid_ooze", source=source.name))


@dataclass
class Flinch(Volatile):
    slug: str = "flinch"


async def try_flinch(ctx: MoveContext, target: Battler) -> bool:
    if target.dynamax_turns or await target.consult_first("on_check_flinch_immune", ctx):
        return False
    target.add(Flinch(), ctx.engine.events)
    return True


@dataclass
class FlashFireBoost(Volatile):
    slug: str = "flash-fire-boost"

    async def on_modify_power(self, ctx: MoveContext, owner: Battler, power: int) -> int | None:
        if ctx.user is owner and ctx.move.spec.type_name == "Fire":
            return int(power * 1.5)
        return None


CONTACT_PUNISHING_PROTECTS = frozenset({ "spiky_shield", "king_shield", "baneful_bunker", "silk_trap", "burning_bulwark", "obstruct" })


@dataclass
class ProtectionActive(Volatile):
    slug: str = "protection-active"
    kind: str = "protect"

    async def _punish_contact(self, ctx: MoveContext, king_drop: int) -> None:
        user = ctx.user
        if self.kind == "spiky_shield":
            amount = max(1, user.vitals.max_hp // 8)
            amount = await user.consult_reduce("on_indirect_damage", ctx, amount, "contact-punish")
            if amount > 0:
                user.vitals.hp = max(0, user.vitals.hp - amount)
                ctx.log(bt("volatile.user_hurt_spiky_shield", user=user.name))
        elif self.kind == "king_shield":
            await apply_stat_change(ctx, user, "atk", king_drop)
        elif self.kind == "baneful_bunker":
            await inflict_status(ctx, user, "poison")
        elif self.kind == "silk_trap":
            await apply_stat_change(ctx, user, "spe", -1)
        elif self.kind == "obstruct":
            await apply_stat_change(ctx, user, "def", -2)
        elif self.kind == "burning_bulwark":
            await inflict_status(ctx, user, "burn")

    async def on_try_hit(self, ctx: MoveContext, owner: Battler) -> bool | None:
        move = ctx.move
        if ctx.ruleset.number < _BREAKS_PROTECT.get(move.slug, 99) and move.has_flag(MoveFlag.PROTECT_BYPASS):
            return None
        if ctx.user.effective_ability() == "unseen-fist" and move.has_flag(MoveFlag.CONTACT):
            return None
        if ctx.user.effective_ability() == "piercing-drill" and move.has_flag(MoveFlag.CONTACT):
            ctx.pierced_protect.add(owner.id)
            return None

        if ctx.ruleset.number >= _BREAKS_PROTECT.get(move.slug, 99):
            owner.remove(ProtectionActive, ctx.engine.events)
            if ctx.ruleset.number >= 6 and hasattr(owner, "protect_consecutive_uses"):
                owner.protect_consecutive_uses = 0
            ctx.log(bt("volatile.owner_fell_for_move", owner=owner.name, move=move.spec.display_name) if hasattr(owner, "name") else bt("volatile.team_fell_for_move", move=move.spec.display_name))
            return None

        if self.kind == "max_guard" and move.slug in MAX_GUARD_BYPASS:
            return None

        if getattr(move, "breaks_protect", False):
            owner.remove(ProtectionActive, ctx.engine.events)
            ctx.log(bt("volatile.owner_fell_for_move", owner=owner.name, move=move.spec.display_name) if hasattr(owner, "name") else bt("volatile.team_fell_for_move", move=move.spec.display_name))
            return None

        powered = getattr(move, "powered", None)
        if powered and self.kind != "max_guard" and move.category is not MoveCategory.STATUS:
            ctx.log(bt("volatile.owner_couldnt_fully_protect", owner=owner.name) if hasattr(owner, "name") else bt("volatile.team_couldnt_fully_protect"))
            ctx.__dict__["protect_broken"] = True
            if self.kind in CONTACT_PUNISHING_PROTECTS and makes_contact(ctx):
                await self._punish_contact(ctx, king_drop=-1)
            return None

        if self.kind in ("king_shield", "obstruct", "silk_trap", "burning_bulwark", "mat_block") and move.category is MoveCategory.STATUS:
            return None
        if self.kind == "wide_guard" and ctx.ruleset.number <= 6 and move.category is MoveCategory.STATUS:
            return None
        if self.kind == "wide_guard" and move.spec.target.name not in ("ALL_OTHER_POKEMON", "ALL_OPPONENTS"):
            return None
        if self.kind == "quick_guard" and move.spec.priority <= 0:
            return None
        if self.kind == "crafty_shield" and move.category is not MoveCategory.STATUS:
            return None

        display_name = owner.name if hasattr(owner, "name") else str(owner.trainer_id)
        ctx.log(bt("volatile.display_name_protected_itself", display_name=display_name) if self.kind == "protect"
                 else bt("volatile.display_name_protected_against", display_name=display_name, title=self.kind.replace('_', ' ').title()))
        if self.kind in CONTACT_PUNISHING_PROTECTS and makes_contact(ctx):
            await self._punish_contact(ctx, king_drop=-2 if ctx.ruleset.number <= 7 else -1)

        return True


@dataclass
class LockedMove(Volatile):
    slug: str = "locked-move"
    move_slug: str = ""
    kind: str = "rollout"
    hit_count: int = 0
    turns_left: int = 1
    true_duration: int = 0

    async def on_end_turn(self, ctx: BattleContext, owner: Battler) -> None:
        if owner.fainted:
            return
        self.turns_left -= 1
        if self.kind == "uproar" and owner.last_move_slug == "struggle":
            self.turns_left = 0
        if self.turns_left <= 0:
            owner.remove(LockedMove, ctx.engine.events)
            if self.kind == "uproar":
                owner.remove(UproarActive, ctx.engine.events)
                ctx.log(bt("volatile.owner_calmed_down", owner=owner.name))
            await self.end(ctx, owner)
            return
        if self.kind == "uproar":
            ctx.log(bt("volatile.owner_making_uproar", owner=owner.name))
        if self.kind == "rampage":
            if owner.vitals.status == "sleep":
                owner.remove(LockedMove, ctx.engine.events)
                return
            self.true_duration -= 1

    async def end(self, ctx, owner: Battler) -> None:
        if self.kind != "rampage" or self.true_duration > 1 or owner.fainted or owner.has(Confusion):
            return
        if owner.effective_ability() == "own-tempo":
            return
        owner.add(Confusion(turns_remaining=randint(2, 5)), ctx.engine.events)
        ctx.log(bt("volatile.owner_became_confused_due", owner=owner.name))


@dataclass
class DestinyBond(Volatile):
    slug: str = "destiny-bond"


@dataclass
class Torment(Volatile):
    slug: str = "torment"


@dataclass
class ThroatChopped(Volatile):
    turns: int = 2
    slug: str = "throat-chop"
    residual_order = (22, 0)

    async def on_end_turn(self, ctx: BattleContext, owner: Battler) -> None:
        self.turns -= 1
        if self.turns <= 0:
            owner.remove(ThroatChopped, ctx.engine.events)


_BREAKS_PROTECT = { "feint": 4, "shadow-force": 5, "phantom-force": 6, "hyperspace-hole": 6, "hyperspace-fury": 6 }


@dataclass
class FocusEnergy(Volatile):
    slug: str = "focus-energy"

    async def on_modify_crit_stage(self, ctx: MoveContext, owner: Battler, stage: int) -> int | None:
        if ctx.user is owner:
            return stage + (1 if ctx.ruleset.number == 2 else 2)
        return None


_INVULNERABILITY_BYPASS: dict[str, frozenset[str]] = {
    "fly": frozenset({ "gust", "twister", "sky-uppercut", "thunder", "hurricane", "smack-down", "thousand-arrows" }),
    "bounce": frozenset({ "gust", "twister", "sky-uppercut", "thunder", "hurricane", "smack-down", "thousand-arrows" }),
    "dig": frozenset({ "earthquake", "magnitude" }),
    "dive": frozenset({ "surf", "whirlpool"}),
    "phantom-force": frozenset(),
    "shadow-force": frozenset(),
    "sky-drop": frozenset({ "gust", "twister", "sky-uppercut", "thunder", "hurricane", "smack-down", "thousand-arrows" })
}


_SEMI_INVULNERABLE_DOUBLED: dict[str, frozenset[str]] = {
    "fly": frozenset({ "gust", "twister" }),
    "bounce": frozenset({ "gust", "twister" }),
    "dig": frozenset({ "earthquake", "magnitude" }),
    "dive": frozenset({ "surf", "whirlpool" }),
    "sky-drop": frozenset({ "gust", "twister" })
}


@dataclass
class Charging(Volatile):
    slug: str = "charging"
    move_slug: str = ""

    def grants_semi_invulnerability(self) -> bool:
        return self.move_slug in _INVULNERABILITY_BYPASS

    async def on_try_hit(self, ctx: MoveContext, owner: Battler) -> bool | None:
        bypass = _INVULNERABILITY_BYPASS.get(self.move_slug)
        if bypass is None or ctx.move.slug in bypass:
            return None
        return True

    async def on_modify_damage_taken(self, ctx: MoveContext, owner: Battler, damage: int) -> int | None:
        if owner is ctx.current_target and ctx.move.slug in _SEMI_INVULNERABLE_DOUBLED.get(self.move_slug, ()):
            return damage * 2
        return None


@dataclass
class SkyDropLink(Volatile):
    target: Battler | None = None
    slug: str = "sky-drop-link"


@dataclass
class SkyDropped(Volatile):
    by: Battler | None = None
    slug: str = "sky-dropped"
    traps_switching = True

    def grants_semi_invulnerability(self) -> bool:
        return True

    async def on_try_hit(self, ctx: MoveContext, owner: Battler) -> bool | None:
        if ctx.user is self.by or ctx.move.slug in _INVULNERABILITY_BYPASS["sky-drop"]:
            return None
        return True

    async def on_modify_damage_taken(self, ctx: MoveContext, owner: Battler, damage: int) -> int | None:
        if owner is ctx.current_target and ctx.move.slug in _SEMI_INVULNERABLE_DOUBLED["sky-drop"]:
            return damage * 2
        return None


@dataclass
class Taunt(Volatile):
    turns_remaining: int = 3
    slug: str = "taunt"

    async def on_end_turn(self, ctx: BattleContext, owner: Battler) -> None:
        if owner.fainted:
            return
        self.turns_remaining -= 1
        if self.turns_remaining <= 0:
            owner.remove(Taunt, ctx.engine.events)
            ctx.log(bt("volatile.owner_taunt_wore_off", owner=owner.name))


@dataclass
class Disable(Volatile):
    move_slug: str = ""
    turns_remaining: int = 4
    slug: str = "disable"
    counts_on_act: bool = False

    async def on_end_turn(self, ctx: BattleContext, owner: Battler) -> None:
        if owner.fainted:
            return
        slot = next((s for s in owner.moves.slots if s.move_slug == self.move_slug), None)
        if slot is None or slot.pp <= 0:
            owner.remove(Disable, ctx.engine.events)
            return
        if self.counts_on_act:
            return
        self.turns_remaining -= 1
        if self.turns_remaining <= 0:
            owner.remove(Disable, ctx.engine.events)
            ctx.log(bt("volatile.owner_no_longer_disabled", owner=owner.name))


@dataclass
class Encore(Volatile):
    move_slug: str = ""
    turns_remaining: int = 3
    slug: str = "encore"

    async def on_end_turn(self, ctx: BattleContext, owner: Battler) -> None:
        if owner.fainted:
            return
        slot = next((s for s in owner.moves.slots if s.move_slug == self.move_slug), None)
        if slot is None or slot.pp <= 0:
            owner.remove(Encore, ctx.engine.events)
            return
        self.turns_remaining -= 1
        if self.turns_remaining <= 0:
            owner.remove(Encore, ctx.engine.events)
            ctx.log(bt("volatile.owner_encore_ended", owner=owner.name))


@dataclass
class Attract(Volatile):
    source_id: object = None
    slug: str = "attract"


@dataclass
class Nightmare(Volatile):
    slug: str = "nightmare"

    async def on_end_turn(self, ctx: BattleContext, owner: Battler) -> None:
        if owner.fainted:
            return
        if owner.vitals.status != "sleep":
            owner.remove(Nightmare, ctx.engine.events)
            return
        dmg = max(1, owner.vitals.max_hp // 4)
        owner.vitals.hp = max(0, owner.vitals.hp - dmg)
        ctx.log(bt("volatile.owner_locked_nightmare", owner=owner.name))


@dataclass
class PerishSong(Volatile):
    turns_remaining: int = 4
    slug: str = "perish-song"

    async def on_end_turn(self, ctx: BattleContext, owner: Battler) -> None:
        if owner.fainted:
            return
        self.turns_remaining -= 1
        if self.turns_remaining <= 0:
            ctx.log(bt("volatile.owner_perish_count_fell", owner=owner.name))
            owner.vitals.hp = 0
        else:
            ctx.log(bt("volatile.owner_perish_count_at", owner=owner.name, turns_remaining=self.turns_remaining))


@dataclass
class MustRecharge(Volatile):
    slug: str = "must-recharge"


@dataclass
class Yawn(Volatile):
    turns_remaining: int = 2
    slug: str = "yawn"

    async def on_end_turn(self, ctx: BattleContext, owner: Battler) -> None:
        if owner.fainted:
            return
        self.turns_remaining -= 1
        if self.turns_remaining > 0:
            return
        owner.remove(Yawn, ctx.engine.events)
        await inflict_status(ctx, owner, "sleep", from_foe=False)


@dataclass
class Trapped(Volatile):
    source_id: object = None
    slug: str = "trapped"
    traps_switching: bool = True

    async def on_end_turn(self, ctx: BattleContext, owner: Battler) -> None:
        source = next((b for b in ctx.field.all_battlers() if b.id == self.source_id), None)
        if source is None or source.fainted or source.side is None or source not in source.side.active:
            owner.remove(Trapped, ctx.engine.events)


@dataclass
class GMaxChiStrike(Volatile):
    layers: int = 1
    slug: str = "g-max-chi-strike"

    async def on_modify_crit_stage(self, ctx: MoveContext, owner: Battler, stage: int) -> int | None:
        if ctx.user is owner:
            return stage + self.layers
        return None


@dataclass
class Binding(Volatile):
    source_id: object = None
    bound_divisor: int = 8
    turns_remaining: int = 5
    slug: str = "binding"
    traps_switching: bool = True

    async def on_end_turn(self, ctx: BattleContext, owner: Battler) -> None:
        if owner.fainted:
            return
        source = self._source(ctx)
        if source is None or source.fainted or source not in ctx.field.side_of(source).active:
            owner.remove(Binding, ctx.engine.events)
            return
        self.turns_remaining -= 1
        dmg = max(1, owner.vitals.max_hp // self.bound_divisor)
        owner.vitals.hp = max(0, owner.vitals.hp - dmg)
        ctx.log(bt("volatile.owner_hurt_binding_move", owner=owner.name, dmg=dmg))
        if self.turns_remaining <= 0 or owner.fainted:
            owner.remove(Binding, ctx.engine.events)
            ctx.log(bt("volatile.owner_freed_from_binding", owner=owner.name))

    def _source(self, ctx: BattleContext) -> Battler | None:
        for b in ctx.field.all_battlers():
            if b.id == self.source_id:
                return b
        return None


@dataclass
class Bide(Volatile):
    total_damage: int = 0
    last_damage_source_id: object = None
    turns_remaining: int = 2
    slug: str = "bide"

    async def on_after_damaged(self, ctx: MoveContext, owner: Battler, damage: int) -> None:
        if damage <= 0:
            return
        self.total_damage += damage
        self.last_damage_source_id = ctx.user.id


@dataclass
class Gen1Trapping(Volatile):
    move_slug: str = ""
    target_id: str = ""
    hits_left: int = 0
    damage: int = 0
    slug: str = "gen1-trapping"

    async def on_end_turn(self, ctx: BattleContext, owner: Battler) -> None:
        if self.hits_left > 0:
            return
        owner.remove(Gen1Trapping, ctx.engine.events)
        target = ctx.field.battler_by_id(self.target_id)
        if target is not None and target.has(Gen1Trapped):
            target.remove(Gen1Trapped, ctx.engine.events)


@dataclass
class Gen1Trapped(Volatile):
    source_id: str = ""
    slug: str = "gen1-trapped"


@dataclass
class Commanding(Volatile):
    slug: str = "commanding"
    traps_switching: bool = True

    def grants_semi_invulnerability(self) -> bool:
        return True

    async def on_drag_out(self, ctx: MoveContext, owner: Battler) -> bool | None:
        return True if owner is ctx.drag_target else None


@dataclass
class Commanded(Volatile):
    slug: str = "commanded"
    traps_switching: bool = True

    async def on_drag_out(self, ctx: MoveContext, owner: Battler) -> bool | None:
        return True if owner is ctx.drag_target else None


@dataclass
class Curse(Volatile):
    slug: str = "curse"

    async def on_end_turn(self, ctx: BattleContext, owner: Battler) -> None:
        if ctx.ruleset.number != 2:
            await self.hurt(ctx, owner)

    async def hurt(self, ctx: BattleContext, owner: Battler) -> None:
        if owner.fainted:
            return
        dmg = max(1, owner.vitals.max_hp // 4)
        owner.vitals.hp = max(0, owner.vitals.hp - dmg)
        ctx.log(bt("volatile.owner_afflicted_curse_dmg", owner=owner.name, dmg=dmg))


_MINIMIZE_BASE = frozenset({
    "stomp", "body-slam", "steamroller", "dragon-rush", "flying-press",
    "heat-crash", "heavy-slam", "malicious-moonsault", "supercell-slam"
})
_MINIMIZE_GEN6_AND_OLDER = frozenset({ "phantom-force", "shadow-force" })
_MINIMIZE_GEN3_ONLY = frozenset({ "astonish", "extrasensory", "needle-arm" })


def minimize_flagged(move_slug: str, gen: int) -> bool:
    if move_slug in _MINIMIZE_BASE:
        return True
    if gen <= 6 and move_slug in _MINIMIZE_GEN6_AND_OLDER:
        return True
    return gen <= 3 and move_slug in _MINIMIZE_GEN3_ONLY


@dataclass
class Minimize(Volatile):
    slug: str = "minimize"

    async def on_modify_damage_taken(self, ctx: MoveContext, owner: Battler, damage: int) -> int | None:
        gen = ctx.ruleset.number
        if owner is not ctx.current_target or gen < 2 or not minimize_flagged(ctx.move.slug, gen):
            return None
        return damage * 2

    async def on_set_accuracy(self, ctx: MoveContext, owner: Battler, value: float) -> float | None:
        gen = ctx.ruleset.number
        if owner is not ctx.current_target or gen < 6 or not minimize_flagged(ctx.move.slug, gen):
            return None
        return float("inf")


@dataclass
class Stockpile(Volatile):
    slug: str = "stockpile"
    layers: int = 0
    def_gained: int = 0
    spd_gained: int = 0

    async def add_layer(self, ctx: MoveContext, owner: Battler) -> None:
        self.layers += 1
        if ctx.ruleset.number < 4:
            return
        before_def, before_spd = owner.stages["def"], owner.stages["spd"]
        await apply_stat_change(ctx, owner, "def", 1)
        await apply_stat_change(ctx, owner, "spd", 1)
        self.def_gained += owner.stages["def"] - before_def
        self.spd_gained += owner.stages["spd"] - before_spd


async def release_stockpile(ctx: MoveContext, owner: Battler) -> None:
    sp = owner.get(Stockpile)
    if sp is None:
        return
    owner.remove(Stockpile, ctx.events)
    if sp.def_gained:
        await apply_stat_change(ctx, owner, "def", -sp.def_gained)
    if sp.spd_gained:
        await apply_stat_change(ctx, owner, "spd", -sp.spd_gained)
    ctx.log(bt("volatile.owner_stockpiled_effect_wore", owner=owner.name))


@dataclass
class FocusPunchCharge(Volatile):
    slug: str = "focus-punch"
    lost_focus: bool = False

    async def on_after_damaged(self, ctx: MoveContext, owner: Battler, damage: int) -> None:
        if owner is ctx.current_target and ctx.move.category is not MoveCategory.STATUS:
            self.lost_focus = True

    async def on_end_turn(self, ctx: BattleContext, owner: Battler) -> None:
        owner.remove(FocusPunchCharge, ctx.engine.events)


@dataclass
class FuryCutter(Volatile):
    slug: str = "fury-cutter"
    multiplier: int = 1
    turns_left: int = 2

    async def on_end_turn(self, ctx: BattleContext, owner: Battler) -> None:
        self.turns_left -= 1
        if self.turns_left <= 0:
            owner.remove(FuryCutter, ctx.engine.events)


async def transform_into(ctx: Context, user: Battler, target: Battler) -> bool:
    if target.fainted or user.fainted or target.transformed_into is not None or target.get(Substitute) is not None:
        return False
    user._pre_transform_slots = user.moves.slots
    user.moves.slots = [
        MoveSlot(move_slug=s.move_slug, pp=1 if s.max_pp == 1 else 5, max_pp=1 if s.max_pp == 1 else 5)
        for s in target.moves.slots
    ]
    user.stat_override = { k: int(target._raw_stat(k)) for k in CORE_STAGE_KEYS }
    user.type_override = list(target.effective_types())
    for k, v in target.stages.items():
        user.stages[k] = v
    user.transformed_into = target.name
    user.render_species_id = target.render_species_id or target.identity.species_id
    user.render_form = target.render_form or target.identity.form_slug
    set_ability(ctx, user, target.effective_ability())
    ctx.engine.log.append(bt("volatile.user_transformed_into_target", user=user.name, target=target.name))
    return True


for _cls, _order in (
    (LeechSeed, (8, 0)), (Nightmare, (11, 0)), (Curse, (12, 0)),
    (Binding, (13, 0)), (Taunt, (15, 0)), (Encore, (16, 0)),
    (Disable, (17, 0)), (Yawn, (23, 0)), (PerishSong, (24, 0))
):
    _cls.residual_order = _order

for _cls, _order in (
    (LeechSeed, (10, 5)), (Nightmare, (10, 7)), (Curse, (10, 8)),
    (Binding, (10, 9)), (Taunt, (10, 15)), (Encore, (10, 14)),
    (Disable, (10, 13)), (Yawn, (10, 19)), (PerishSong, (12, 0))
):
    _cls.residual_order_gen4 = _order
