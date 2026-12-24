from __future__ import annotations

import itertools
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from pokemon.commands.display import species_emoji

from ..dex.items_repo import CHOICE_ITEM_STAT
from ..dex.natures import NATURE_MODS
from ..dex.stat_keys import CORE_STAGE_KEYS, STAGE_KEYS, old_stat
from ..ecs.component import Component, Entity
from ..ecs.events import EventBus
from .context import MoveContext
from .gimmicks import end_dynamax
from .ability_util import CANT_SUPPRESS
from .move_spec import COPYING_BOOST, RIPEN_BERRY, Z_POWER_HEAL, Z_POWERED_MOVE
from .side_conditions import Swamp, Tailwind
from .text import bt, stat_name
from .volatile_base import SmackedDown

if TYPE_CHECKING:
    from .context import Context
    from .field import Field, Side
    from .move_spec import MoveCategory

STAGE_MULT: dict[int, float] = {
    -6: 2/8, -5: 2/7, -4: 2/6, -3: 2/5, -2: 2/4, -1: 2/3,
     0: 1.0,  1: 3/2,  2: 4/2,  3: 5/2,  4: 6/2,  5: 7/2,  6: 8/2
}
ACC_EVA_MULT: dict[int, float] = {
    -6: 3/9, -5: 3/8, -4: 3/7, -3: 3/6, -2: 3/5, -1: 3/4,
     0: 1.0,  1: 4/3,  2: 5/3,  3: 6/3,  4: 7/3,  5: 8/3,  6: 9/3
}

_IGNORE_KLUTZ = frozenset({ "Ability Shield", "Macho Brace", "Power Anklet", "Power Band", "Power Belt", "Power Bracer", "Power Lens", "Power Weight" })

_STAT_CHANGE_KEYS = {
    1: "rose", 2: "sharply_rose", 3: "drastically_rose",
    -1: "fell", -2: "harshly_fell", -3: "severely_fell"
}


_FAINT_CLOCK = itertools.count(1)


def nature_multiplier(nature: str, stat_key: str) -> float:
    if nature == "Perfect":
        return 1.1
    if nature == "Wretch":
        return 0.9
    mod = NATURE_MODS.get(nature)
    if not mod:
        return 1.0
    up, down = mod
    return 1.1 if stat_key == up else 0.9 if stat_key == down else 1.0


@dataclass
class Identity(Component):
    species_id: int
    species_name: str
    types: list[str]
    base_stats: dict[str, int]
    ability_slug: str
    held_item: str = ""
    gender: str = "genderless"
    nickname: str | None = None
    level: int = 50
    nature: str = "Hardy"
    ivs: dict[str, int] = field(default_factory=dict)
    evs: dict[str, int] = field(default_factory=dict)
    weight_kg: float = 10.0
    friendship: int = 70
    can_evolve: bool = False
    shiny: bool = False
    form_slug: str | None = None
    emoji: str = ""

    @property
    def name(self) -> str:
        return self.nickname or self.species_name


@dataclass
class Vitals(Component):
    hp: int
    max_hp: int
    status: str | None = None
    status_turns: int = 0
    status_turns_start: int = field(default=0, repr=False, compare=False)
    toxic_counter: int = 0
    faint_seq: int = field(default=0, repr=False, compare=False)

    def __setattr__(self, name, value):
        if name == "hp":
            old = self.__dict__.get("hp")
            object.__setattr__(self, "hp", value)
            if value <= 0:
                if old is None or old > 0:
                    object.__setattr__(self, "faint_seq", next(_FAINT_CLOCK))
            else:
                object.__setattr__(self, "faint_seq", 0)
            return
        object.__setattr__(self, name, value)


@dataclass
class Boosts(Component):
    stages: dict[str, int] = field(default_factory=lambda: {k: 0 for k in STAGE_KEYS})


@dataclass
class MoveSlot:
    move_slug: str
    pp: int
    max_pp: int
    disabled: bool = False
    disabled_reason: str | None = None
    used: bool = False


@dataclass
class Moveset(Component):
    slots: list[MoveSlot] = field(default_factory=list)


class Battler(Entity):
    def __init__(self, battler_id: str, identity: Identity, vitals: Vitals,
                 boosts: Boosts | None = None, moves: Moveset | None = None):
        super().__init__(battler_id)
        self.add(identity)
        self.add(vitals)
        self.add(boosts or Boosts())
        self.add(moves or Moveset())
        self.ability_override: str | None = None
        self.type_override: list[str] | None = None
        self.mega_evolved: bool = False
        self.permanent_form: bool = False
        self.form_emoji_dirty: bool = False
        self.faced: set[str] = set()
        self.dynamax_turns: int = 0
        self.undynamaxed_max_hp: int | None = None
        self.dynamax_level: int = 10
        self.gigantamax: bool = False
        self.gmax_form_active: bool = False
        self.tera_type: str | None = None
        self.terastallized: bool = False
        self.stellar_boosted: set[str] = set()
        self.current_species: dict | None = None
        self.transformed_into: str | None = None
        self.stat_override: dict[str, int] | None = None
        self._pre_transform_slots = None
        self._orig_ability_slug: str | None = None
        self.move_actions: int = 0
        self.attacked_by: list[tuple[Battler, str]] = []
        self.last_item: str | None = None
        self.used_item_this_turn: bool = False
        self.side: Side | None = None
        self.owner_id: int | None = None
        self.caught_ball: str | None = None
        self.origin_ball: str | None = None
        self.render_species_id: int | None = None
        self.render_form: str | None = None
        self.acted_this_turn: bool = False
        self.berry_used: bool = False
        self.last_consumed_berry: str | None = None
        self.last_move_slug: str | None = None
        self.last_move_powered: str | None = None
        self.last_move_id: str | None = None
        self.last_damage_from: Battler | None = None
        self.last_damage_turn: int | None = None
        self.last_move_failed: bool = False
        self.stat_lowered_turn: int | None = None
        self.stat_raised_turn: int | None = None
        self.mimic_backup: tuple[int, object] | None = None
        self.turns_active: int = 0
        self.generation: int | None = None
        self.micle_ready: bool = False
        self.incoming_drop: int = 0
        self.paradox_stat: str | None = None
        self.paradox_booster: bool = False
        self.used_once_abilities: set[str] = set()
        self.ate_berry: bool = False
        self.times_hit: int = 0
        self.last_damage_taken: int = 0
        self.last_damage_category: MoveCategory | None = None
        self.last_damage_type: str | None = None
        self.protect_consecutive_uses: int = 0
        self.slow_start_turns: int = 0
        self.lansat_active: bool = False
        self.eject_pack_pending: bool = False
        self.protean_used: bool = False
        self.infatuated: bool = False
        self.unburden_active: bool = False
        self.truant_loafing: bool = False
        self.faint_seq_done: int = 0
        self.choice_locked_move: str | None = None
        self.illusion: Battler | None = None
        self.g1_speed_quarters: int = 0
        self.g1_attack_halves: int = 0
        self.gas_ending: bool = False
        self.ice_face_saw_snow: bool = False
        self.mimicry_active: bool = False
        self.opportunist_boosts: dict[str, int] = {}
        self.mirror_boosts: dict[str, int] = {}
        self.cud_chew: tuple[str, int] | None = None
        self.gen1_loses_turn: bool = False

    def reset_status_penalties(self) -> None:
        self.g1_speed_quarters = int(self.vitals.status == "paralysis")
        self.g1_attack_halves = int(self.vitals.status == "burn")

    def gen1_penalized(self, stat_key: str, value: int) -> int:
        shift = 2 * self.g1_speed_quarters if stat_key == "spe" else self.g1_attack_halves if stat_key == "atk" else 0
        return max(1, value >> shift) if shift else value

    def gen1_residual(self) -> int:
        v = self.vitals
        damage = max(1, v.max_hp // 16)
        if v.status == "bad_poison" or v.toxic_counter:
            v.toxic_counter += 1
            damage *= v.toxic_counter
        return damage

    def require_side(self) -> Side:
        if self.side is None:
            raise RuntimeError(f"{self.identity.name} isn't on a side yet")
        return self.side

    @property
    def identity(self) -> Identity:
        return self.require(Identity)

    @property
    def vitals(self) -> Vitals:
        return self.require(Vitals)

    @property
    def stages(self) -> dict[str, int]:
        return self.ensure(Boosts, Boosts).stages

    @property
    def moves(self) -> Moveset:
        return self.ensure(Moveset, Moveset)

    @property
    def name(self) -> str:
        ident = (self.illusion or self).identity
        if not ident.emoji:
            return ident.name
        return f"{ident.emoji} {ident.name}"

    @property
    def fainted(self) -> bool:
        return self.vitals.hp <= 0

    def heal_prevented(self) -> bool:
        return any(e.blocks_heal(None, self.generation) for e in self.effects())

    def heal(self, amount: int, cause: str | None = None) -> int:
        if cause is None and Z_POWERED_MOVE.get():
            cause = Z_POWER_HEAL
        if RIPEN_BERRY.get():
            amount *= 2
        if self.fainted or any(e.blocks_heal(cause, self.generation) for e in self.effects()):
            return 0
        healed = max(0, min(amount, self.vitals.max_hp - self.vitals.hp))
        self.vitals.hp += healed
        return healed

    @property
    def level(self) -> int:
        return self.identity.level

    async def effective_weight(self, ctx) -> float:
        weight = float(self.identity.weight_kg)
        weight = float(await self.consult_reduce("on_modify_weight", ctx, weight))
        return max(0.1, weight)

    def effective_ability(self) -> str:
        slug = self.raw_ability()
        if slug and slug not in CANT_SUPPRESS and self._gassed():
            return ""
        return slug

    def _gassed(self) -> bool:
        field = self.side.field if self.side is not None else None
        if field is None or self.identity.held_item == "Ability Shield":
            return False
        return any(b is not self and not b.fainted and not b.gas_ending and b.raw_ability() == "neutralizing-gas"
                   and not any(getattr(e, "slug", None) == "gastro-acid" for e in b.effects())
                   for b in field.all_battlers())

    def raw_ability(self) -> str:
        if self.ability_override is not None:
            return self.ability_override
        if self.current_species and self.current_species.get("ability"):
            return self.current_species["ability"]
        return self.identity.ability_slug

    def effective_types(self, base_types: list[str] | None = None) -> list[str]:
        if self.terastallized and self.tera_type and self.tera_type != "Stellar":
            return [self.tera_type]
        if self.type_override is not None:
            return self.type_override
        if self.current_species and self.current_species.get("types"):
            return self.current_species["types"]
        return base_types if base_types is not None else self.identity.types

    def effective_item(self) -> str:
        if self.effective_ability() == "klutz" and self.identity.held_item not in _IGNORE_KLUTZ:
            return ""
        if self.side is not None and self.side.field is not None and self.side.field.magic_room:
            return ""
        embargo = self.get(_EmbargoMarker)
        if embargo is not None and embargo.turns_remaining > 0:
            return ""
        return self.identity.held_item

    def base_stats_source(self) -> dict[str, int]:
        if self.current_species and self.current_species.get("base_stats"):
            return self.current_species["base_stats"]
        return self.identity.base_stats

    def _ordered_effects(self):
        held = self.effective_item()
        return sorted((e for e in self.effects() if not (getattr(type(e), "item_names", None) and held not in type(e).item_names)), key=lambda e: -e.priority)

    async def consult(self, hook_name: str, ctx: Context, *args) -> None:
        for effect in self._ordered_effects():
            fn = getattr(effect, hook_name, None)
            if fn is not None:
                await fn(ctx, self, *args)

    async def consult_first(self, hook_name: str, ctx: Context, *args):
        for effect in self._ordered_effects():
            fn = getattr(effect, hook_name, None)
            if fn is not None:
                result = await fn(ctx, self, *args)
                if result is not None:
                    return result
        return None

    async def consult_reduce(self, hook_name: str, ctx: Context, value, *args):
        for effect in self._ordered_effects():
            fn = getattr(effect, hook_name, None)
            if fn is not None:
                result = await fn(ctx, self, value, *args)
                if result is not None:
                    value = result
        return value

    def _raw_stat(self, stat_key: str) -> float:
        key = stat_key
        for marker in (_PowerTrickMarker, _PowerShiftMarker):
            if self.get(marker) is not None:
                if key == "atk":
                    key = "def"
                elif key == "def":
                    key = "atk"

        override = self.get(_PowerSplitOverride)
        if override is not None and key in override.values:
            return float(override.values[key])
        if self.stat_override is not None and key != "hp" and key in self.stat_override:
            return float(self.stat_override[key])

        base = self.base_stats_source()[key]
        iv = self.identity.ivs[key]
        ev = self.identity.evs[key]
        level = self.identity.level
        if self.generation is not None and self.generation <= 2:
            return float(old_stat(base, level, self.identity.ivs, self.identity.evs, key))
        if key == "hp":
            return float(int((2 * base + iv + ev // 4) * level / 100) + level + 10)
        raw = int((2 * base + iv + ev // 4) * level / 100) + 5
        mult = nature_multiplier(self.identity.nature, key)
        if mult > 1.0:
            raw = raw * 110 // 100
        elif mult < 1.0:
            raw = raw * 90 // 100
        return float(raw)

    def _staged(self, stat: int, key: str, *, ignore_stages: bool, crit_ignore_neg: bool, crit_ignore_pos: bool, double: bool = False) -> int:
        stage = max(-6, min(6, self.stages[key]))
        if double:
            stage = max(-6, min(6, stage * 2))
        if ignore_stages:
            stage = 0
        elif crit_ignore_neg:
            stage = max(0, stage)
        elif crit_ignore_pos:
            stage = min(0, stage)
        return stat * (2 + stage) // 2 if stage >= 0 else stat * 2 // (2 - stage)

    def _stage_mult(self, key: str, *, ignore_stages: bool, crit_ignore_neg: bool, crit_ignore_pos: bool) -> float:
        stage = max(-6, min(6, self.stages[key]))
        if key in ("acc", "eva"):
            return ACC_EVA_MULT[stage]
        if ignore_stages:
            return 1.0
        if crit_ignore_neg:
            return STAGE_MULT[max(0, stage)]
        if crit_ignore_pos:
            return STAGE_MULT[min(0, stage)]
        return STAGE_MULT[stage]

    def stat_unmodified(self, stat_key: str) -> int:
        return self._staged(int(self._raw_stat(stat_key)), stat_key, ignore_stages=False, crit_ignore_neg=False, crit_ignore_pos=False)

    def stat(
        self, stat_key: str, *,
        ignore_stages: bool = False,
        crit_ignore_neg: bool = False,
        crit_ignore_pos: bool = False
    ) -> int:
        key = stat_key
        raw = self._raw_stat(key)
        if key == "hp":
            return max(1, int(raw))

        raw = float(self._staged(int(raw), key, ignore_stages=ignore_stages,
                                 crit_ignore_neg=crit_ignore_neg, crit_ignore_pos=crit_ignore_pos))

        item = self.effective_item()
        if CHOICE_ITEM_STAT.get(item) == key:
            raw *= 1.5
        if item == "Eviolite" and self.identity.can_evolve and key in ("def", "spd"):
            raw *= 1.5

        return max(1, int(raw))

    async def stat_async(
        self, stat_key: str, ctx: MoveContext, *,
        ignore_stages: bool = False,
        crit_ignore_neg: bool = False,
        crit_ignore_pos: bool = False,
    ) -> int:
        key = stat_key
        if key in ("def", "spd") and ctx.field.wonder_room:
            key = "spd" if key == "def" else "def"
        raw = self._raw_stat(key)
        if key == "hp":
            return max(1, int(raw))
        raw = float(self._staged(int(raw), key, ignore_stages=ignore_stages,
                                 crit_ignore_neg=crit_ignore_neg, crit_ignore_pos=crit_ignore_pos,
                                 double=ctx.engine.ruleset.number == 4 and self.identity.ability_slug == "simple"))

        if (key == "spd" and "Rock" in self.effective_types()
                and ctx.engine.ruleset.number >= 4 and ctx.field.get_weather() == "sand"):
            raw = float(int(raw * 1.5))
        if (key == "def" and "Ice" in self.effective_types()
                and ctx.engine.ruleset.number >= 9 and ctx.field.get_weather() == "snow"):
            raw = float(int(raw * 1.5))

        if key in CORE_STAGE_KEYS:
            raw = float(await self.consult_reduce("on_modify_" + key, ctx, int(raw)))

        gen1 = ctx.engine.ruleset.number == 1
        if key == "spe":
            if self.side is not None and self.side.has(Tailwind):
                raw *= 2
            if self.side is not None and self.side.has(Swamp):
                raw *= 0.25
            if self.vitals.status == "paralysis" and not gen1:
                negated = await self.consult_first("on_negates_paralysis_penalty", ctx)
                if not negated:
                    raw *= ctx.engine.ruleset.mechanics.paralysis_speed_mult

        if ctx.engine.ruleset.mechanics.stat_cap_999:
            raw = min(raw, 999.0)
        if gen1 and not ignore_stages:
            return self.gen1_penalized(key, max(1, int(raw)))
        return max(1, int(raw))

    def is_grounded(
        self, base_types: list[str] | None = None, field: Field | None = None,
        *, ignore_ability: bool = False, negate_immunity: bool = False
    ) -> bool:
        if field is not None and field.gravity:
            return True
        if self.get(_Ingrain) is not None or self.get(SmackedDown) is not None:
            return True
        if self.effective_item() == "Iron Ball":
            return True
        if not negate_immunity and "Flying" in self.effective_types(base_types):
            return False
        if not ignore_ability and self.effective_ability() in ("levitate", "eelevate"):
            return False
        if self.get(_MagnetRise) is not None or self.get(_Telekinesis) is not None:
            return False
        return self.effective_item() != "Air Balloon"

    def is_semi_invulnerable(self) -> bool:
        return any(getattr(e, "grants_semi_invulnerability", None) is not None and e.grants_semi_invulnerability()
                   for e in self.effects())

    async def clamp_stage(
        self, ctx: Context, key: str, delta: int,
        *, from_foe: bool = False, silent_subject: bool = False
    ) -> str:
        unified_special = ctx.ruleset.mechanics.unified_special and key in ("spa", "spd")
        if unified_special:
            key = "spa"

        for effect in self._ordered_effects():
            fn = getattr(effect, "on_modify_stat_change", None)
            if fn is not None:
                result = await fn(ctx, self, key, delta)
                if result is not None:
                    delta = result

        if delta < 0 and from_foe:
            self.incoming_drop = delta
            blocked = await self.consult_first("on_stat_drop_immunity", ctx, key)
            if blocked:
                return ""

        if delta > 0 and RIPEN_BERRY.get():
            delta *= 2
        boosts = self.ensure(Boosts, Boosts)
        old = boosts.stages[key]
        boosts.stages[key] = max(-6, min(6, old + delta))
        diff = boosts.stages[key] - old
        if unified_special:
            boosts.stages["spd"] = boosts.stages[key]

        if diff > 0 and not COPYING_BOOST.get() and self.side is not None and self.side.field is not None:
            for foe in self.side.field.opponents_of(self):
                if foe.effective_ability() == "opportunist":
                    foe.opportunist_boosts[key] = foe.opportunist_boosts.get(key, 0) + diff
                if foe.effective_item() == "Mirror Herb":
                    foe.mirror_boosts[key] = foe.mirror_boosts.get(key, 0) + diff

        if diff < 0:
            self.stat_lowered_turn = ctx.engine.turn_number
        elif diff > 0:
            self.stat_raised_turn = ctx.engine.turn_number

        if diff and ctx.ruleset.number == 1:
            self._gen1_recalculate(ctx, key)

        if from_foe and diff < 0:
            await self.consult("on_stat_lowered", ctx, key, diff)
        if diff < 0:
            await self.consult("on_stat_drop_landed", ctx, key, diff)

        group = "stats.change_bare" if silent_subject else "stats.change"
        stat = bt("stats.name.special") if unified_special else stat_name(key)
        if diff == 0:
            return bt(f"{group}.{'cant_go_higher' if delta > 0 else 'cant_go_lower'}", name=self.name, stat=stat)
        mag = max(-3, min(3, diff))
        return bt(f"{group}.{_STAT_CHANGE_KEYS.get(mag, 'changed')}", name=self.name, stat=stat)

    def _gen1_recalculate(self, ctx: Context, key: str) -> None:
        if key == "spe":
            self.g1_speed_quarters = 0
        elif key == "atk":
            self.g1_attack_halves = 0

        user = getattr(ctx, "user", None)
        if user is None or user.side is None:
            return
        for foe in ctx.field.opponents_of(user):
            if foe.vitals.status == "paralysis":
                foe.g1_speed_quarters += 1
            elif foe.vitals.status == "burn":
                foe.g1_attack_halves += 1

    def clear_temp(self, bus: EventBus | None = None) -> None:
        if self.undynamaxed_max_hp is not None:
            end_dynamax(None, self)
        was_mega, was_permanent = self.mega_evolved, self.permanent_form
        keep_form = was_mega or was_permanent
        form_state = (self.current_species, self.render_form)
        for comp_type in list(self._components.keys()):
            if comp_type in (Identity, Vitals, Moveset):
                continue
            self.remove(comp_type, bus)
        self.ability_override = None
        self.type_override = None
        self.last_move_slug = None
        self.last_move_powered = None
        self.last_move_id = None
        self.last_move_failed = False
        self.choice_locked_move = None
        self.protect_consecutive_uses = 0
        self.render_species_id = None
        self.render_form = None
        self.attacked_by = []
        self.used_item_this_turn = False
        self.eject_pack_pending = False
        self.mega_evolved = False
        self.permanent_form = False
        self.illusion = None
        self.current_species = None
        self.transformed_into = None
        self.stat_override = None
        if self.mimic_backup is not None:
            index, original = self.mimic_backup
            if index < len(self.moves.slots):
                self.moves.slots[index] = original
            self.mimic_backup = None
        if self._pre_transform_slots is not None:
            self.moves.slots = self._pre_transform_slots
            self._pre_transform_slots = None
        if self._orig_ability_slug is not None:
            if not keep_form:
                self.identity.ability_slug = self._orig_ability_slug
            self._orig_ability_slug = None
        if keep_form:
            self.mega_evolved, self.permanent_form = was_mega, was_permanent
            self.current_species, self.render_form = form_state
        elif self.form_emoji_dirty:
            ident = self.identity
            ident.emoji = str(species_emoji(ident.species_id, ident.shiny, ident.form_slug))
        self.form_emoji_dirty = keep_form and self.form_emoji_dirty
        self.add(Boosts())


@dataclass
class _Ingrain(Component):
    pass


@dataclass
class _MagnetRise(Component):
    turns_remaining: int = 5


@dataclass
class _Telekinesis(Component):
    turns_remaining: int = 3


@dataclass
class _EmbargoMarker(Component):
    turns_remaining: int = 5


@dataclass
class _PowerTrickMarker(Component):
    pass


@dataclass
class _PowerShiftMarker(Component):
    pass


@dataclass
class _PowerSplitOverride(Component):
    values: dict[str, int] = field(default_factory=dict)
