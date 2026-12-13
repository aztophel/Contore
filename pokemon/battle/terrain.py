from __future__ import annotations

from typing import TYPE_CHECKING

from .battler import Battler
from .context import BattleContext
from .move_spec import MoveTarget
from .text import bt

if TYPE_CHECKING:
    from .field import Field

NEUTRAL = 4096


def _affected(mon: Battler, field: Field, *, ignore_ability: bool = False) -> bool:
    return mon.is_grounded(field=field, ignore_ability=ignore_ability) and not mon.is_semi_invulnerable()


class TerrainRules:
    kind: str = ""
    display: str = ""

    @staticmethod
    def boost_modifier(gen: int) -> int:
        return 6144 if gen <= 7 else 5325

    def base_power_modifier(self, attacker: Battler, defender: Battler, move_type: str, move_slug: str,
                            field: Field, gen: int, *, defender_ignores_ability: bool = False) -> int:
        return NEUTRAL

    async def on_residual(self, ctx: BattleContext, battler: Battler) -> None: ...

    def blocks_status(self, target: Battler, status: str, field: Field) -> str | None:
        return None

    def blocks_volatile(self, target: Battler, volatile: str, field: Field, gen: int) -> str | None:
        return None

    def blocks_priority_move(self, user: Battler, target: Battler, spec, field: Field) -> bool:
        return False


class ElectricTerrain(TerrainRules):
    kind, display = "electric", "Electric Terrain"

    def base_power_modifier(self, attacker, defender, move_type, move_slug, field, gen, *, defender_ignores_ability=False):
        if move_type == "Electric" and _affected(attacker, field):
            return self.boost_modifier(gen)
        return NEUTRAL

    def blocks_status(self, target, status, field):
        if status == "sleep" and _affected(target, field):
            return bt("terrain.electric_terrain_prevented_sleep")
        return None

    def blocks_volatile(self, target, volatile, field, gen):
        if volatile == "yawn" and _affected(target, field):
            return bt("terrain.target_protected_electric_terrain", target=target.name)
        return None


class GrassyTerrain(TerrainRules):
    kind, display = "grassy", "Grassy Terrain"
    WEAKENED = frozenset({"earthquake", "bulldoze", "magnitude"})

    def base_power_modifier(self, attacker, defender, move_type, move_slug, field, gen, *, defender_ignores_ability=False):
        if move_slug in self.WEAKENED and _affected(defender, field, ignore_ability=defender_ignores_ability):
            return 2048
        if move_type == "Grass" and _affected(attacker, field):
            return self.boost_modifier(gen)
        return NEUTRAL

    async def on_residual(self, ctx, battler):
        if battler.fainted or not _affected(battler, ctx.field) or battler.is_semi_invulnerable():
            return
        healed = battler.heal(max(1, battler.vitals.max_hp // 16))
        if healed:
            ctx.engine.log.append(bt("terrain.battler_hp_restored_grassy", battler=battler.name))


class MistyTerrain(TerrainRules):
    kind, display = "misty", "Misty Terrain"

    def base_power_modifier(self, attacker, defender, move_type, move_slug, field, gen, *, defender_ignores_ability=False):
        if move_type == "Dragon" and _affected(defender, field, ignore_ability=defender_ignores_ability):
            return 2048
        return NEUTRAL

    def blocks_status(self, target, status, field):
        if _affected(target, field):
            return bt("terrain.misty_terrain_blocked_status")
        return None

    def blocks_volatile(self, target, volatile, field, gen):
        if volatile == "confusion" and gen >= 7 and _affected(target, field):
            return bt("terrain.target_surrounds_itself_protective", target=target.name)
        return None


class PsychicTerrain(TerrainRules):
    kind, display = "psychic", "Psychic Terrain"

    def base_power_modifier(self, attacker, defender, move_type, move_slug, field, gen, *, defender_ignores_ability=False):
        if move_type == "Psychic" and _affected(attacker, field):
            return self.boost_modifier(gen)
        return NEUTRAL

    def blocks_priority_move(self, user, target, spec, field):
        if spec.priority <= 0 or spec.target is MoveTarget.USER:
            return False
        if target.is_semi_invulnerable() or target.side is user.side:
            return False
        return target.is_grounded(field=field)


_RULES: dict[str, TerrainRules] = {r.kind: r for r in (ElectricTerrain(), GrassyTerrain(), MistyTerrain(), PsychicTerrain())}


def rules_for(kind: str | None) -> TerrainRules | None:
    return _RULES.get(kind) if kind else None
