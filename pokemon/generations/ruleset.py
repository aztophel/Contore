from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class RestrictMode(Enum):
    SPAWN_ONLY = "spawn_only"
    FULL = "full"


@dataclass(frozen=True)
class MechanicsFlags:
    physical_special_split: bool = True
    has_abilities: bool = True
    has_held_items: bool = True
    has_fairy_type: bool = False
    has_mega_evolution: bool = False
    has_z_moves: bool = False
    has_dynamax: bool = False
    has_terastallization: bool = False

    paralysis_speed_mult: float = 0.25
    confusion_self_hit_chance: float = 0.50
    crit_stage_denominators: tuple[int, ...] = (16, 8, 2, 1)
    full_paralysis_chance: float = 0.25
    freeze_thaw_chance: float = 0.20
    freeze_residual_thaw_chance: float = 0.0
    sleep_turns_range: tuple[int, int] = (1, 3)
    wake_turn_lost: bool = False
    sleep_counter_resets_on_switch: bool = False
    unified_special: bool = False
    accuracy_256_scale: bool = False
    stat_cap_999: bool = False
    burn_damage_fraction: float = 1 / 8


# Types that were added after Generation I. Fairy is gated by MechanicsFlags.has_fairy_type instead.
_TYPE_INTRODUCED_IN: dict[str, int] = { "Dark": 2, "Steel": 2 }


@dataclass(frozen=True)
class GenerationRuleset:
    number: int
    display_name: str
    max_dex_number: int
    mechanics: MechanicsFlags = field(default_factory=MechanicsFlags)
    excluded_moves: frozenset[str] = frozenset()
    excluded_abilities: frozenset[str] = frozenset()
    type_chart_overrides: dict[tuple[str, str], float] = field(default_factory=dict)

    def species_allowed(self, dex_id: int) -> bool:
        return 1 <= dex_id <= self.max_dex_number

    def move_allowed(self, move_slug: str) -> bool:
        return move_slug not in self.excluded_moves

    def ability_allowed(self, ability_slug: str) -> bool:
        return ability_slug not in self.excluded_abilities

    def type_available(self, type_name: str) -> bool:
        if type_name == "Fairy":
            return self.mechanics.has_fairy_type
        return self.number >= _TYPE_INTRODUCED_IN.get(type_name, 1)


_GEN2_TO_5_CHART = {
    ("Ghost", "Steel"): 0.5, ("Dark", "Steel"): 0.5
}
_GEN1_CHART = {
    **_GEN2_TO_5_CHART,
    ("Bug", "Poison"): 2.0, ("Poison", "Bug"): 2.0,
    ("Ghost", "Psychic"): 0.0,
    ("Ice", "Fire"): 1.0
}


GEN_1 = GenerationRuleset(
    number=1, display_name="Generation I (Kanto)", max_dex_number=151,
    mechanics=MechanicsFlags(physical_special_split=False, has_abilities=False, has_held_items=False, has_fairy_type=False, full_paralysis_chance=63/256, freeze_thaw_chance=0.0, sleep_turns_range=(1, 7), wake_turn_lost=True, burn_damage_fraction=1/16, unified_special=True, accuracy_256_scale=True, stat_cap_999=True),
    type_chart_overrides=_GEN1_CHART
)
GEN_2 = GenerationRuleset(
    number=2, display_name="Generation II (Johto)", max_dex_number=251,
    mechanics=MechanicsFlags(physical_special_split=False, has_abilities=False, has_fairy_type=False, full_paralysis_chance=63/256, freeze_thaw_chance=0.0, freeze_residual_thaw_chance=25/256, sleep_turns_range=(1, 6), stat_cap_999=True),
    type_chart_overrides=_GEN2_TO_5_CHART
)
GEN_3 = GenerationRuleset(
    number=3, display_name="Generation III (Hoenn)", max_dex_number=386,
    mechanics=MechanicsFlags(physical_special_split=False, has_fairy_type=False, crit_stage_denominators=(16, 8, 4, 3, 2), sleep_turns_range=(1, 4)),
    type_chart_overrides=_GEN2_TO_5_CHART
)
GEN_4 = GenerationRuleset(
    number=4, display_name="Generation IV (Sinnoh)", max_dex_number=493,
    mechanics=MechanicsFlags(has_fairy_type=False, crit_stage_denominators=(16, 8, 4, 3, 2), sleep_turns_range=(1, 4)),
    type_chart_overrides=_GEN2_TO_5_CHART
)
GEN_5 = GenerationRuleset(
    number=5, display_name="Generation V (Unova)", max_dex_number=649,
    mechanics=MechanicsFlags(has_fairy_type=False, crit_stage_denominators=(16, 8, 4, 3, 2), sleep_counter_resets_on_switch=True),
    type_chart_overrides=_GEN2_TO_5_CHART
)
GEN_6 = GenerationRuleset(
    number=6, display_name="Generation VI (Kalos)", max_dex_number=721,
    mechanics=MechanicsFlags(has_fairy_type=True, has_mega_evolution=True)
)
GEN_7 = GenerationRuleset(
    number=7, display_name="Generation VII (Alola)", max_dex_number=809,
    mechanics=MechanicsFlags(has_fairy_type=True, has_mega_evolution=True, has_z_moves=True, paralysis_speed_mult=0.5, confusion_self_hit_chance=1/3, crit_stage_denominators=(24, 8, 2, 1), burn_damage_fraction=1/16),
)
GEN_8 = GenerationRuleset(
    number=8, display_name="Generation VIII (Galar)", max_dex_number=898,
    mechanics=MechanicsFlags(has_fairy_type=True, has_mega_evolution=False, has_dynamax=True, paralysis_speed_mult=0.5, confusion_self_hit_chance=1/3, crit_stage_denominators=(24, 8, 2, 1), burn_damage_fraction=1/16),
)
GEN_9 = GenerationRuleset(
    number=9, display_name="Generation IX (Paldea)", max_dex_number=1025,
    mechanics=MechanicsFlags(has_fairy_type=True, has_mega_evolution=False, has_terastallization=True, paralysis_speed_mult=0.5, confusion_self_hit_chance=1/3, crit_stage_denominators=(24, 8, 2, 1), burn_damage_fraction=1/16)
)

ALL_GENERATIONS: dict[int, GenerationRuleset] = {
    g.number: g for g in (GEN_1, GEN_2, GEN_3, GEN_4, GEN_5, GEN_6, GEN_7, GEN_8, GEN_9)
}
DEFAULT_GENERATION = GEN_6


def dex_ruleset_for(cfg: dict | None) -> GenerationRuleset:
    cfg = cfg or {}
    gen = cfg.get("dex_cap_generation") or cfg.get("generation") or DEFAULT_GENERATION.number
    return ALL_GENERATIONS.get(gen, DEFAULT_GENERATION)


@dataclass
class ServerPokemonRules:
    guild_id: int
    generation: int = DEFAULT_GENERATION.number
    dex_cap_generation: int | None = None
    restrict_mode: RestrictMode = RestrictMode.SPAWN_ONLY

    @property
    def battle_ruleset(self) -> GenerationRuleset:
        return ALL_GENERATIONS.get(self.generation, DEFAULT_GENERATION)

    @property
    def dex_ruleset(self) -> GenerationRuleset:
        gen = self.dex_cap_generation or self.generation
        return ALL_GENERATIONS.get(gen, DEFAULT_GENERATION)

    def can_spawn(self, dex_id: int) -> bool:
        return self.dex_ruleset.species_allowed(dex_id)

    def can_battle_with(self, dex_id: int) -> bool:
        if self.restrict_mode is RestrictMode.SPAWN_ONLY:
            return True
        return self.dex_ruleset.species_allowed(dex_id)
