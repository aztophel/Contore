from __future__ import annotations

import json
from contextvars import ContextVar
from dataclasses import dataclass, field
from enum import Enum, Flag, auto
from typing import TYPE_CHECKING, Any

from config import DATA_DIR

if TYPE_CHECKING:
    pass


REVIVAL_PIVOT = "revival-blessing"

DRAIN_HEAL = "drain"
LEECH_SEED_HEAL = "leech-seed"
WISH_HEAL = "wish"
Z_POWER_HEAL = "z-power"

Z_POWERED_MOVE: ContextVar[bool] = ContextVar("z_powered_move", default=False)
MEGA_SOL_MOVING: ContextVar[bool] = ContextVar("mega_sol_moving", default=False)
RIPEN_BERRY: ContextVar[bool] = ContextVar("ripen_berry", default=False)
COPYING_BOOST: ContextVar[bool] = ContextVar("copying_boost", default=False)


class MoveCategory(Enum):
    PHYSICAL = "physical"
    SPECIAL = "special"
    STATUS = "status"


class MoveTarget(Enum):
    SELECTED_POKEMON = "selected-pokemon"
    ALL_OPPONENTS = "all-opponents"
    ALL_OTHER_POKEMON = "all-other-pokemon"
    RANDOM_OPPONENT = "random-opponent"
    USER = "user"
    USER_OR_ALLY = "ally"
    USERS_FIELD = "users-field"
    OPPONENTS_FIELD = "opponents-field"
    ENTIRE_FIELD = "entire-field"
    USER_AND_ALLIES = "user-and-allies"
    ALL_POKEMON = "all-pokemon"

    @classmethod
    def from_pokeapi(cls, raw: str) -> MoveTarget:
        try:
            return cls(raw)
        except ValueError:
            return cls.SELECTED_POKEMON


class MoveFlag(Flag):
    NONE = 0
    CONTACT = auto()
    SOUND = auto()
    BULLET = auto()
    PUNCH = auto()
    BITE = auto()
    PULSE = auto()
    POWDER = auto()
    DANCE = auto()
    RECHARGE = auto()
    SUBSTITUTE_BYPASS = auto()
    PROTECT_BYPASS = auto()
    SLICING = auto()
    WIND = auto()
    DEFROST = auto()
    THAWS_TARGET = auto()


@dataclass
class StatChange:
    stat: str
    change: int


@dataclass
class MoveSpec:
    slug: str
    display_name: str
    type_name: str
    category: MoveCategory
    base_power: int | None
    accuracy: int | None
    pp: int
    priority: int = 0
    target: MoveTarget = MoveTarget.SELECTED_POKEMON
    flags: MoveFlag = MoveFlag.NONE
    min_hits: int = 1
    max_hits: int = 1
    crit_rate_stage: int = 0
    always_hits: bool = False
    is_ohko: bool = False

    ailment: str | None = None
    ailment_chance: int = 0
    stat_changes: tuple[StatChange, ...] = field(default_factory=tuple)
    stat_chance: int = 0
    flinch_chance: int = 0
    drain: int = 0
    healing: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "slug": self.slug, "display_name": self.display_name,
            "type_name": self.type_name, "category": self.category.value,
            "base_power": self.base_power, "accuracy": self.accuracy,
            "pp": self.pp, "priority": self.priority, "target": self.target.value,
            "flags": self.flags.value, "min_hits": self.min_hits, "max_hits": self.max_hits,
            "crit_rate_stage": self.crit_rate_stage, "always_hits": self.always_hits,
            "is_ohko": self.is_ohko, "ailment": self.ailment,
            "ailment_chance": self.ailment_chance,
            "stat_changes": [{"stat": sc.stat, "change": sc.change} for sc in self.stat_changes],
            "stat_chance": self.stat_chance, "flinch_chance": self.flinch_chance,
            "drain": self.drain, "healing": self.healing,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> MoveSpec:
        return cls(
            slug=data["slug"], display_name=data["display_name"], type_name=data["type_name"],
            category=MoveCategory(data["category"]), base_power=data["base_power"],
            accuracy=data["accuracy"], pp=data["pp"], priority=data.get("priority", 0),
            target=MoveTarget(data.get("target", "selected-pokemon")),
            flags=MoveFlag(data.get("flags", 0)),
            min_hits=data.get("min_hits", 1), max_hits=data.get("max_hits", 1),
            crit_rate_stage=data.get("crit_rate_stage", 0),
            always_hits=data.get("always_hits", False), is_ohko=data.get("is_ohko", False),
            ailment=data.get("ailment"), ailment_chance=data.get("ailment_chance", 0),
            stat_changes=tuple(StatChange(sc["stat"], sc["change"]) for sc in data.get("stat_changes", [])),
            stat_chance=data.get("stat_chance", 0), flinch_chance=data.get("flinch_chance", 0),
            drain=data.get("drain", 0), healing=data.get("healing", 0),
        )

    @classmethod
    def from_pokeapi_response(cls, move_dict: dict[str, Any]) -> MoveSpec:
        flags = MoveFlag.NONE
        flag_map = {
            "makes_contact": MoveFlag.CONTACT, "sound": MoveFlag.SOUND,
            "bullet": MoveFlag.BULLET, "punch": MoveFlag.PUNCH,
            "bite": MoveFlag.BITE, "pulse": MoveFlag.PULSE,
            "powder": MoveFlag.POWDER, "dance": MoveFlag.DANCE,
            "recharge": MoveFlag.RECHARGE,
        }
        for key, flag in flag_map.items():
            if move_dict.get(key):
                flags |= flag
        if move_dict.get("sound"):
            flags |= MoveFlag.SUBSTITUTE_BYPASS

        return cls(
            slug=move_dict["name"],
            display_name=move_dict.get("display_name", move_dict["name"]),
            type_name=move_dict["type"],
            category=MoveCategory(move_dict["category"]),
            base_power=move_dict.get("power"),
            accuracy=move_dict.get("accuracy"),
            pp=move_dict.get("pp", 5),
            priority=move_dict.get("priority", 0),
            target=MoveTarget.from_pokeapi(move_dict.get("target", "selected-pokemon")),
            flags=flags,
            min_hits=move_dict.get("min_hits", 1),
            max_hits=move_dict.get("max_hits", 1),
            crit_rate_stage=move_dict.get("crit_rate", 0),
            always_hits=bool(move_dict.get("always_hits")),
            is_ohko=bool(move_dict.get("is_ohko")),
            ailment=move_dict.get("ailment"),
            ailment_chance=move_dict.get("ailment_chance", 0),
            stat_changes=tuple(
                StatChange(sc["stat"], sc["change"]) for sc in move_dict.get("stat_changes", [])
            ),
            stat_chance=move_dict.get("stat_chance", 0),
            flinch_chance=move_dict.get("flinch_chance", 0),
            drain=move_dict.get("drain", 0),
            healing=move_dict.get("healing", 0),
        )


_REFLECTABLE_MOVES: frozenset[str] | None = None
_REFLECTABLE_FROM_GEN = { "heal-block": 5 }


def is_reflectable(slug: str, gen: int | None = None) -> bool:
    global _REFLECTABLE_MOVES
    if _REFLECTABLE_MOVES is None:
        _REFLECTABLE_MOVES = frozenset(json.loads((DATA_DIR / "reflectable_moves.json").read_text(encoding="utf-8")))
    if gen is not None and gen < _REFLECTABLE_FROM_GEN.get(slug, 0):
        return False
    return slug in _REFLECTABLE_MOVES


_SUB_BYPASS: dict[str, frozenset[str]] | None = None


def bypasses_substitute_move(slug: str, gen: int) -> bool:
    global _SUB_BYPASS
    if _SUB_BYPASS is None:
        raw = json.loads((DATA_DIR / "substitute_bypass.json").read_text(encoding="utf-8"))
        _SUB_BYPASS = {g: frozenset(v) for g, v in raw.items()}
    return slug in _SUB_BYPASS.get(str(max(3, min(9, gen))), frozenset())


_SELF_BOOST_MOVES: frozenset[str] | None = None


def _self_boost_moves() -> frozenset[str]:
    global _SELF_BOOST_MOVES
    if _SELF_BOOST_MOVES is None:
        _SELF_BOOST_MOVES = frozenset(json.loads((DATA_DIR / "self_boost_moves.json").read_text(encoding="utf-8")))
    return _SELF_BOOST_MOVES
