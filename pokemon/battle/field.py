from __future__ import annotations

from pokemon.commands.spawning import WildEncounter
from ..ecs.component import Entity
from .abilities.field_effects import Terrain, Weather, get_terrain, get_weather
from .battler import Battler
from .terrain import TerrainRules, rules_for
from .move_spec import MEGA_SOL_MOVING
from .text import bt


class Side(Entity):
    def __init__(self, entity_id: str, trainer_id: int | str | None = None):
        super().__init__(entity_id)
        self.trainer_id = trainer_id
        self.active: list[Battler | None] = []
        self.bench: list[Battler] = []
        self.roster: list[Battler] = []
        self.fainted_last_turn: bool = False
        self.slot_conditions: dict[int, str] = {}
        self.healreplacement_slots: dict[int, str] = {}
        self.bags: dict[int, dict[str, int]] = {}
        self.bag_used: dict[tuple[int, str], int] = {}
        self.items_used_total: int = 0
        self.dex_seen: set[int] = set()
        self.mega_rings: set[int] = set()
        self.mega_used: set = set()
        self.gear: dict[str, set[int]] = {}
        self.gear_used: dict[str, set] = {}
        self.wild_encounter: WildEncounter | None = None
        self.moves_used: int = 0
        self.field: Field | None = None

    def place(self, slot_index: int, battler: Battler) -> None:
        while len(self.active) <= slot_index:
            self.active.append(None)

        self.active[slot_index] = battler
        battler.side = self

    def clear_slot(self, slot_index: int) -> Battler | None:
        if slot_index >= len(self.active):
            return None

        leaving = self.active[slot_index]
        self.active[slot_index] = None
        if leaving is not None:
            leaving.side = None
        return leaving

    def alive_active(self) -> list[Battler]:
        return [b for b in self.active if b is not None and not b.fainted]

    def alive_bench(self) -> list[Battler]:
        return [b for b in self.bench if not b.fainted]

    def fainted_bench(self) -> list[Battler]:
        return [b for b in self.roster if b.fainted and b not in self.active]

    def has_any_left(self) -> bool:
        return bool(self.alive_active() or self.alive_bench())


GRAVITY_BANNED_MOVES = frozenset({
    "bounce", "fly", "flying-press", "high-jump-kick", "jump-kick",
    "magnet-rise", "sky-drop", "splash", "telekinesis"
})


class Field(Entity):
    def __init__(
        self, side_a_id: str = "side_a", side_b_id: str = "side_b",
        side_a_trainer: int | str | None = None, side_b_trainer: int | str | None = None
    ):
        super().__init__("field")
        self.side_a = Side(side_a_id, side_a_trainer)
        self.side_b = Side(side_b_id, side_b_trainer)
        self.side_a.field = self.side_b.field = self
        self.echoed_voice_turns = 0
        self.echoed_voice_mult = 0
        self.trick_room_turns: int = 0
        self.gravity_turns: int = 0
        self.magic_room_turns: int = 0
        self.wonder_room_turns: int = 0
        self.ion_deluge_turn: int = -1
        self.fairy_lock_turns: int = 0
        self.mud_sport_turns: int = 0
        self.water_sport_turns: int = 0
        self.last_move_used: str | None = None
        self.last_move_turn: int = -1

    def side_of(self, battler: Battler) -> Side:
        assert battler.side is not None, f"{battler} has not been placed on a side"
        return battler.side

    def other_side(self, side: Side) -> Side:
        return self.side_b if side is self.side_a else self.side_a

    def all_battlers(self) -> list[Battler]:
        return [b for s in (self.side_a, self.side_b) for b in s.active if b is not None]

    def battler_by_id(self, entity_id: str) -> Battler | None:
        return next((b for b in self.all_battlers() if b.id == entity_id), None)

    def opponents_of(self, battler: Battler) -> list[Battler]:
        return [b for b in self.other_side(self.side_of(battler)).active
                if b is not None and not b.fainted]

    def allies_of(self, battler: Battler) -> list[Battler]:
        return [b for b in self.side_of(battler).active
                if b is not None and b is not battler and not b.fainted]

    @property
    def trick_room(self) -> bool:
        return self.trick_room_turns > 0

    @property
    def gravity(self) -> bool:
        return self.gravity_turns > 0

    @property
    def magic_room(self) -> bool:
        return self.magic_room_turns > 0

    @property
    def wonder_room(self) -> bool:
        return self.wonder_room_turns > 0

    def get_weather(self) -> str | None:
        if MEGA_SOL_MOVING.get():
            return "sun"
        return get_weather(self)

    def get_terrain(self) -> str | None:
        return get_terrain(self)

    def weather_for(self, battler: Battler) -> str | None:
        weather = self.get_weather()
        if weather in ("sun", "harsh-sun", "rain", "heavy-rain") and battler.effective_item() == "Utility Umbrella":
            return None
        return weather

    @property
    def weather(self) -> str | None:
        return self.get_weather()

    @property
    def terrain(self) -> str | None:
        return self.get_terrain()

    def damage_mult(self, move_type: str) -> float:
        w = self.weather
        if w in ("sun", "harsh-sun"):
            if move_type == "Fire":
                return 1.5
            if move_type == "Water":
                return 0.0 if w == "harsh-sun" else 0.5
        if w in ("rain", "heavy-rain"):
            if move_type == "Water":
                return 1.5
            if move_type == "Fire":
                return 0.0 if w == "heavy-rain" else 0.5
        return 1.0

    @property
    def terrain_rules(self) -> TerrainRules | None:
        return rules_for(self.terrain)

    def sport_mult(self, move_type: str) -> float:
        if move_type == "Electric" and self.mud_sport_turns > 0:
            return 0.33
        if move_type == "Fire" and self.water_sport_turns > 0:
            return 0.33
        return 1.0

    def weather_chip(self, battler: Battler, types: list[str]) -> tuple[int, str | None]:
        w = self.weather
        if w not in ("sand", "hail"):
            return 0, None
        immune_types = { "sand": { "Rock", "Ground", "Steel" }, "hail": { "Ice" }}.get(w, set())
        if set(types) & immune_types:
            return 0, None
        if battler.effective_item() == "Safety Goggles":
            return 0, None

        ab = battler.effective_ability()
        if ab in ("overcoat", "magic-guard") or \
           (w == "sand" and ab in ("sand-veil", "sand-force", "sand-rush")) or \
           (w == "hail" and ab in ("ice-body", "snow-cloak")):
            return 0, None

        dmg = max(1, battler.vitals.max_hp // 16)
        return dmg, (bt("field.name_buffeted_sandstorm") if w == "sand"
                     else bt("field.name_buffeted_hail"))

    def tick_weather_terrain(self) -> list[str]:
        msgs: list[str] = []
        w = self.get(Weather)
        if w is not None and w.turns_remaining is not None:
            w.turns_remaining -= 1
            if w.turns_remaining <= 0:
                msgs.append(bt(f"weather.end.{w.kind}") if w.kind in ("rain", "sun", "sand", "hail", "snow") else bt("weather.end.other", kind=w.kind.replace('_', ' ')))
                self.remove(Weather)
        t = self.get(Terrain)
        if t is not None:
            t.turns_remaining -= 1
            if t.turns_remaining <= 0:
                msgs.append(bt(f"terrain.end.{t.kind}") if t.kind in ("electric", "grassy", "psychic", "misty") else bt("terrain.end.other", kind=t.kind))
                self.remove(Terrain)
        return msgs

    def tick_global(self) -> list[str]:
        msgs: list[str] = []
        if self.echoed_voice_turns > 0:
            self.echoed_voice_turns -= 1
            if self.echoed_voice_turns == 0:
                self.echoed_voice_mult = 0
        if self.trick_room_turns > 0:
            self.trick_room_turns -= 1
            if self.trick_room_turns == 0:
                msgs.append(bt("field.twisted_dimensions_returned_normal"))
        if self.gravity_turns > 0:
            self.gravity_turns -= 1
            if self.gravity_turns == 0:
                msgs.append(bt("field.gravity_returned_normal"))
        if self.magic_room_turns > 0:
            self.magic_room_turns -= 1
            if self.magic_room_turns == 0:
                msgs.append(bt("field.magic_room_wore_off"))
        if self.wonder_room_turns > 0:
            self.wonder_room_turns -= 1
            if self.wonder_room_turns == 0:
                msgs.append(bt("field.wonder_room_wore_off"))
        if self.fairy_lock_turns > 0:
            self.fairy_lock_turns -= 1
            if self.fairy_lock_turns == 0:
                msgs.append(bt("field.grip_fairy_lock_wore"))
        if self.mud_sport_turns > 0:
            self.mud_sport_turns -= 1
            if self.mud_sport_turns == 0:
                msgs.append(bt("field.effects_mud_sport_faded"))
        if self.water_sport_turns > 0:
            self.water_sport_turns -= 1
            if self.water_sport_turns == 0:
                msgs.append(bt("field.effects_water_sport_faded"))
        return msgs
