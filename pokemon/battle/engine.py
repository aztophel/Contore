from __future__ import annotations

import asyncio
from dataclasses import dataclass, replace

from core.i18n import DEFAULT_LANGUAGE

from random import choice, randint, random

from ..dex.items_repo import CHOICE_ITEM_STAT
from ..dex.moves_repo import FORCE_SWITCH_MOVES
from ..dex.species import get_default_repository
from ..ecs.events import EventBus
from ..generations.base_stats import apply_to_battler
from ..generations.ruleset import GenerationRuleset
from ..generations.species_types import apply_to_battler as apply_types
from ..ui.actions import HEAL_BLOCKED_REASON, THROAT_CHOP_REASON, BattleAction, ForfeitAction, ItemAction, LegalMove, MoveAction, PassAction, RunAction, SwitchAction
from . import damage as _damage_mod
from . import forms
from .ability import Ability
from .ability_util import attacker_breaks_mold
from .bag import use_bag_item
from .battler import Battler, _Ingrain, _MagnetRise, _PowerTrickMarker
from .context import BattleContext, MoveContext
from .damage import _apply_drain_recoil, check_accuracy
from .field import GRAVITY_BANNED_MOVES, Field, Side
from .items import HeldItem, ItemRegistry
from .mega import mega_status, perform_mega_evolution
from .move import Move
from .move_spec import MEGA_SOL_MOVING, REVIVAL_PIVOT, Z_POWERED_MOVE, MoveCategory, MoveFlag, MoveTarget, is_reflectable
from .moves.recovery import heal_blocked_move
from .moves.volatile_moves import SnatchActive, is_snatchable
from .volatile_base import HealBlocked
from .moves.misc_status import AquaRing, FollowMeActive, HelpingHandActive, Imprison, IngrainTick, MagnetRiseTick
from .registry import AbilityRegistry, MoveRegistry
from .side_conditions import apply_entry_hazards
from .targeting import needs_target_prompt
from .gimmick_actions import perform_dynamax, powered_move
from .moves.gimmick_moves import z_called_move
from .gimmicks import gimmick_status, perform_terastallize, tick_dynamax, z_option
from .volatile import Attract, Commanding, Gen1Trapped, Gen1Trapping, Bide, Charging, SkyDropLink, SkyDropped, Curse, DestinyBond, Disable, Encore, Flinch, FocusEnergy, LeechSeed, LockedMove, MustRecharge, PerishSong, ProtectionActive, Substitute, Taunt, ThroatChopped, Torment
from .volatile_base import Confusion, EndureActive, GastroAcid
from .text import bt, in_battle_language

_SIDE_OR_FIELD_TARGETS = frozenset((MoveTarget.ENTIRE_FIELD, MoveTarget.ALL_POKEMON, MoveTarget.OPPONENTS_FIELD, MoveTarget.USERS_FIELD, MoveTarget.USER_AND_ALLIES))


@dataclass
class FaintRecord:
    fainted: Battler
    recipients: list[Battler]
    exp_share_holders: list[Battler]


SELF_SWITCH_MOVES = frozenset({ "u-turn", "volt-switch", "flip-turn", "parting-shot", "teleport", "baton-pass", "chilly-reception", "shed-tail" })


def powered_move_locks_choice(move: Move, powered: bool, choice_item: bool) -> bool:
    if not powered:
        return True
    return choice_item and move.powered == "z" and move.category is MoveCategory.STATUS


class BattleEngine:
    def __init__(self, field: Field, abilities: AbilityRegistry, moves: MoveRegistry, items: ItemRegistry, ruleset: GenerationRuleset, lang: str = DEFAULT_LANGUAGE):
        self.lang = lang
        self.field = field
        self.abilities = abilities
        self.moves = moves.for_generation(ruleset.number)
        self.items = items
        self.ruleset = ruleset
        self.events = EventBus()
        self._apply_generation_base_stats()
        self.log: list[str] = []
        self.log_start = 0
        self.turn_log_start = 0
        self.trainer_names: dict[int | str, str] = {}
        self.turn_number = 0
        self.conclusion: str | None = None
        self.on_throw = None
        self._concluded_winner: Side | None = None
        self.catch = None
        self._queued: dict[int, object] = {}
        self.last_successful_move_this_turn: str | None = None
        self.last_move_global: str | None = None
        self.last_move_global_powered: str | None = None

        self._pending: dict[tuple[int, int], BattleAction] = {}
        self._awaiting_replacement: dict[int, list[int]] = {}
        self._pivot_slots: dict[tuple[int, int], str] = {}
        self._ability_trapped: set[int] = set()
        self._mid_turn: tuple | None = None
        self._pending_pivot: dict | None = None
        self._left_slot: dict[int, tuple] = {}
        self._qmeta: dict[int, dict] = {}
        self._queue: list | None = None
        self._pursuit_target: Battler | None = None
        self._shed_tail_hp: int = 0
        self._battle_started = False
        self.escape_attempts = 0
        self.idle_deadline: float = 0.0
        self.idle_seconds: float | None = None
        self.idle_task = None
        self.busy_messages = 0
        self.last_busy_message_id: int | None = None
        self.faint_records: list[FaintRecord] = []
        self.ui_lock = asyncio.Lock()
        self.ui_epoch = 0
        self.forfeited_by = None

        for battler in self.field.all_battlers():
            self.sync_ability_and_item(battler)

    def sync_ability_and_item(self, battler: Battler) -> None:
        old_ability = next((c for c in battler.effects() if isinstance(c, Ability)), None)
        if old_ability is not None:
            battler.remove(type(old_ability), self.events)
        if not battler.has(GastroAcid):
            battler.add(self.abilities.get(battler.effective_ability()), self.events)

        old_item = next((c for c in battler.effects() if isinstance(c, HeldItem)), None)
        if old_item is not None:
            battler.remove(type(old_item), self.events)
        battler.add(self.items.get(battler.effective_item()), self.events)

    async def _process_faints(self, battle_ctx: BattleContext) -> None:
        self._release_sky_drops()
        for b in list(self.field.all_battlers()):
            seq = b.vitals.faint_seq
            if b.fainted and seq and b.faint_seq_done != seq:
                b.faint_seq_done = seq
                self._record_faint(b)
                await b.consult("on_faint", battle_ctx)
                for other in list(self.field.all_battlers()):
                    if not other.fainted:
                        await other.consult("on_any_faint", battle_ctx, b)

    def make_faint_record(self, fainted: Battler) -> FaintRecord | None:
        side = fainted.side
        if side is None:
            return None

        foes = self.field.other_side(side)
        recipients = [b for b in foes.roster if not b.fainted and fainted.id in b.faced]
        holders = [b for b in foes.roster
                   if not b.fainted and b not in recipients and b.identity.held_item == "Exp. Share"]
        return FaintRecord(fainted, recipients, holders)

    def _record_faint(self, fainted: Battler) -> None:
        record = self.make_faint_record(fainted)
        if record is not None:
            self.faint_records.append(record)

    def _record_participation(self) -> None:
        side_a = [b for b in self.field.side_a.active if b is not None and not b.fainted]
        side_b = [b for b in self.field.side_b.active if b is not None and not b.fainted]
        for a in side_a:
            for b in side_b:
                a.faced.add(b.id)
                b.faced.add(a.id)

    @in_battle_language
    async def attempt_escape(self, battle_ctx: BattleContext, battler: Battler) -> bool:
        self.escape_attempts += 1
        if self._escape_guaranteed(battler):
            return True
        if not self.can_escape(battler) or self.field.fairy_lock_turns > 0:
            return False
        foe = next(iter(self.field.opponents_of(battler)), None)
        if foe is None:
            return True

        mine = await battler.stat_async("spe", battle_ctx)
        theirs = await foe.stat_async("spe", battle_ctx)
        odds = (mine * 32) // max(1, theirs // 4) + 30 * self.escape_attempts
        return odds >= 256 or randint(0, 255) < odds

    async def _run_update(self, battle_ctx: BattleContext) -> None:
        for b in self.field.all_battlers():
            if not b.fainted:
                await b.consult("on_update", battle_ctx)

    def resync_items(self) -> None:
        for b in self.field.all_battlers():
            self.sync_ability_and_item(b)

    def _battle_ctx(self) -> BattleContext:
        return BattleContext(engine=self, field=self.field)

    @property
    def sides(self) -> list[Side]:
        return [self.field.side_a, self.field.side_b]

    def legal_moves(self, battler: Battler) -> list[LegalMove]:
        side = self.field.side_of(battler)
        choice_lock = battler.choice_locked_move
        if choice_lock and (battler.identity.held_item not in CHOICE_ITEM_STAT and battler.effective_ability() != "gorilla-tactics"
                            or not any(s.move_slug == choice_lock for s in battler.moves.slots)):
            battler.choice_locked_move = choice_lock = None

        taunt = battler.get(Taunt)
        disable = battler.get(Disable)
        encore = battler.get(Encore)
        must_recharge = battler.has(MustRecharge)
        torment = battler.has(Torment)
        imprisoned = {
            sl.move_slug for foe in (self.field.other_side(side).active if side is not None else ())
            if foe is not None and not foe.fainted and foe.has(Imprison) for sl in foe.moves.slots
        }
        out: list[LegalMove] = []
        for slot in battler.moves.slots:
            spec = self.moves.spec(slot.move_slug)
            disabled, reason = slot.disabled, slot.disabled_reason
            if must_recharge:
                disabled, reason = True, "Must recharge"
            elif slot.pp <= 0:
                disabled, reason = True, "No PP"
            elif encore and encore.move_slug != slot.move_slug:
                disabled, reason = True, "Encored"
            elif choice_lock and choice_lock != slot.move_slug:
                disabled, reason = True, "Choice-locked"
            elif disable is not None and disable.move_slug == slot.move_slug:
                disabled, reason = True, "Disabled"
            elif self.field.gravity and slot.move_slug in GRAVITY_BANNED_MOVES:
                disabled, reason = True, "Gravity"
            elif taunt is not None and spec.category is MoveCategory.STATUS:
                disabled, reason = True, "Taunted"
            elif spec.category is MoveCategory.STATUS and battler.effective_item() == "Assault Vest" and self.ruleset.number >= 6:
                disabled, reason = True, "Assault Vest"
            elif slot.move_slug == "belch" and not battler.ate_berry:
                disabled, reason = True, "No berry eaten"
            elif slot.move_slug == "stuff-cheeks" and not (battler.identity.held_item or "").endswith("Berry"):
                disabled, reason = True, "No berry"
            elif not battler.dynamax_turns and heal_blocked_move(battler, slot.move_slug, self.ruleset.number):
                disabled, reason = True, HEAL_BLOCKED_REASON
            elif battler.has(ThroatChopped) and MoveFlag.SOUND in spec.flags:
                disabled, reason = True, THROAT_CHOP_REASON
            elif torment and slot.move_slug != "struggle" and battler.last_move_id == slot.move_slug:
                disabled, reason = True, "Tormented"
            elif imprisoned and slot.move_slug in imprisoned:
                disabled, reason = True, "Imprisoned"
            out.append(LegalMove(
                slug=slot.move_slug, display_name=spec.display_name, type_name=spec.type_name,
                category=spec.category, pp_current=slot.pp, pp_max=slot.max_pp,
                disabled=disabled, disabled_reason=reason,
                needs_target_prompt=needs_target_prompt(spec.target, side) if side is not None else False
            ))

        return out

    async def effective_move_type(self, battler: Battler, move_slug: str) -> str:
        move = self.moves.get(move_slug)
        ctx = MoveContext(battle=self._battle_ctx(), move=move, user=battler)
        move_type = await move.on_modify_type(ctx, None, move.spec.type_name) or move.spec.type_name
        return await self.events.reduce("on_modify_move_type", ctx, move_type)

    def is_awaiting_revival(self, side: Side) -> bool:
        return any(key[0] == id(side) and kind == REVIVAL_PIVOT for key, kind in self._pivot_slots.items())

    def revivable(self, side: Side, user: Battler) -> list[Battler]:
        return [b for b in side.roster if b is not None and b.fainted and b is not user and b.owner_id == user.owner_id]

    def legal_switches(self, side: Side, battler: Battler | None = None) -> list[Battler]:
        for (side_key, slot), kind in self._pivot_slots.items():
            if side_key == id(side) and kind == REVIVAL_PIVOT:
                return self.revivable(side, side.active[slot])
        if any(key[0] == id(side) for key in self._pivot_slots) or self.is_awaiting_replacement(side):
            return side.alive_bench()
        if battler is not None:
            return [] if self.is_trapped(battler) else side.alive_bench()
        living = [b for b in side.active if b is not None and not b.fainted]
        if living and all(self.is_trapped(b) for b in living):
            return []
        return side.alive_bench()

    def is_trapped(self, battler: Battler | None) -> bool:
        if battler is None or battler.fainted:
            return False
        gen = self.ruleset.number
        if gen >= 4 and battler.effective_item() == "Shed Shell":
            return False
        if gen >= 6 and "Ghost" in battler.effective_types():
            return False
        if any(getattr(v, "traps_switching", False) for v in battler.effects()):
            return True
        return id(battler) in self._ability_trapped

    def _escape_guaranteed(self, battler: Battler) -> bool:
        gen = self.ruleset.number
        return (
            gen >= 3 and battler.effective_ability() == "run-away"
         or gen >= 2 and battler.effective_item() == "Smoke Ball"
         or gen >= 6 and "Ghost" in battler.effective_types()
        )

    def can_escape(self, battler: Battler | None) -> bool:
        if battler is None or self._escape_guaranteed(battler):
            return True
        return not (any(getattr(v, "traps_switching", False) for v in battler.effects()) or id(battler) in self._ability_trapped)

    @in_battle_language
    async def refresh_trapping(self) -> None:
        battle_ctx = self._battle_ctx()
        trapped: set[int] = set()
        for side in self.sides:
            foes = [f for s in self.sides if s is not side for f in s.active if f is not None and not f.fainted]
            for b in side.active:
                if b is None or b.fainted:
                    continue
                for foe in foes:
                    if await foe.consult_first("on_check_trapped", battle_ctx, b):
                        trapped.add(id(b))
                        break
        self._ability_trapped = trapped

    @staticmethod
    def must_recharge(battler: Battler | None) -> bool:
        return battler is not None and not battler.fainted and battler.has(MustRecharge)

    @staticmethod
    def recharge_action(battler: Battler) -> MoveAction:
        return MoveAction(user=battler, move_slug="struggle")

    @in_battle_language
    async def submit_action(self, side: Side, action: BattleAction) -> None:
        if (not self._awaiting_replacement and not isinstance(action, ForfeitAction)
                and self.must_recharge(action.user) and action != self.recharge_action(action.user)):
            action = self.recharge_action(action.user)
        if isinstance(action, MoveAction) and action.mega:
            status = self.mega_status(action.user)
            if status is None or status[0] != "ready":
                action = replace(action, mega=False)
        if isinstance(action, MoveAction) and action.gimmick:
            ready = gimmick_status(self, action.user, action.gimmick) == "ready"
            if action.gimmick == "z":
                ready = ready and z_option(self, action.user, action.move_slug) is not None
            if not ready:
                action = replace(action, gimmick=None)
        self._pending[self._pending_key(side, action)] = action

    def _apply_generation_base_stats(self) -> None:
        repo = get_default_repository()
        for side in self.sides:
            for b in side.roster:
                b.generation = self.ruleset.number
                sp = repo.get(b.identity.species_id)
                if sp is not None:
                    apply_to_battler(b, self.ruleset.number, sp.base_stats)
                    apply_types(b, self.ruleset.number, sp.types)

    def others_will_act(self) -> bool:
        return bool(self._queue)

    def will_move(self, battler: Battler):
        return self._queued.get(id(battler))

    @staticmethod
    def _pending_key(side: Side, action: BattleAction) -> tuple[int, int]:
        return (id(side), id(action.user))

    def has_pending(self, side: Side) -> bool:
        return any(key[0] == id(side) for key in self._pending)

    def has_action(self, side: Side, battler: Battler) -> bool:
        return (id(side), id(battler)) in self._pending

    def retract_actions(self, side: Side, battlers) -> int:
        return sum(1 for b in battlers if self._pending.pop((id(side), id(b)), None) is not None)

    def chosen_replacements(self, side: Side) -> list[Battler]:
        return [a.replacement for k, a in self._pending.items() if k[0] == id(side) and isinstance(a, SwitchAction)]

    def _side_ready(self, side: Side) -> bool:
        if (id(side), id(None)) in self._pending:
            return True
        return all((id(side), id(b)) in self._pending for b in side.active if b is not None and not b.fainted) and self.has_pending(side)

    def is_awaiting_replacement(self, side: Side) -> bool:
        return bool(self._awaiting_replacement.get(id(side)))

    @property
    def ready_to_resolve(self) -> bool:
        if self._awaiting_replacement:
            return all(sum(1 for k in self._pending if k[0] == id(s)) >= len(self._awaiting_replacement[id(s)]) for s in self.sides if id(s) in self._awaiting_replacement)
        return all(self._side_ready(s) for s in self.sides if s.has_any_left())

    def conclude(self, winner: Side | None, reason: str) -> None:
        if self.conclusion is None:
            self.conclusion, self._concluded_winner = reason, winner

    @property
    def is_over(self) -> bool:
        return self.conclusion is not None or any(not s.has_any_left() for s in self.sides)

    @property
    def winner(self) -> Side | None:
        if self.conclusion is not None:
            return self._concluded_winner
        alive = [s for s in self.sides if s.has_any_left()]
        if len(alive) == 1:
            return alive[0]
        if alive:
            return None
        if self.ruleset.number <= 4:
            return None
        last = max((b for s in self.sides for b in s.roster), key=lambda b: b.vitals.faint_seq, default=None)
        if last is None or last.vitals.faint_seq == 0:
            return None
        return next((s for s in self.sides if last in s.roster), None)

    def trainer_name(self, trainer_id: int | str | None, default: str | None = None) -> str:
        if default is None:
            default = bt("engine.the_trainer")
        if trainer_id is None:
            return default
        name = self.trainer_names.get(trainer_id)
        if name:
            return name
        return trainer_id if isinstance(trainer_id, str) else default

    @in_battle_language
    async def start(self) -> None:
        await self._start()
        await self.refresh_trapping()

    @in_battle_language
    async def resolve_turn(self) -> None:
        await self._resolve_turn()
        await tick_dynamax(self)
        await self.refresh_trapping()

    async def _start(self) -> None:
        if self._battle_started:
            return
        self._battle_started = True
        battle_ctx = self._battle_ctx()
        for side in self.sides:
            for b in side.active:
                if b is not None:
                    b.reset_status_penalties()
                    await b.consult("on_before_switch_in", battle_ctx)

        for side in self.sides:
            for b in side.active:
                if b is not None:
                    await forms.primal_reversion(self, battle_ctx, b)

        leads = [b for side in self.sides for b in side.active if b is not None]
        for b in sorted(leads, key=lambda b: b.effective_ability() != "neutralizing-gas"):
            await b.consult("on_switch_in", battle_ctx)

        self._record_participation()
        await forms.reconcile(self, battle_ctx)

    async def _resolve_turn(self) -> None:
        self.log_start = len(self.log)
        if not self._awaiting_replacement:
            self.turn_log_start = self.log_start
        battle_ctx = self._battle_ctx()

        if not self._battle_started:
            await self._start()
        if not self._awaiting_replacement:
            for battler in self.field.all_battlers():
                battler.turns_active += 1

        actions = dict(self._pending)
        self._pending.clear()

        was_fainted = {b.id: b.fainted for b in self.field.all_battlers()}

        if self._awaiting_replacement:
            for side in self.sides:
                slots = self._awaiting_replacement.get(id(side))
                if not slots:
                    continue

                for action in [a for k, a in actions.items() if k[0] == id(side) and isinstance(a, SwitchAction)]:
                    if not slots:
                        break
                    user = action.user
                    idx = side.active.index(user) if user in side.active else None
                    slot = idx if idx in slots else slots[0]
                    slots.remove(slot)
                    if self._pivot_slots.get((id(side), slot)) == REVIVAL_PIVOT:
                        del self._pivot_slots[(id(side), slot)]
                        await self._revive_teammate(battle_ctx, side, side.active[slot], action.replacement)
                    elif (id(side), slot) in self._pivot_slots:
                        kind = self._pivot_slots.pop((id(side), slot))
                        substitute_hp = self._shed_tail_hp if kind == "shed-tail" else None
                        if kind == "shed-tail":
                            self._shed_tail_hp = 0
                        await self._do_switch(battle_ctx, side, slot, action.replacement, baton=(kind == "baton-pass"), substitute_hp=substitute_hp)
                    else:
                        await self._do_switch_in(battle_ctx, side, slot, action.replacement)
                if not slots:
                    del self._awaiting_replacement[id(side)]

            if not self.is_over:
                for side in self.sides:
                    if id(side) in self._awaiting_replacement:
                        continue
                    again = [i for i, b in enumerate(side.active) if b is not None and b.fainted]
                    if again and side.alive_bench():
                        self._awaiting_replacement[id(side)] = again[:len(side.alive_bench())]

            if self._pending_pivot is not None and not self._awaiting_replacement and self._begin_pivot([], was_fainted, resume=False):
                return
            if self._mid_turn is not None and not self._awaiting_replacement:
                rest, saved_fainted = self._mid_turn
                self._mid_turn = None
                await self._run_actions(battle_ctx, rest, saved_fainted)
            return

        self.turn_number += 1
        for b in self.field.all_battlers():
            b.acted_this_turn = False
        for b in self.field.all_battlers():
            b.used_item_this_turn = False
        self._left_slot = {}
        self._qmeta = {}
        active = self.field.all_battlers()
        for b in active:
            b.attacked_by = [e for e in b.attacked_by if e[0] in active]
        for a in actions.values():
            if isinstance(a, ForfeitAction):
                forfeiter = self.field.side_of(a.user)
                foe = next((s for s in self.sides if s is not forfeiter), None)
                who = self.trainer_name(a.user.owner_id or forfeiter.trainer_id)
                self.log.append(bt("engine.you_ran_away_safely") if foe is not None and foe.wild_encounter is not None
                                else bt("engine.who_forfeited_battle", who=who))
                self.conclude(foe, "forfeit")
                return

        for a in actions.values():
            if isinstance(a, RunAction):
                if await self.attempt_escape(battle_ctx, a.user):
                    self.log.append(bt("engine.you_ran_away_safely"))
                    self.conclude(self.field.other_side(self.field.side_of(a.user)), "forfeit")
                    return
                self.log.append(bt("engine.you_couldnt_escape"))

        for a in list(actions.values()):
            if isinstance(a, SwitchAction):
                side = self.field.side_of(a.user)
                slot = side.active.index(a.user) if a.user in side.active else 0
                await self._pursuit_intercept(battle_ctx, actions, a.user)
                if a.user.fainted or self.is_over:
                    continue
                await self._do_switch(battle_ctx, side, slot, a.replacement)

        for a in actions.values():
            if isinstance(a, ItemAction):
                await use_bag_item(self, battle_ctx, a)

        if self.ruleset.number == 2:
            for a in actions.values():
                if isinstance(a, (ItemAction, RunAction, PassAction)):
                    await self._gen2_curse(battle_ctx, a.user, self.field.opponents_of(a.user))

        move_actions = [a for a in actions.values() if isinstance(a, MoveAction)]
        self._queued = {id(a.user): a for a in move_actions}
        self.last_successful_move_this_turn = None
        for a in move_actions:
            mv = self.moves.get(a.move_slug)
            hctx = MoveContext(battle=battle_ctx, move=mv, user=a.user)
            await mv.on_before_turn(hctx)
            self.log.extend(hctx.result.messages)

        await self._run_update(battle_ctx)
        if self.ruleset.number >= 7:
            await self._run_mega_evolutions(battle_ctx, move_actions)
            await self._run_gimmicks(battle_ctx, move_actions)
            ordered = await self._order_actions(battle_ctx, move_actions)
        else:
            ordered = await self._order_actions(battle_ctx, move_actions)
            await self._run_mega_evolutions(battle_ctx, move_actions)
        await self._run_actions(battle_ctx, ordered, was_fainted)

    def mega_status(self, battler: Battler):
        return mega_status(self, battler)

    async def _run_gimmicks(self, battle_ctx: BattleContext, move_actions: list) -> None:
        for kind, perform in (("dynamax", perform_dynamax), ("tera", perform_terastallize)):
            chosen = [a for a in move_actions if getattr(a, "gimmick", None) == kind]
            keyed = [(await a.user.stat_async("spe", battle_ctx), random(), a) for a in chosen]
            keyed.sort(key=lambda e: (e[0] if self.field.trick_room else -e[0], e[1]))
            for _, _, action in keyed:
                if gimmick_status(self, action.user, kind) == "ready":
                    await perform(self, battle_ctx, action.user)

        if any(getattr(a, "gimmick", None) for a in move_actions):
            await self._run_update(battle_ctx)

    async def _run_mega_evolutions(self, battle_ctx: BattleContext, move_actions: list) -> None:
        megas = [a for a in move_actions if getattr(a, "mega", False)]
        if not megas:
            return

        keyed = [(await a.user.stat_async("spe", battle_ctx), random(), a) for a in megas]
        keyed.sort(key=lambda e: (e[0] if self.field.trick_room else -e[0], e[1]))
        for _, _, action in keyed:
            status = self.mega_status(action.user)
            if status is not None and status[0] == "ready":
                await perform_mega_evolution(self, battle_ctx, action.user)
        await self._run_update(battle_ctx)

    async def _run_actions(self, battle_ctx: BattleContext, ordered: list, was_fainted: dict) -> None:
        if self._begin_pivot(ordered, was_fainted):
            return
        queue = list(ordered)
        self._queue = queue
        try:
            while queue:
                user, action = queue.pop(0)
                self._queued.pop(id(user), None)
                if user.fainted or self.is_over or user.side is None:
                    continue
                foes = self.field.opponents_of(user) if self.ruleset.number == 2 else None
                await self._execute_move(battle_ctx, user, action)
                await self._eject_packs(battle_ctx)
                await self._process_faints(battle_ctx)
                if foes is not None:
                    await self._gen2_curse(battle_ctx, user, foes)
                await self._run_update(battle_ctx)
                self._release_sky_drops()
                await forms.reconcile(self, battle_ctx)
                if self._begin_pivot(list(queue), was_fainted):
                    return
                if battle_ctx.ruleset.number <= 3 and self._begin_faint_replacement(list(queue), was_fainted):
                    return
                if battle_ctx.ruleset.number >= 8 and queue:
                    await self._resort_queue(battle_ctx, queue)
        finally:
            self._queue = None
        self._queued = {}
        await self._finish_turn(battle_ctx, was_fainted)

    async def _gen2_curse(self, battle_ctx: BattleContext, user: Battler, foes: list[Battler]) -> None:
        curse = user.get(Curse)
        if curse is None or user.fainted or user.side is None or self.is_over:
            return
        if not foes or any(f.fainted for f in foes):
            return
        if self._pending_pivot is not None and self._pending_pivot["user"] is user:
            return
        await curse.hurt(battle_ctx, user)
        if user.fainted:
            self.log.append(bt("engine.battler_fainted", battler=user.name))
        await self._process_faints(battle_ctx)

    def _begin_faint_replacement(self, rest: list, was_fainted: dict) -> bool:
        if self.is_over:
            return False
        started = False
        for side in self.sides:
            fainted_slots = [i for i, b in enumerate(side.active) if b is not None and b.fainted]
            if fainted_slots and side.alive_bench():
                self._awaiting_replacement[id(side)] = fainted_slots[:len(side.alive_bench())]
                started = True
        if started:
            self._mid_turn = (rest, was_fainted)
        return started

    def _begin_pivot(self, rest: list, was_fainted: dict, resume: bool = True) -> bool:
        pivot, self._pending_pivot = self._pending_pivot, None
        if pivot is None:
            return False
        user = pivot["user"]
        side = user.side
        if user.fainted or side is None or self.is_over or user not in side.active:
            return False
        if not (self.revivable(side, user) if pivot["kind"] == REVIVAL_PIVOT else side.alive_bench()):
            return False
        slot = side.active.index(user)
        self._awaiting_replacement[id(side)] = [slot]
        self._pivot_slots[(id(side), slot)] = pivot["kind"]
        if resume:
            self._mid_turn = (rest, was_fainted)
        return True

    async def _finish_turn(self, battle_ctx: BattleContext, was_fainted: dict) -> None:
        self._release_sky_drops()
        if not self.is_over:
            await self._end_of_turn(battle_ctx)
            await self._eject_packs(battle_ctx)
            await self._process_faints(battle_ctx)
            await forms.reconcile(self, battle_ctx, end_of_turn=True)

        for side in self.sides:
            newly_fainted = any(
                not was_fainted.get(b.id, False) and b.fainted
                for b in side.roster if b is not None
            )
            side.fainted_last_turn = newly_fainted

        for side in self.sides:
            fainted_slots = [i for i, b in enumerate(side.active) if b is not None and b.fainted]
            if fainted_slots and side.alive_bench():
                self._awaiting_replacement[id(side)] = fainted_slots[:len(side.alive_bench())]
        if self._pending_pivot is not None and not self._awaiting_replacement:
            self._begin_pivot([], was_fainted, resume=False)

    async def _order_actions(self, battle_ctx: BattleContext, move_actions: list) -> list[tuple]:
        entries = []
        for a in move_actions:
            entries.append((self._qkey(a, await self._sort_parts(battle_ctx, a)), a))
        entries.sort(key=lambda e: e[0])
        return [(e[1].user, e[1]) for e in entries]

    def _qkey(self, a, parts: tuple) -> tuple:
        m = self._meta(a)
        priority, frac_bonus, speed = parts
        return (m["order"], -priority, -frac_bonus, speed if self.field.trick_room else -speed, m["tie"])

    def _meta(self, a) -> dict:
        m = self._qmeta.get(id(a))
        if m is None:
            m = self._qmeta[id(a)] = dict(order=200, tie=random(), source=None)
        return m

    async def _resort_queue(self, battle_ctx: BattleContext, queue: list) -> None:
        keyed = [(self._qkey(a, await self._sort_parts(battle_ctx, a)), u, a) for u, a in queue]
        keyed.sort(key=lambda e: e[0])
        queue[:] = [(u, a) for _, u, a in keyed]

    def queued_move(self, battler):
        if self._queue is None or battler.fainted:
            return None
        return next((e for e in self._queue if e[0] is battler), None)

    def prioritize_action(self, entry, source: str | None = None) -> None:
        self._queue.remove(entry)
        m = self._meta(entry[1])
        m["order"], m["source"] = 3, source
        self._queue.insert(0, entry)

    def delay_action(self, entry) -> None:
        if self.ruleset.number >= 8:
            self._meta(entry[1])["order"] = 201
        else:
            self._queue.remove(entry)
            self._queue.append(entry)

    async def _sort_parts(self, battle_ctx: BattleContext, a) -> tuple:
        move = self.moves.get(a.move_slug)
        ctx = MoveContext(battle=battle_ctx, move=move, user=a.user)
        priority = move.spec.priority
        if a.move_slug != "struggle" and (a.user.dynamax_turns or getattr(a, "gimmick", None) == "dynamax"):
            priority = 4 if move.spec.category is MoveCategory.STATUS else 0
        priority = await move.on_modify_priority(ctx, priority) or priority
        priority = int(await self.events.reduce("on_modify_priority", ctx, priority))
        m = self._meta(a)
        if "frac" not in m:
            m["frac"] = float(await self.events.reduce("on_fractional_priority", ctx, 0.0, priority))

        frac_bonus = m["frac"]
        speed = await a.user.stat_async("spe", battle_ctx)
        return priority, frac_bonus, speed

    async def _can_act(self, ctx: MoveContext, user: Battler) -> bool:
        if user.has(SkyDropped):
            return False
        if user.has(MustRecharge):
            user.remove(MustRecharge, self.events)
            self.log.append(bt("engine.user_must_recharge", user=user.name))
            return False

        if user.vitals.status == "sleep":
            early_bird = user.effective_ability() == "early-bird" and not user.has(GastroAcid)
            user.vitals.status_turns -= 2 if early_bird else 1
            if user.vitals.status_turns <= 0:
                user.vitals.status = None
                self.log.append(bt("engine.user_woke_up", user=user.name))
                if self.ruleset.mechanics.wake_turn_lost:
                    return False
            else:
                self.log.append(bt("engine.user_fast_asleep", user=user.name))
                if not ctx.move.can_use_while_asleep():
                    return False

        if user.vitals.status == "freeze":
            if self.ruleset.number >= 2 and ctx.move.has_flag(MoveFlag.DEFROST):
                user.vitals.status = None
                self.log.append(bt("engine.user_thawed_out", user=user.name))
            elif random() < self.ruleset.mechanics.freeze_thaw_chance:
                user.vitals.status = None
                self.log.append(bt("engine.user_thawed_out", user=user.name))
            else:
                self.log.append(bt("engine.user_frozen_solid", user=user.name))
                return False

        if user.has(Commanding):
            self.log.append(bt("abilities.modern.commanding", owner=user.name))
            return False
        if user.gen1_loses_turn:
            user.gen1_loses_turn = False
            return False
        if self._gen1_held_by_trap(user):
            self.log.append(bt("engine.user_held_by_trap", user=user.name, move=ctx.move.spec.display_name))
            return False

        if await user.consult_first("on_ability_before_move", ctx):
            return False

        if user.has(Flinch):
            self.log.append(bt("engine.user_flinched_couldnt_move", user=user.name))
            await user.consult("on_flinched", ctx) # Steadfast
            self.log.extend(ctx.result.messages)
            ctx.result.messages.clear()
            return False

        z_powered = ctx.move.powered == "z"  # Z-moves ignore Disable, Gravity, Taunt, Heal Block, Torment and Imprison
        disable = user.get(Disable)
        if disable is not None and disable.counts_on_act:
            disable.turns_remaining -= 1
            if disable.turns_remaining <= 0:
                user.remove(Disable, self.events)
                self.log.append(bt("volatile.owner_no_longer_disabled", owner=user.name))
                disable = None
        if disable is not None and ctx.move.slug == disable.move_slug and not z_powered:
            self.log.append(bt("engine.user_move_disabled", user=user.name, move=ctx.move.spec.display_name))
            return False
        if self.field.gravity and ctx.move.slug in GRAVITY_BANNED_MOVES and not z_powered:
            self.log.append(bt("engine.user_cant_use_move", user=user.name, move=ctx.move.spec.display_name))
            return False
        if user.has(Taunt) and ctx.move.category is MoveCategory.STATUS and not z_powered:
            self.log.append(bt("engine.user_cant_use_move_2", user=user.name, move=ctx.move.spec.display_name))
            return False

        if user.has(ThroatChopped) and ctx.move.has_flag(MoveFlag.SOUND) and ctx.move.powered is None:
            self.log.append(bt("engine.user_cant_use_throat_chop", user=user.name, move=ctx.move.spec.display_name))
            return False

        if not z_powered and heal_blocked_move(user, ctx.move.slug, self.ruleset.number):
            self.log.append(bt("engine.user_cant_use_heal_block", user=user.name, move=ctx.move.spec.display_name))
            return False

        if user.has(Torment) and ctx.move.slug != "struggle" and user.last_move_id == ctx.move.slug and not z_powered:
            self.log.append(bt("engine.user_cant_use_move_3", user=user.name, move=ctx.move.spec.display_name))
            return False

        if ctx.move.slug != "struggle" and ctx.move.powered is None:
            for foe in self.field.other_side(self.field.side_of(user)).active:
                if foe is not None and not foe.fainted and foe.has(Imprison) and any(s.move_slug == ctx.move.slug for s in foe.moves.slots):
                    self.log.append(bt("engine.user_cant_use_sealed", user=user.name, move=ctx.move.spec.display_name))
                    return False

        if user.vitals.status == "paralysis" and random() < self.ruleset.mechanics.full_paralysis_chance:
            self.log.append(bt("engine.user_fully_paralyzed", user=user.name))
            return False

        confusion = user.get(Confusion)
        if confusion is not None:
            hits_self = await confusion.on_before_move(ctx, user)
            if hits_self:
                self.log.append(bt("engine.user_hurt_itself_confusion", user=user.name))
                level = user.identity.level
                no_mods = dict(ignore_stages=False, crit_ignore_neg=False, crit_ignore_pos=False)
                atk = user._staged(int(user._raw_stat("atk")), "atk", **no_mods)
                if self.ruleset.number == 1:
                    atk = user.gen1_penalized("atk", atk)
                dfe = user._staged(int(user._raw_stat("def")), "def", **no_mods)
                base = (((2 * level // 5 + 2) * 40 * atk) // max(1, dfe)) // 50 + 2
                dmg = max(1, ((base % 65536) * _damage_mod._damage_roll()) // 100)
                user.vitals.hp = max(0, user.vitals.hp - dmg)
                if user.fainted:
                    self.log.append(bt("common.user_fainted", user=user.name))
                return False

        if user.has(Attract):
            self.log.append(bt("engine.user_love", user=user.name))
            if random() < 0.5:
                self.log.append(bt("engine.user_immobilized_love", user=user.name))
                return False
        return True

    async def _pursuit_intercept(self, battle_ctx: BattleContext, actions: dict, switcher: Battler) -> None:
        if switcher.fainted or switcher.side is None:
            return
        side = self.field.side_of(switcher)
        for key, pa in list(actions.items()):
            if not isinstance(pa, MoveAction) or pa.move_slug != "pursuit":
                continue
            hunter = pa.user
            if hunter.fainted or hunter.side is None or self.field.side_of(hunter) is side or hunter.has(Charging):
                continue
            del actions[key]
            self._pursuit_target = switcher
            try:
                await self._execute_move(battle_ctx, hunter, MoveAction(user=hunter, move_slug="pursuit", targets=(switcher,)))
            finally:
                self._pursuit_target = None
            if switcher.fainted:
                return

    async def _execute_move(self, battle_ctx: BattleContext, user: Battler, action) -> None:
        token = Z_POWERED_MOVE.set(False)
        sun = MEGA_SOL_MOVING.set(user.effective_ability() == "mega-sol")
        try:
            await self._execute_move_body(battle_ctx, user, action)
        finally:
            MEGA_SOL_MOVING.reset(sun)
            Z_POWERED_MOVE.reset(token)

    async def _execute_move_body(self, battle_ctx: BattleContext, user: Battler, action) -> None:
        charging = user.get(Charging)
        if charging is not None:
            action = MoveAction(user=user, move_slug=charging.move_slug, targets=())

        encore = user.get(Encore)
        if encore is not None and action.move_slug != encore.move_slug and getattr(action, "gimmick", None) != "z":
            action = MoveAction(user=user, move_slug=encore.move_slug, targets=())

        locked = user.get(LockedMove)
        if locked is not None:
            action = MoveAction(user=user, move_slug=locked.move_slug, targets=())

        move = self.moves.get(action.move_slug)
        powered = False
        if getattr(action, "gimmick", None) or user.dynamax_turns:
            move, powered = powered_move(self, user, move, getattr(action, "gimmick", None))
        Z_POWERED_MOVE.set(getattr(move, "powered", None) == "z")
        ctx = MoveContext(battle=battle_ctx, move=move, user=user)
        ctx.source_effect = self._qmeta.get(id(action), {}).get("source")
        ctx.pledge_source = self._qmeta.get(id(action), {}).get("pledge")
        ctx.pursuit_doubled = self._pursuit_target is not None and action.move_slug == "pursuit"
        user.acted_this_turn = True
        user.move_actions += 1
        if user.side is not None:
            user.side.moves_used += 1

        if not move.stalls:
            user.protect_consecutive_uses = 0

        acted = await self._can_act(ctx, user)
        if user.has(DestinyBond) and not (acted and ctx.move.slug == "destiny-bond"):
            user.remove(DestinyBond, self.events)
        if not acted:
            self._abort_move(user)
            self.log.extend(ctx.result.messages)
            return

        if user.has(Gen1Trapping) and self._continue_gen1_trap(user):
            return

        if await move.before_move_callback(ctx):
            self._abort_move(user)
            self.log.extend(ctx.result.messages)
            return

        choice_item = user.identity.held_item in CHOICE_ITEM_STAT
        if (user.choice_locked_move is None and (choice_item or user.effective_ability() == "gorilla-tactics")
                and action.move_slug != "struggle" and ctx.source_effect is None
                and powered_move_locks_choice(move, powered, choice_item)):
            user.choice_locked_move = action.move_slug

        already_biding = action.move_slug == "bide" and user.has(Bide)
        slot = next((s for s in user.moves.slots if s.move_slug == action.move_slug), None)
        if charging is None and locked is None and not already_biding and slot is not None and slot.pp > 0:
            slot.pp -= 1
            slot.used = True
            ctx.pp_slot = slot

        await forms.before_move(self, user, move)
        await self._resolve_move(ctx, move, user, action.move_slug, list(action.targets))

    async def _apply_pressure(self, ctx: MoveContext, user: Battler, targets: list[Battler]) -> None:
        slot = ctx.__dict__.pop("pp_slot", None)
        if slot is None:
            return
        user_side = self.field.side_of(user)
        extra = 0
        for t in targets:
            if t is not user and not t.fainted and self.field.side_of(t) is not user_side:
                extra = int(await t.consult_reduce("on_modify_pp_cost", ctx, extra))
        slot.pp = max(0, slot.pp - extra)

    def _release_sky_drops(self) -> None:
        for captor in self.field.all_battlers():
            link = captor.get(SkyDropLink)
            if link is None or (captor.has(Charging) and not captor.fainted and not link.target.fainted):
                continue
            captor.remove(SkyDropLink, self.events)
            lifted = link.target
            if lifted.get(SkyDropped) is not None:
                lifted.remove(SkyDropped, self.events)
                if not lifted.fainted:
                    self.log.append(bt("moves.sky_drop.freed", target=lifted.name))

    def _gen1_held_by_trap(self, user: Battler) -> bool:
        held = user.get(Gen1Trapped)
        if held is None:
            return False
        source = self.field.battler_by_id(held.source_id)
        trap = source.get(Gen1Trapping) if source is not None and not source.fainted else None
        if trap is None or trap.target_id != user.id:
            user.remove(Gen1Trapped, self.events)
            return False
        return True

    def _end_gen1_trap(self, user: Battler) -> None:
        trap = user.get(Gen1Trapping)
        if trap is None:
            return
        user.remove(Gen1Trapping, self.events)
        target = self.field.battler_by_id(trap.target_id)
        if target is not None and target.has(Gen1Trapped):
            target.remove(Gen1Trapped, self.events)

    def _continue_gen1_trap(self, user: Battler) -> bool:
        trap = user.get(Gen1Trapping)
        target = self.field.battler_by_id(trap.target_id)
        if target is None or target.fainted or not target.has(Gen1Trapped):
            self._end_gen1_trap(user)
            return False
        self.log.append(bt("engine.user_used_move", user=user.name, move=self.moves.spec(trap.move_slug).display_name))
        substitute = target.get(Substitute)
        if substitute is not None:
            substitute.hp = max(0, substitute.hp - trap.damage)
            if substitute.hp == 0:
                target.remove(Substitute, self.events)
        else:
            target.vitals.hp = max(0, target.vitals.hp - trap.damage)
            bide = target.get(Bide)
            if bide is not None:
                bide.total_damage += trap.damage
                bide.last_damage_source_id = user.id
            if target.fainted:
                self.log.append(bt("common.user_fainted", user=target.name))
        trap.hits_left -= 1
        if target.fainted:
            self._end_gen1_trap(user)
        return True

    def _abort_move(self, user: Battler) -> None:
        self._end_gen1_trap(user)
        for volatile in (Charging, Bide):
            if user.has(volatile):
                user.remove(volatile, self.events)

    def _smart_targets(self, target: Battler) -> list[Battler]:
        side = self.field.side_of(target)
        ally = next((b for b in side.active if b is not None and b is not target and not b.fainted), None)
        if ally is None:
            return [target]
        return [ally] if target.fainted else [target, ally]

    async def _redirect(self, ctx: MoveContext, move, user: Battler, target: Battler) -> Battler:
        field = self.field
        if user.effective_ability() in ("stalwart", "propeller-tail"):
            return target
        side = field.side_of(user)
        for b in field.all_battlers():
            if b.fainted or field.side_of(b) is side:
                continue
            fm = b.get(FollowMeActive)
            if fm is None or b is user:
                continue
            if fm.powder and ctx.ruleset.number >= 6 and ("Grass" in user.effective_types() or user.effective_ability() == "overcoat" or user.effective_item() == "Safety Goggles"):
                continue
            return b
        if ctx.ruleset.number >= 3:
            wanted = {"lightning-rod": "Electric", "storm-drain": "Water"}
            for b in field.all_battlers():
                if b.fainted or b is user:
                    continue
                if ctx.ruleset.number == 3 and field.side_of(b) is side:
                    continue
                if wanted.get(b.effective_ability()) == move.spec.type_name and not attacker_breaks_mold(ctx):
                    return b
        return target

    async def _use_called_move(self, caller_ctx: MoveContext, user: Battler, slug: str, targets=(), *, me_first: bool = False) -> None:
        move = self.moves.get(slug)
        if caller_ctx.move.powered == "z" and caller_ctx.move.slug != "instruct":
            move = z_called_move(self, user, move)
        ctx = MoveContext(battle=caller_ctx.battle, move=move, user=user)
        ctx.called_by = caller_ctx.move.slug
        ctx.me_first_boost = me_first
        await self._resolve_move(ctx, move, user, slug, list(targets))

    async def _resolve_move(self, ctx: MoveContext, move, user: Battler, move_slug: str, preset_targets: list) -> None:
        fail_msg = await move.on_try_use(ctx)
        if fail_msg:
            self.log.append(bt("engine.user_used_move", user=user.name, move=move.spec.display_name))
            user.last_move_slug = move_slug
            user.last_move_powered = move.powered
            user.last_move_id = move.slug
            user.last_move_failed = True
            ctx.log(fail_msg)
            self.log.extend(ctx.result.messages)
            return

        if not ctx.is_snatched and move.powered is None and is_snatchable(move_slug):
            snatcher = next((b for b in self.field.all_battlers() if b is not user and not b.fainted and b.has(SnatchActive)), None)
            if snatcher is not None:
                snatcher.remove(SnatchActive, self.events)
                self.log.append(bt("engine.user_used_move", user=user.name, move=move.spec.display_name))
                self.log.append(bt("moves.gap_fill.snatched", snatcher=snatcher.name, user=user.name))
                stolen = MoveContext(battle=ctx.battle, move=move, user=snatcher)
                stolen.is_snatched = True
                await self._resolve_move(stolen, move, snatcher, move_slug, [])
                return

        if preset_targets:
            preset_targets = [self._slot_occupant(t) for t in preset_targets]
            preset_targets = [t for t in preset_targets if t.side is not None]
        targets = preset_targets or await move.get_targets(ctx)
        if preset_targets and move.spec.target is MoveTarget.SELECTED_POKEMON and all(t.fainted for t in preset_targets):
            ctx.targets = list(preset_targets)
            targets = await move.get_targets(ctx)
        if len(targets) == 1 and move.spec.target in (MoveTarget.SELECTED_POKEMON, MoveTarget.RANDOM_OPPONENT):
            targets = [await self._redirect(ctx, move, user, targets[0])]
        if move.smart_target and len(targets) == 1:
            targets = self._smart_targets(targets[0])
        ctx.targets = targets
        await self._apply_pressure(ctx, user, targets)
        await move.on_move_start(ctx)
        await user.consult("on_prepare_hit", ctx)
        if ctx.hit_skipped:
            self.log.append(bt("engine.user_used_move", user=user.name, move=move.spec.display_name))
            user.last_move_slug, user.last_move_powered, user.last_move_id = move_slug, move.powered, move.slug
            self.log.extend(ctx.result.messages)
            return
        if not targets:
            self.log.append(bt("engine.user_used_move", user=user.name, move=move.spec.display_name))
            ctx.log(bt("common.but_failed"))
            user.last_move_failed = True
            await move.on_after_move(ctx, False)
            self.log.extend(ctx.result.messages)
            return

        self.log.append(bt("engine.user_used_move", user=user.name, move=move.spec.display_name))
        user.last_move_slug = move_slug
        user.last_move_powered = move.powered
        user.last_move_id = move.slug
        connected = False
        survivors = []
        for target in targets:
            if await self._target_gate(ctx, move, user, target):
                survivors.append(target)
        if move.smart_target:
            survivors = await move.smart_target_survivors(ctx, survivors)
            ctx.smart_split = len(targets) == 2 and len(survivors) == 2
        multi = (MoveTarget.ALL_OPPONENTS,) if ctx.ruleset.number == 3 else (MoveTarget.ALL_OPPONENTS, MoveTarget.ALL_OTHER_POKEMON)
        spread = move.spec.target in multi and len(targets) > 1
        ctx.spread_modifier = 0.75 if spread else 1.0
        for target in survivors:
            if await self._target_hit(ctx, move, user, target):
                connected = True

        if connected and not ctx.result.failed:
            for t in list(ctx.after_secondary_targets or ()):
                if t is not user:
                    await t.consult("on_after_move_secondary", ctx)
        if connected and not ctx.result.failed and not user.fainted:
            if move.spec.drain < 0 and ctx.result.total_damage > 0:
                await _apply_drain_recoil(ctx, move, user, ctx.result.total_damage)
            if not user.fainted:
                await user.consult("on_after_move_self", ctx)
        if not (connected and not ctx.result.failed) and not user.fainted:
            await user.consult("on_move_aborted", ctx)
        if connected and not ctx.result.failed:
            self.last_successful_move_this_turn = move.slug
            if not ctx.called_move_used or ctx.ruleset.number <= 4:
                self.last_move_global = move_slug
                self.last_move_global_powered = move.powered
        user.last_move_failed = not (connected and not ctx.result.failed) and not getattr(ctx, "protect_blocked", False)
        await move.on_after_move(ctx, connected)
        self.log.extend(ctx.result.messages)
        await forms.after_move(self, user, move)

    async def _target_gate(self, ctx: MoveContext, move, user: Battler, target: Battler) -> bool:
        if target.fainted:
            return False
        ctx.current_target = target
        if (move.has_flag(MoveFlag.POWDER) and ctx.ruleset.number >= 6
                and "Grass" in target.effective_types() and target is not user):
            ctx.log(bt("common.doesnt_affect_target", target=target.name))
            return False
        if not await move.on_try_immunity(ctx, target):
            ctx.log(bt("common.doesnt_affect_target", target=target.name))
            return False
        blocked = await target.consult_first("on_try_hit", ctx)
        if not blocked:
            terrain = ctx.field.terrain_rules
            if terrain is not None and terrain.blocks_priority_move(user, target, move.spec, ctx.field):
                ctx.log(bt("engine.target_surrounds_itself_psychic", target=target.name))
                return False
            side_guard = ctx.target_side(target).get(ProtectionActive)
            if side_guard is not None:
                blocked = await side_guard.on_try_hit(ctx, ctx.target_side(target))
        if blocked:
            if target.has(ProtectionActive) or ctx.target_side(target).get(ProtectionActive) is not None:
                ctx.protect_blocked = True
            ctx.log(bt("engine.but_failed_against_target", target=target.name))
            return False
        if (not ctx.is_bounced and target is not user and is_reflectable(move.slug, self.ruleset.number) and not target.is_semi_invulnerable()
                and await target.consult_first("on_bounce_move", ctx)):
            ctx.log(bt("engine.target_bounced_move_back", target=target.name, move=move.spec.display_name))
            bounced = MoveContext(battle=ctx.battle, move=move, user=target)
            bounced.is_bounced = True
            bounced.targets = [user]
            await self._hit_one_target(bounced, move, target, user)
            ctx.result.messages.extend(bounced.result.messages)
            return False
        if (move.category is MoveCategory.STATUS and target is not user
                and move.spec.target in (MoveTarget.SELECTED_POKEMON, MoveTarget.ALL_OPPONENTS, MoveTarget.ALL_OTHER_POKEMON, MoveTarget.RANDOM_OPPONENT)
                and await target.consult_first("on_type_immunity", ctx, move.spec.type_name)):
            return False
        if move.slug in ("teleport", "baton-pass"):
            if user.side is None or not user.side.alive_bench() or (move.slug == "teleport" and ctx.ruleset.number < 8):
                ctx.log(bt("common.but_failed"))
                return False
        if (move.category is MoveCategory.STATUS and target is not user
                and await target.consult_first("on_block_mental_move", ctx, move.slug)):
            return False
        if not await check_accuracy(ctx, move, target):
            ctx.log(bt("engine.user_attack_missed_target", user=user.name, target=target.name))
            return False
        if await target.consult_first("on_try_primary_hit", ctx):
            ctx.log(bt("engine.but_failed_against_target", target=target.name))
            if ctx.ruleset.number == 3 and target is not user and move.spec.target not in _SIDE_OR_FIELD_TARGETS:
                target.attacked_by.append((user, move.slug))
            return False
        return True

    async def _target_hit(self, ctx: MoveContext, move, user: Battler, target: Battler) -> bool:
        if target.fainted:
            return False
        ctx.current_target = target
        landed = False
        ctx.hit_blocked = False
        sub_absorbed_before = ctx.sub_absorbed
        msgs_before = len(ctx.result.messages)
        stages_before = dict(target.stages) if move.slug == "parting-shot" else None
        await move.on_hit(ctx, target)
        if not ctx.result.failed and not ctx.hit_blocked:
            landed = True
            await move.on_secondary_effect(ctx, target)
            if move.slug in FORCE_SWITCH_MOVES:
                await self._force_switch(ctx, move, user, target)
            if move.slug in SELF_SWITCH_MOVES and (stages_before is None or dict(target.stages) != stages_before or target.effective_ability() == "mirror-armor"):
                self._pending_pivot = { "user": user, "kind": move.slug if move.slug in ("baton-pass", "shed-tail") else "switch" }
        if target.fainted and target not in ctx.result.fainted:
            ctx.result.fainted.append(target)
            await move.on_target_faint(ctx, target)
        if target.fainted and target is not user and target.has(DestinyBond) and not user.fainted and not user.dynamax_turns and self.field.side_of(target) is not self.field.side_of(user):
            ctx.log(bt("engine.target_took_user_down", target=target.name, user=user.name))
            user.vitals.hp = 0
        failed_text = bt("common.but_failed")
        failed_in_hit = any(m.startswith(failed_text.rstrip("!.")) for m in ctx.result.messages[msgs_before:])
        if (target is not user and move.spec.target not in _SIDE_OR_FIELD_TARGETS and (ctx.ruleset.number == 3 or (landed and not failed_in_hit))
                and not (ctx.sub_absorbed > sub_absorbed_before and ctx.ruleset.number >= 4)):
            target.attacked_by.append((user, move.slug))
        if landed and not (ctx.sub_absorbed > sub_absorbed_before):
            if ctx.after_secondary_targets is None:
                ctx.after_secondary_targets = []
            ctx.after_secondary_targets.append(target)
        return landed

    async def _hit_one_target(self, ctx: MoveContext, move, user: Battler, target: Battler) -> bool:
        if not await self._target_gate(ctx, move, user, target):
            return False
        return await self._target_hit(ctx, move, user, target)

    async def _force_switch(self, ctx: MoveContext, move, user: Battler, target: Battler) -> None:
        side = target.side
        if target.fainted or user.fainted or side is None or not side.alive_bench() or ctx.hit_substitute:
            return
        ctx.drag_target = target
        if await target.consult_first("on_drag_out", ctx) or target.get(_Ingrain) is not None:
            if move.category is MoveCategory.STATUS:
                ctx.log(bt("common.but_failed"))
            return
        slot = side.active.index(target)
        replacement = choice(side.alive_bench())
        ctx.log(bt("engine.target_dragged_out", target=target.name))
        await self._do_switch(ctx.battle, side, slot, replacement)

    async def _do_switch(self, battle_ctx: BattleContext, side: Side, slot: int, replacement: Battler, *, baton: bool = False, substitute_hp: int | None = None) -> None:
        if any(b is replacement for i, b in enumerate(side.active) if i != slot):
            return
        departing = side.active[slot]
        if departing is not None and not departing.fainted:
            await departing.consult("on_switch_out", battle_ctx)
        passed_stages, passed_effects = None, []
        if baton and departing is not None:
            passed_stages = dict(departing.stages)
            passed_effects = [
                v for v in list(departing.effects())
                if isinstance(v, (Substitute, LeechSeed, Confusion, Taunt, FocusEnergy, PerishSong, Curse, IngrainTick, AquaRing, MagnetRiseTick, HealBlocked))
            ]
            passed_effects += [c for c in (departing.get(_Ingrain), departing.get(_MagnetRise), departing.get(_PowerTrickMarker)) if c is not None]
            for v in passed_effects:
                departing.remove(type(v), self.events)
        leaving = side.clear_slot(slot)
        if leaving is not None:
            if leaving is not replacement:
                self._left_slot[id(leaving)] = (side, slot)
            leaving.clear_temp(self.events)
            leaving.vitals.toxic_counter = 0
            if self.ruleset.number == 1 and leaving.vitals.status == "bad_poison":
                leaving.vitals.status = "poison"
            if leaving in side.bench:
                side.bench.remove(leaving)
            side.bench.append(leaving)
        if substitute_hp:
            replacement.add(Substitute(hp=substitute_hp), self.events)
        if passed_stages is not None:
            replacement.stages.update(passed_stages)
            for v in passed_effects:
                replacement.add(v, self.events)
        await self._do_switch_in(battle_ctx, side, slot, replacement)

    async def _revive_teammate(self, battle_ctx: BattleContext, side: Side, user: Battler, chosen: Battler) -> None:
        candidates = self.revivable(side, user)
        target = chosen if chosen in candidates else (candidates[0] if candidates else None)
        if target is None:
            self.log.append(bt("common.but_failed"))
            return
        target.clear_temp(self.events)
        if self._mid_turn is not None:
            rest, was_fainted = self._mid_turn
            self._mid_turn = ([entry for entry in rest if entry[0] is not target], was_fainted)
        target.vitals.hp = max(1, target.vitals.max_hp // 2)
        target.vitals.status, target.vitals.status_turns, target.vitals.toxic_counter = None, 0, 0
        self.log.append(bt("moves.gap_fill.revived", target=target.name))
        if target in side.active:
            slot = side.active.index(target)
            waiting = self._awaiting_replacement.get(id(side))
            if waiting and slot in waiting:
                waiting.remove(slot)
            await self._do_switch_in(battle_ctx, side, slot, target)

    def _deliver_slot_condition(self, side: Side, slot: int, mon: Battler) -> None:
        if mon.fainted:
            return
        if slot in side.healreplacement_slots:
            del side.healreplacement_slots[slot]
            healed = mon.heal(mon.vitals.max_hp)
            self.log.append(bt("engine.z_replacement_healed", pokemon=mon.name, hp=healed))
        kind = side.slot_conditions.get(slot)
        if kind is None:
            return
        v = mon.vitals
        needs_pp = kind == "lunar-dance" and any(m.pp < m.max_pp for m in mon.moves.slots)
        if not (v.hp < v.max_hp or v.status or needs_pp):
            return
        v.hp = v.max_hp
        v.status, v.status_turns, v.toxic_counter = None, 0, 0
        if kind == "lunar-dance":
            for m in mon.moves.slots:
                m.pp = m.max_pp
        del side.slot_conditions[slot]
        self.log.append(bt("engine.mon_became_cloaked_mystical", mon=mon.name) if kind == "lunar-dance"
                        else bt("engine.healing_wish_came_true", mon=mon.name))

    async def _do_switch_in(self, battle_ctx: BattleContext, side: Side, slot: int, replacement: Battler) -> None:
        if any(b is replacement for i, b in enumerate(side.active) if i != slot):
            return
        if replacement in side.bench:
            side.bench.remove(replacement)
        leaving = side.active[slot] if slot < len(side.active) else None
        if leaving is not None and leaving is not replacement:
            self._left_slot[id(leaving)] = (side, slot)
        side.place(slot, replacement)
        self.sync_ability_and_item(replacement)
        if battle_ctx.ruleset.mechanics.sleep_counter_resets_on_switch and replacement.vitals.status == "sleep":
            replacement.vitals.status_turns = replacement.vitals.status_turns_start
        replacement.protean_used = False
        replacement.turns_active = 0
        replacement.reset_status_penalties()
        replacement.move_actions = 0
        for s in replacement.moves.slots:
            s.used = False
        await replacement.consult("on_before_switch_in", battle_ctx)
        who = self.trainer_name(replacement.owner_id or side.trainer_id)
        self.log.append(bt("engine.who_sent_out_replacement", who=who, replacement=replacement.name))
        if battle_ctx.ruleset.number >= 5:
            self._deliver_slot_condition(side, slot, replacement)
        for msg in await apply_entry_hazards(battle_ctx, replacement, side):
            self.log.append(msg)
        if replacement.fainted:
            self.log.append(bt("engine.replacement_fainted", replacement=replacement.name))
            await self._process_faints(battle_ctx)
            return
        if battle_ctx.ruleset.number < 5:
            self._deliver_slot_condition(side, slot, replacement)
        await forms.primal_reversion(self, battle_ctx, replacement)
        await replacement.consult("on_switch_in", battle_ctx)
        self._record_participation()
        await forms.reconcile(self, battle_ctx)
        await self._eject_packs(battle_ctx)

    def _slot_occupant(self, t: Battler) -> Battler:
        rec = self._left_slot.get(id(t))
        if rec is not None:
            side, slot = rec
            if slot < len(side.active) and side.active[slot] is not None and side.active[slot] is not t:
                return side.active[slot]
        return t

    async def _eject_packs(self, battle_ctx: BattleContext) -> None:
        for b in self.field.all_battlers():
            await b.consult("on_eject_pack_check", battle_ctx)

    async def _status_residual(self, battle_ctx: BattleContext, battler: Battler) -> None:
        if battler.fainted:
            return
        status = battler.vitals.status
        if status == "freeze":
            if random() < battle_ctx.ruleset.mechanics.freeze_residual_thaw_chance:
                battler.vitals.status = None
                self.log.append(bt("engine.battler_thawed_out", battler=battler.name))
            return
        gen1 = battle_ctx.ruleset.number == 1
        if status in ("poison", "bad_poison"):
            if gen1:
                dmg = battler.gen1_residual()
            elif status == "bad_poison":
                if battler.vitals.toxic_counter < 15:
                    battler.vitals.toxic_counter += 1
                dmg = max(1, battler.vitals.max_hp // 16) * battler.vitals.toxic_counter
            else:
                dmg = max(1, battler.vitals.max_hp // 8)
            dmg = await battler.consult_reduce("on_indirect_damage", battle_ctx, dmg, "status")
            if dmg > 0:
                battler.vitals.hp = max(0, battler.vitals.hp - dmg)
                self.log.append(bt("engine.battler_hurt_poison", battler=battler.name))
            elif dmg < 0:
                healed = battler.heal(-dmg)
                if healed:
                    self.log.append(bt("engine.battler_poison_heal_restored", battler=battler.name, healed=healed))
        elif status == "burn":
            fraction = battle_ctx.ruleset.mechanics.burn_damage_fraction
            dmg = battler.gen1_residual() if gen1 else max(1, int(battler.vitals.max_hp * fraction))
            dmg = await battler.consult_reduce("on_indirect_damage", battle_ctx, dmg, "status")
            if dmg > 0:
                battler.vitals.hp = max(0, battler.vitals.hp - dmg)
                self.log.append(bt("engine.battler_hurt_burn", battler=battler.name))
        if battler.fainted:
            self.log.append(bt("engine.battler_fainted", battler=battler.name))

    async def _end_of_turn(self, battle_ctx: BattleContext) -> None:
        for battler in self.field.all_battlers():
            if battler.fainted:
                continue
            dmg, template = self.field.weather_chip(battler, battler.effective_types())
            if dmg:
                dmg = await battler.consult_reduce("on_indirect_damage", battle_ctx, dmg, "weather")
                if dmg > 0:
                    battler.vitals.hp = max(0, battler.vitals.hp - dmg)
                    self.log.append(template.format(name=f"**{battler.name}**"))

        await self.events.run("on_end_turn", battle_ctx, order_range=(0, 5))

        terrain = self.field.terrain_rules
        if terrain is not None:
            for battler in self.field.all_battlers():
                await terrain.on_residual(battle_ctx, battler)

        for battler in self.field.all_battlers():
            if not battler.fainted:
                await battler.consult("on_early_residual", battle_ctx)

        status_key = 10.06 if self.ruleset.number <= 4 else 9
        if self.ruleset.number <= 4:
            not_battler = lambda o: not isinstance(o, Battler)
            await self.events.run("on_end_turn", battle_ctx, order_range=(0, 10), owner_filter=not_battler)
            alive = [b for b in self.field.all_battlers() if not b.fainted]
            speeds = {id(b): await b.stat_async("spe", battle_ctx) for b in alive}
            for b in sorted(alive, key=lambda x: -speeds[id(x)]):
                split = 0 if self.ruleset.number == 1 else status_key
                await self.events.run("on_end_turn", battle_ctx, order_range=(0, split), owner_filter=lambda o, b=b: o is b)
                await self._status_residual(battle_ctx, b)
                await self.events.run("on_end_turn", battle_ctx, order_range=(split, 1000), owner_filter=lambda o, b=b: o is b)
            await self.events.run("on_end_turn", battle_ctx, order_range=(10, 1000), owner_filter=not_battler)
        else:
            await self.events.run("on_end_turn", battle_ctx, order_range=(5, status_key))

            for battler in self.field.all_battlers():
                await self._status_residual(battle_ctx, battler)

            await self.events.run("on_end_turn", battle_ctx, order_range=(status_key, 1000))

        for battler in self.field.all_battlers():
            battler.remove(Flinch, self.events)
            battler.remove(ProtectionActive, self.events)
            battler.remove(FollowMeActive, self.events)
            battler.remove(HelpingHandActive, self.events)
            battler.remove(EndureActive, self.events)
        for side in self.sides:
            side.remove(ProtectionActive, self.events)

        for msg in self.field.tick_weather_terrain():
            self.log.append(msg)
        was_magic_room = self.field.magic_room
        ticked = self.field.tick_global()
        if was_magic_room and not self.field.magic_room:
            self.resync_items()
        for msg in ticked:
            self.log.append(msg)
