from __future__ import annotations

from typing import TYPE_CHECKING

from ..ecs.component import Effect

if TYPE_CHECKING:
    from .battler import Battler
    from .context import Context, BattleContext, MoveContext


class Ability(Effect):
    slug: str = ""
    display_name: str = ""

    async def on_switch_in(self, ctx: BattleContext, owner: Battler) -> None:
        pass

    async def on_switch_out(self, ctx: BattleContext, owner: Battler) -> None:
        pass

    async def on_end_turn(self, ctx: BattleContext, owner: Battler) -> None:
        pass

    async def on_try_hit(self, ctx: MoveContext, owner: Battler) -> bool | None:
        pass

    async def on_type_immunity(self, ctx: MoveContext, owner: Battler, type_name: str) -> bool | None:
        pass

    async def on_modify_damage_taken(self, ctx: MoveContext, owner: Battler, damage: int) -> int | None:
        pass

    async def on_status_immunity(self, ctx: Context, owner: Battler, status: str) -> bool | None:
        pass

    async def on_stat_drop_immunity(self, ctx: Context, owner: Battler, stat: str) -> bool | None:
        pass

    async def on_modify_stat_change(self, ctx: Context, owner: Battler, stat: str, delta: int) -> int | None:
        pass

    async def on_stat_lowered(self, ctx: Context, owner: Battler, stat: str, diff: int) -> None:
        pass

    async def on_afflicted_with_status(self, ctx: Context, owner: Battler, status: str) -> None:
        pass

    async def on_ability_before_move(self, ctx: MoveContext, owner: Battler) -> bool | None:
        pass

    async def on_check_trapped(self, ctx: BattleContext, owner: Battler, fleeing: Battler) -> bool | None:
        pass

    async def on_drag_out(self, ctx: MoveContext, owner: Battler) -> bool | None:
        pass

    async def on_after_damaged(self, ctx: MoveContext, owner: Battler, damage: int) -> None:
        pass

    async def on_indirect_damage(self, ctx: Context, owner: Battler, damage: int, source: str = "") -> int | None:
        pass

    async def on_modify_drain(self, ctx: MoveContext, owner: Battler, amount: int) -> int | None:
        pass

    async def on_faint(self, ctx: BattleContext, owner: Battler) -> None:
        pass

    async def on_modify_atk(self, ctx: MoveContext, owner: Battler, value: int) -> int | None:
        pass

    async def on_modify_def(self, ctx: MoveContext, owner: Battler, value: int) -> int | None:
        pass

    async def on_modify_spa(self, ctx: MoveContext, owner: Battler, value: int) -> int | None:
        pass

    async def on_modify_spd(self, ctx: MoveContext, owner: Battler, value: int) -> int | None:
        pass

    async def on_modify_spe(self, ctx: Context, owner: Battler, value: int) -> int | None:
        pass

    async def on_modify_accuracy(self, ctx: MoveContext, owner: Battler, value: float) -> float | None:
        pass

    async def on_modify_power(self, ctx: MoveContext, owner: Battler, power: int) -> int | None:
        pass

    async def on_modify_damage(self, ctx: MoveContext, owner: Battler, damage: int) -> int | None:
        pass

    async def on_modify_crit_multiplier(self, ctx: MoveContext, owner: Battler, multiplier: float) -> float | None:
        pass

    async def on_modify_crit_stage(self, ctx: MoveContext, owner: Battler, stage: int) -> int | None:
        pass

    async def on_check_crit_immune(self, ctx: MoveContext, owner: Battler) -> bool | None:
        pass

    async def on_check_accuracy(self, ctx: MoveContext, owner: Battler) -> bool | None:
        pass

    async def on_bypass_substitute(self, ctx: MoveContext, owner: Battler) -> bool | None:
        pass

    async def on_bounce_move(self, ctx: MoveContext, owner: Battler) -> bool | None:
        pass

    async def on_suppress_secondary_effect(self, ctx: MoveContext, owner: Battler) -> bool | None:
        pass

    async def on_modify_secondary_chance(self, ctx: MoveContext, owner: Battler, chance: int) -> int | None:
        pass

    async def on_modify_pp_cost(self, ctx: MoveContext, owner: Battler, cost: int) -> int | None:
        pass

    async def on_modify_priority(self, ctx: MoveContext, owner: Battler, priority: int) -> int | None:
        pass

    async def on_block_mental_move(self, ctx: MoveContext, owner: Battler, move_slug: str) -> bool | None:
        pass

    async def on_modify_move_type(self, ctx: MoveContext, owner: Battler, move_type: str) -> str | None:
        pass

    async def on_check_flinch_immune(self, ctx: MoveContext, owner: Battler) -> bool | None:
        pass

    async def on_modify_weight(self, ctx: MoveContext, owner: Battler, weight_kg: float) -> float | None:
        pass

    async def on_flinched(self, ctx: MoveContext, owner: Battler) -> None:
        pass

    async def on_modify_hits(self, ctx: MoveContext, owner: Battler, min_hits: int, max_hits: int) -> tuple[int, int] | None:
        pass

    async def on_modify_type_effectiveness(self, ctx: MoveContext, owner: Battler, effectiveness: float) -> float | None:
        pass

    async def on_negates_burn_penalty(self, ctx: MoveContext, owner: Battler) -> bool | None:
        pass

    async def on_negates_paralysis_penalty(self, ctx: Context, owner: Battler) -> bool | None:
        pass

    async def on_ally_block(self, ctx: Context, owner: Battler, target: Battler, kind: str) -> bool | None:
        pass

    async def on_before_switch_in(self, ctx: BattleContext, owner: Battler) -> None:
        pass

    async def on_early_residual(self, ctx: BattleContext, owner: Battler) -> None:
        pass

    async def on_prepare_hit(self, ctx: MoveContext, owner: Battler) -> None:
        pass

    async def on_fractional_priority(self, ctx: MoveContext, owner: Battler, bonus: float, priority: int) -> float | None:
        pass

    async def on_set_accuracy(self, ctx: MoveContext, owner: Battler, value: float) -> float | None:
        pass

    async def on_accuracy_modifier(self, ctx: MoveContext, owner: Battler, modifier: int) -> int | None:
        pass

    async def on_ignore_accuracy_boost(self, ctx: MoveContext, owner: Battler) -> bool | None:
        pass

    async def on_ignore_evasion(self, ctx: MoveContext, owner: Battler) -> bool | None:
        pass

    async def on_ignore_type_immunity(self, ctx: MoveContext, owner: Battler, move_type: str) -> bool | None:
        pass

    async def on_ignore_offensive_boosts(self, ctx: MoveContext, owner: Battler) -> bool | None:
        pass

    async def on_ignore_defensive_boosts(self, ctx: MoveContext, owner: Battler) -> bool | None:
        pass

    async def on_modify_stab(self, ctx: MoveContext, owner: Battler, stab: float) -> float | None:
        pass

    async def on_source_base_power(self, ctx: MoveContext, owner: Battler, power: int) -> int | None:
        pass

    async def on_source_modify_atk(self, ctx: MoveContext, owner: Battler, value: int) -> int | None:
        pass

    async def on_source_modify_spa(self, ctx: MoveContext, owner: Battler, value: int) -> int | None:
        pass
