from __future__ import annotations

import asyncio
import logging

from discord import ButtonStyle, Embed, Interaction, SelectOption
from discord.ui import Button, Select, View

from pokemon.battle import ai as battle_ai
from pokemon.commands import repository
from pokemon.commands.battle_bridge import (
    award_duel_win_rewards,
    award_wild_defeat_rewards,
    build_boss_battle_engine,
    build_pvp_battle_engine,
    build_wild_battle_engine,
    finalize_catch,
    flush_bag_usage,
    persist_battle_result,
    populate_bags,
)
from pokemon.commands.spawn_state import update_wild_spawn_embed
from pokemon.commands.team import get_battle_team
from pokemon.dex.items_repo import BATTLE_ITEMS, POKEBALL_DATA
from pokemon.dex.species import get_default_repository as get_species_repo
from pokemon.generations.ruleset import ALL_GENERATIONS, GEN_6
from pokemon.ui.battle_registry import ACTIVE_BATTLES, CHANNEL_BATTLES

from ..battle.bag import resolve_bag_item
from ..battle.battler import Battler
from ..battle.field import Side
from ..battle.targeting import target_choices
from ..battle.volatile import Substitute
from .actions import ForfeitAction, ItemAction, MoveAction, SwitchAction
from .battle_render import render_battle_png


def _battler_to_slot_data(battler: Battler | None) -> dict | None:
    if battler is None:
        return None
    identity = battler.identity
    return {
        "name": identity.name,
        "level": identity.level,
        "hp": battler.vitals.hp,
        "max_hp": battler.vitals.max_hp,
        "status": battler.vitals.status,
        "gender": identity.gender,
        "species_id": battler.render_species_id or identity.species_id,
        "form": battler.render_form or identity.form_slug,
        "shiny": identity.shiny,
        "mega_evolved": battler.mega_evolved,
        "substitute_active": battler.has(Substitute),
        "caught_ball": battler.caught_ball,
    }


def _party_summary(side: Side) -> list[dict] | None:
    roster = getattr(side, "roster", None)
    if roster is None:
        return None
    return [
        {"fainted": b.fainted, "status": b.vitals.status, "active": b in side.active}
        for b in roster
    ]


async def render_battle_message(engine, my_side: Side, opp_side: Side, *, is_wild: bool) -> tuple[Embed, any]:
    my_slots = [_battler_to_slot_data(b) for b in my_side.active]
    opp_slots = [_battler_to_slot_data(b) for b in opp_side.active]
    weather = engine.field.get_weather()
    terrain = engine.field.get_terrain()

    file = await render_battle_png(
        my_slots, opp_slots, weather=weather, terrain=terrain,
        my_party=_party_summary(my_side), opp_party=_party_summary(opp_side),
        trainer_ids=None if is_wild else [getattr(opp_side, "trainer_id", 0)],
    )

    return battle_embed(engine), file


def battle_embed(engine) -> Embed:
    embed = Embed(title=f"Turn {engine.turn_number}", color=0x3B4252)
    recent_log = engine.log[-6:] if engine.log else []
    if recent_log:
        embed.description = "\n".join(recent_log)
    embed.set_image(url="attachment://battle.png")
    return embed


async def edit_message(interaction: Interaction, **kwargs) -> None:
    if interaction.response.is_done():
        await interaction.edit_original_response(**kwargs)
    else:
        await interaction.response.edit_message(**kwargs)


async def start_wild_encounter(
    bot, user, team: list[dict], encounter, *, channel_id: int, guild_id: int | None,
    spawn: dict | None = None
):
    cfg = await repository.get_pokemon_config(guild_id) if guild_id else {}
    ruleset = ALL_GENERATIONS.get(cfg.get("generation", 6), GEN_6)

    engine, my_side, opp_side = build_wild_battle_engine(bot, user, team, encounter, ruleset)
    await populate_bags(my_side)
    view = BattleView(engine, my_side, opp_side, is_wild=True, ai_side=opp_side, bot=bot, guild_id=guild_id, spawn=spawn, channel_id=channel_id)
    embed, file = await render_battle_message(engine, my_side, opp_side, is_wild=True)
    return embed, file, view


async def start_pvp_encounter(
    bot, rosters: dict[int, list[dict]], side_a_ids: list[int], side_b_ids: list[int], *,
    format: str, practice: bool, allow_items: bool, private: bool, channel_id: int, guild_id: int | None
):
    cfg = await repository.get_pokemon_config(guild_id) if guild_id else {}
    ruleset = ALL_GENERATIONS.get(cfg.get("generation", 6), GEN_6)

    engine, side_a, side_b = build_pvp_battle_engine(
        bot, rosters, side_a_ids, side_b_ids, ruleset, format=format)

    if allow_items:
        await populate_bags(side_a, side_b)
    view_a = BattleView(engine, side_a, side_b, is_wild=False, practice=practice, bot=bot, guild_id=guild_id, allow_items=allow_items)
    view_b = BattleView(engine, side_b, side_a, is_wild=False, sibling=view_a, practice=practice, bot=bot, guild_id=guild_id, allow_items=allow_items)
    view_a.sibling = view_b

    channel = bot.get_channel(channel_id) or await bot.fetch_channel(channel_id)
    embed_b, file_b = await render_battle_message(engine, side_b, side_a, is_wild=False)
    view_b.message = await channel.send(embed=embed_b, file=file_b, view=view_b)

    embed_a, file_a = await render_battle_message(engine, side_a, side_b, is_wild=False)
    return embed_a, file_a, view_a


async def start_boss_encounter(
    bot, challengers: list, boss_user_id: int, boss_team: list[dict], *,
    format: str, allow_items: bool, channel_id: int, guild_id: int | None,
):
    cfg = await repository.get_pokemon_config(guild_id) if guild_id else {}
    ruleset = ALL_GENERATIONS.get(cfg.get("generation", 6), GEN_6)

    rosters = {u.id: await get_battle_team(u.id) for u in challengers}
    engine, challenger_side, boss_side = build_boss_battle_engine(
        bot, rosters, [u.id for u in challengers], boss_user_id, boss_team, ruleset, format=format)
    if allow_items:
        await populate_bags(challenger_side)
    view = BattleView(engine, challenger_side, boss_side, is_wild=False, ai_side=boss_side, bot=bot, guild_id=guild_id, allow_items=allow_items)
    embed, file = await render_battle_message(engine, challenger_side, boss_side, is_wild=False)
    return embed, file, view


class BattleView(View):
    def __init__(
        self, engine, my_side: Side, opp_side: Side, *, is_wild: bool,
        ai_side: Side | None = None, sibling: BattleView | None = None,
        practice: bool = False, bot=None, guild_id: int | None = None, timeout: float = 180,
        allow_items: bool = True, spawn: dict | None = None, channel_id: int | None = None
    ):
        super().__init__(timeout=timeout)
        self.engine = engine
        self.allow_items = allow_items
        self.spawn = spawn
        self.channel_id = channel_id
        self.my_side = my_side
        self.opp_side = opp_side
        self.is_wild = is_wild
        self.practice = practice
        self.bot = bot
        self.guild_id = guild_id
        self.ai_side = ai_side
        self.sibling = sibling
        self._message = None
        self._build_menu()

    @property
    def message(self):
        return self._message

    @message.setter
    def message(self, value) -> None:
        self._message = value
        if value is not None:
            self._register()

    def opponent_name(self) -> str:
        trainer_id = self.opp_side.trainer_id
        guild = self.bot.get_guild(self.guild_id) if self.guild_id else None
        member = guild.get_member(trainer_id) if guild and trainer_id else None
        user = member or (self.bot.get_user(trainer_id) if trainer_id else None)
        return user.display_name if user else "your opponent"

    def _participants(self) -> set[int]:
        ids = {self.my_side.trainer_id, *(b.owner_id for b in self.my_side.roster)}
        return {i for i in ids if isinstance(i, int) and i > 0}

    def _register(self) -> None:
        ACTIVE_BATTLES.update(self._participants())
        if self.channel_id is not None:
            CHANNEL_BATTLES[self.channel_id].add(self)

    def _release(self) -> None:
        ACTIVE_BATTLES.difference_update(self._participants())
        if self.channel_id is not None:
            CHANNEL_BATTLES[self.channel_id].discard(self)
            if not CHANNEL_BATTLES[self.channel_id]:
                del CHANNEL_BATTLES[self.channel_id]

    def stop(self) -> None:
        self._release()
        super().stop()

    def on_channel_message(self, author_id: int) -> None:
        if author_id in self._participants():
            self._refresh_timeout()

    async def on_timeout(self) -> None:
        if self.engine.is_over:
            return
        self.engine.conclude(None, "timeout")
        await self._show_battle_end(None)
        if self.sibling is not None and self.sibling.message is not None:
            await self.sibling._show_battle_end(None)

    async def interaction_check(self, interaction: Interaction) -> bool:
        allowed = {self.my_side.trainer_id, *(b.owner_id for b in self.my_side.roster)}
        allowed.discard(None)
        if interaction.user.id not in allowed:
            await interaction.response.send_message("This isn't for you!", ephemeral=True)
            return False
        return True

    def _build_menu(self) -> None:
        self.clear_items()
        if self.engine.is_awaiting_replacement(self.my_side):
            pick = Button(label="Send out next Pokémon", emoji="🔄", style=ButtonStyle.success, custom_id="bv:switch")
            pick.callback = self._on_switch
            self.add_item(pick)
            if self.engine.has_pending(self.my_side) and not self._choices_done():
                undo = Button(label="Undo", emoji="↩️", style=ButtonStyle.grey, custom_id="bv:undo")
                undo.callback = self._on_undo
                self.add_item(undo)
            return
        if self.engine._awaiting_replacement:
            wait = Button(label=f"Waiting for {self.opponent_name()} to send out their next Pokémon..."[:80], style=ButtonStyle.grey, disabled=True, custom_id="bv:wait")
            self.add_item(wait)
            return
        actor = self._menu_actor()
        fight = Button(label=f"Fight ({actor.identity.name})" if actor is not None else "Fight", emoji="⚔️",
                       style=ButtonStyle.danger, custom_id="bv:fight")
        fight.callback = self._on_fight
        self.add_item(fight)

        if self.allow_items:
            bag = Button(label="Bag", emoji="🎒", style=ButtonStyle.blurple, custom_id="bv:bag")
            bag.callback = self._on_bag
            self.add_item(bag)

        switch = Button(label="Switch", emoji="🔄", style=ButtonStyle.blurple, custom_id="bv:switch")
        switch.callback = self._on_switch
        self.add_item(switch)

        if self.engine.has_pending(self.my_side) and not self._choices_done():
            undo = Button(label="Undo", emoji="↩️", style=ButtonStyle.grey, custom_id="bv:undo")
            undo.callback = self._on_undo
            self.add_item(undo)

        exit_label = "Run" if self.is_wild else "Forfeit"
        exit_btn = Button(label=exit_label, emoji="🚪", style=ButtonStyle.grey, custom_id="bv:exit")
        exit_btn.callback = self._on_exit
        self.add_item(exit_btn)

    async def render_and_show(self, interaction: Interaction) -> None:
        embed, file = await render_battle_message(self.engine, self.my_side, self.opp_side, is_wild=self.is_wild)
        await edit_message(interaction, embed=embed, attachments=[file], view=self)

    async def _on_fight(self, interaction: Interaction) -> None:
        active = await self._actor_for(interaction)
        if active is None:
            return
        moves = self.engine.legal_moves(active)
        view = MoveSelectView(self, active, moves)
        embed, file = await render_battle_message(self.engine, self.my_side, self.opp_side, is_wild=self.is_wild)
        await interaction.response.edit_message(embed=embed, attachments=[file], view=view)

    async def _on_bag(self, interaction: Interaction) -> None:
        active = await self._actor_for(interaction)
        if active is None:
            return
        view = BagCategoryView(self, active)
        view._build_for(interaction.user.id)
        embed, file = await render_battle_message(self.engine, self.my_side, self.opp_side, is_wild=self.is_wild)
        await interaction.response.edit_message(embed=embed, attachments=[file], view=view)

    async def _on_switch(self, interaction: Interaction) -> None:
        forced = self.engine.is_awaiting_replacement(self.my_side)
        uid = interaction.user.id
        active = self._vacated_battler(uid) if forced else await self._actor_for(interaction)
        if active is None:
            return
        taken = self.engine.chosen_replacements(self.my_side)
        options = [b for b in self.engine.legal_switches(self.my_side) if b not in taken and self._owns(b, uid)]
        if forced and not options:
            await interaction.response.send_message("You have no Pokémon left to send out! Your partner will choose a replacement for you.", ephemeral=True)
            return
        view = SwitchSelectView(self, active, options)
        embed, file = await render_battle_message(self.engine, self.my_side, self.opp_side, is_wild=self.is_wild)
        await interaction.response.edit_message(embed=embed, attachments=[file], view=view)

    async def _on_exit(self, interaction: Interaction) -> None:
        living = [b for b in self.my_side.active if b is not None and not b.fainted] or [self._my_active_battler()]
        if not self.engine._awaiting_replacement:
            for b in living[1:]:
                await self.engine.submit_action(self.my_side, ForfeitAction(user=b))
        await self.submit_and_advance(interaction, ForfeitAction(user=living[0]))

    async def _on_undo(self, interaction: Interaction) -> None:
        uid = interaction.user.id
        self.engine.retract_actions(self.my_side, [b for b in self.my_side.active if b is not None and self._owns(b, uid)])
        self._build_menu()
        await self.render_and_show(interaction)

    def _my_active_battler(self) -> Battler:
        return (next((b for b in self.my_side.active if b is not None and not b.fainted), None)
                or next(b for b in self.my_side.active if b is not None))

    @staticmethod
    def _owns(battler, uid) -> bool:
        owner = battler.owner_id
        return uid is None or owner is None or owner == uid

    def _living(self) -> list:
        return [b for b in self.my_side.active if b is not None and not b.fainted]

    def _unchosen(self, uid=None) -> list:
        return [b for b in self._living() if not self.engine.has_action(self.my_side, b) and self._owns(b, uid)]

    def _menu_actor(self):
        todo = self._unchosen()
        if len(self._living()) < 2 or not todo or len({b.owner_id for b in self._living()}) != 1:
            return None
        return todo[0]

    def _choices_done(self) -> bool:
        eng = self.engine
        slots = eng._awaiting_replacement.get(id(self.my_side))
        if slots:
            return sum(1 for k in eng._pending if k[0] == id(self.my_side)) >= len(slots)
        return eng._side_ready(self.my_side)

    async def _actor_for(self, interaction: Interaction):
        todo = self._unchosen(interaction.user.id)
        if todo:
            return todo[0]
        if len(self._living()) > 1 and any(self._owns(b, interaction.user.id) for b in self._living()):
            await interaction.response.send_message("You've already chosen for your Pokémon this turn! Use Undo to change it, or wait for the others.", ephemeral=True)
            return None
        return self._my_active_battler()

    def _vacated_battler(self, uid=None) -> Battler:
        side, eng = self.my_side, self.engine
        slots = [i for i in (eng._awaiting_replacement.get(id(side)) or []) if i < len(side.active) and side.active[i] is not None]
        free = [side.active[i] for i in slots if not eng.has_action(side, side.active[i])]
        mine = [b for b in free if self._owns(b, uid)]
        for group in (mine, free):
            if group:
                return group[0]
        fainted = next((b for b in side.active if b is not None and b.fainted), None)
        return fainted if fainted is not None else self._my_active_battler()

    async def _throw_frame(self, interaction: Interaction, pause: float, push: bool) -> None:
        if push:
            try:
                await edit_message(interaction, embed=battle_embed(self.engine), view=None)
            except Exception:
                logging.getLogger(__name__).exception("throw animation frame failed")
        await asyncio.sleep(pause)

    async def _flush_bags(self) -> None:
        if self.practice:
            return
        try:
            await flush_bag_usage(self.my_side, self.opp_side)
        except Exception:
            logging.getLogger(__name__).exception("flush_bag_usage failed; will retry next turn")

    async def _ai_submit_if_needed(self) -> None:
        eng = self.engine
        if self.ai_side is None or eng.has_pending(self.ai_side) or not self.ai_side.has_any_left():
            return
        if eng._awaiting_replacement and not eng.is_awaiting_replacement(self.ai_side):
            return
        for action in battle_ai.choose_next_actions(eng, self.ai_side, self.my_side):
            await eng.submit_action(self.ai_side, action)

    async def _resolve_and_settle(self) -> None:
        eng = self.engine
        await eng.resolve_turn()
        for _ in range(8):
            if eng.is_over or self.ai_side is None or not eng.is_awaiting_replacement(self.ai_side):
                break
            await self._ai_submit_if_needed()
            if not eng.ready_to_resolve:
                break
            await eng.resolve_turn()

    async def submit_and_advance(self, interaction: Interaction, action) -> None:
        if self.engine.is_awaiting_replacement(self.my_side) and not isinstance(action, SwitchAction):
            await interaction.response.send_message("Choose which Pokémon to send out next.", ephemeral=True)
            return
        if self.engine._awaiting_replacement and not self.engine.is_awaiting_replacement(self.my_side):
            await interaction.response.send_message(f"Waiting for {self.opponent_name()} to send out their next Pokémon.", ephemeral=True)
            return
        if not interaction.response.is_done():
            await interaction.response.defer()
        await self.engine.submit_action(self.my_side, action)
        await self._ai_submit_if_needed()
        if self.engine.ready_to_resolve:
            self.engine.on_throw = lambda pause, push=True: self._throw_frame(interaction, pause, push)
            try:
                await self._resolve_and_settle()
            finally:
                self.engine.on_throw = None
            await self._flush_bags()
            if self.engine.is_over:
                await self._show_battle_end(interaction)
                if self.sibling is not None:
                    await self.sibling._show_battle_end(None)
                return
            self._build_menu()
            await self.render_and_show(interaction)
            if self.sibling is not None:
                self.sibling._build_menu()
                await self.sibling._redraw()
        elif self.sibling is not None and self._choices_done():
            self.clear_items()
            embed, file = await render_battle_message(self.engine, self.my_side, self.opp_side, is_wild=False)
            embed.description = (embed.description + "\n\n" if embed.description else "") + f"-# Waiting for {self.opponent_name()} to choose..."
            await edit_message(interaction, embed=embed, attachments=[file], view=self)
        else:
            self._build_menu()
            await self.render_and_show(interaction)

    async def _redraw(self) -> None:
        # not `_refresh`: discord.ui.View._refresh(components) is internal API that the
        # gateway calls on every MESSAGE_UPDATE for a tracked view
        if self.message is None:
            return
        embed, file = await render_battle_message(self.engine, self.my_side, self.opp_side, is_wild=self.is_wild)
        await self.message.edit(embed=embed, attachments=[file], view=self)

    async def _show_battle_end(self, interaction: Interaction | None) -> None:
        winner = self.engine.winner
        caught = self.engine.conclusion == "caught"
        if caught:
            result_line = f"You caught **{self.engine.catch.battler.name}**!"
        elif self.engine.conclusion == "forfeit":
            if self.is_wild:
                result_line = "You got away safely!"
            elif winner is self.my_side:
                result_line = f"**{self.opponent_name()}** forfeited!"
            else:
                result_line = "You forfeited the battle."
        elif self.engine.conclusion == "timeout":
            result_line = "The battle timed out from inactivity."
        elif winner is None:
            result_line = "The battle ended in a draw."
        elif winner is self.my_side:
            result_line = "You won the battle!"
        else:
            result_line = "You lost the battle."

        reward_lines: list[str] = []
        if not self.practice:
            await persist_battle_result(self.my_side, self.opp_side)
            await self._flush_bags()
            try:
                if caught:
                    reward_lines = await finalize_catch(
                        self.bot, self.engine, self.my_side, guild_id=self.guild_id,
                        spawn=self.spawn, channel_id=self.channel_id)
                elif self.is_wild and winner is self.my_side and self.engine.conclusion is None:
                    wild = next((b for b in self.opp_side.active if b is not None), None) or self.opp_side.roster[0]
                    species = get_species_repo().get(wild.identity.species_id)
                    my_active = next((b for b in self.my_side.active if b is not None), None)
                    if species and self.my_side.trainer_id is not None:
                        reward_lines = await award_wild_defeat_rewards(
                            interaction.client,
                            self.my_side.trainer_id,
                            int(my_active.id.split(":", 1)[1]) if my_active else None,
                            species, wild.identity.level,
                            my_active.identity.level if my_active else wild.identity.level,
                            shiny=bool(getattr(self.opp_side.wild_encounter, "shiny", False)))
                    if self.spawn is not None:
                        await update_wild_spawn_embed(self.channel_id, self.spawn.get("message_id"), self.spawn, "This Pokémon was defeated!")
                elif not self.is_wild and self.ai_side is None and winner is not None and winner is self.my_side:
                    loser_side = self.opp_side
                    if loser_side.trainer_id is not None:
                        reward_lines = await award_duel_win_rewards(interaction.client, winner, loser_side.trainer_id)
                        await repository.record_duel_win(winner.trainer_id)
                        await repository.record_duel_loss(loser_side.trainer_id)
            except Exception:
                logging.getLogger(__name__).exception("battle-end rewards/catch failed")
                if caught:
                    reward_lines = ["⚠️ Something went wrong saving your catch! Please report this."]

            if self.spawn is not None and not caught and not self.spawn.get("claimed"):
                self.spawn["in_battle"] = False

            if self.bot is not None and self.guild_id is not None and self.my_side.trainer_id is not None:
                try:
                    await repository.sync_achievement_progress(self.bot, self.guild_id, self.my_side.trainer_id)
                except Exception:
                    pass

        embed, file = await render_battle_message(self.engine, self.my_side, self.opp_side, is_wild=self.is_wild)
        extra = "\n".join([f"**{result_line}**", *reward_lines])
        embed.description = (embed.description + "\n\n" if embed.description else "") + extra
        self.clear_items()
        if interaction is not None:
            await edit_message(interaction, embed=embed, attachments=[file], view=None)
        elif self.message is not None:
            await self.message.edit(embed=embed, attachments=[file], view=None)
        self.stop()


class _ChildBattleView(View):
    def __init__(self, parent: BattleView, timeout: float = 180):
        super().__init__(timeout=timeout)
        self.parent = parent

    async def interaction_check(self, interaction: Interaction) -> bool:
        return await self.parent.interaction_check(interaction)


class MoveSelectView(_ChildBattleView):
    def __init__(self, parent: BattleView, user: Battler, moves: list, timeout: float = 180):
        super().__init__(parent, timeout=timeout)
        self.user = user
        self.moves = moves
        self._build()

    def _build(self) -> None:
        self.clear_items()
        options = []
        for m in self.moves[:4]:
            label = f"{m.display_name} ({m.pp_current}/{m.pp_max})"
            description = m.disabled_reason if m.disabled else f"{m.type_name} · {m.category.value.title()}"
            options.append(SelectOption(label=label, value=m.slug, description=description, default=False))
        doubles = len(self.parent._living()) > 1
        select = Select(placeholder=f"Choose a move for {self.user.identity.name}..." if doubles else "Choose a move...",
                        options=options or [SelectOption(label="No moves available", value="__none__")])
        select.callback = self._on_pick
        self.add_item(select)

        back = Button(label="Back", style=ButtonStyle.grey, custom_id="bv:back")
        back.callback = self._on_back
        self.add_item(back)

    async def _on_pick(self, interaction: Interaction) -> None:
        slug = interaction.data["values"][0]
        chosen = next((m for m in self.moves if m.slug == slug), None)
        if chosen is None or chosen.disabled:
            await interaction.response.defer()
            return
        if chosen.needs_target_prompt:
            parent = self.parent
            targets = target_choices(parent.engine.moves.spec(chosen.slug).target, self.user, parent.my_side, parent.opp_side)
            if len(targets) > 1:
                view = TargetSelectView(parent, self.user, chosen.slug, targets)
                embed, file = await render_battle_message(parent.engine, parent.my_side, parent.opp_side, is_wild=parent.is_wild)
                await interaction.response.edit_message(embed=embed, attachments=[file], view=view)
                return
            await parent.submit_and_advance(interaction, MoveAction(user=self.user, move_slug=chosen.slug, targets=tuple(targets)))
            return
        action = MoveAction(user=self.user, move_slug=chosen.slug)
        await self.parent.submit_and_advance(interaction, action)

    async def _on_back(self, interaction: Interaction) -> None:
        self.parent._build_menu()
        await self.parent.render_and_show(interaction)


class TargetSelectView(_ChildBattleView):
    def __init__(self, parent: BattleView, user: Battler, move_slug: str, targets: list[Battler], timeout: float = 180):
        super().__init__(parent, timeout=timeout)
        self.user = user
        self.move_slug = move_slug
        ally_side = parent.my_side.active
        names = [t.identity.name for t in targets]
        for t in targets:
            name = t.identity.name
            if names.count(name) > 1:
                side = parent.my_side if t in ally_side else parent.opp_side
                name = f"{name} #{side.active.index(t) + 1}"
            if t is user:
                label, style = f"{name} (self)", ButtonStyle.blurple
            elif t in ally_side:
                label, style = f"{name} (ally)", ButtonStyle.success
            else:
                label, style = f"{name} (foe)", ButtonStyle.danger
            btn = Button(label=label, style=style)
            btn.callback = self._make_callback(t)
            self.add_item(btn)
        back = Button(label="Back", style=ButtonStyle.grey)
        back.callback = self._on_back
        self.add_item(back)

    def _make_callback(self, target: Battler):
        async def _cb(interaction: Interaction) -> None:
            action = MoveAction(user=self.user, move_slug=self.move_slug, targets=(target,))
            await self.parent.submit_and_advance(interaction, action)
        return _cb

    async def _on_back(self, interaction: Interaction) -> None:
        self.parent._build_menu()
        await self.parent.render_and_show(interaction)


class SwitchSelectView(_ChildBattleView):
    def __init__(self, parent: BattleView, user: Battler, options: list[Battler], timeout: float = 180):
        super().__init__(parent, timeout=timeout)
        self.user = user
        self.options = options
        self._build()

    def _build(self) -> None:
        self.clear_items()
        opts = [
            SelectOption(label=f"{b.identity.name} (Lv.{b.identity.level})", value=str(i), description=f"{b.vitals.hp}/{b.vitals.max_hp} HP")
            for i, b in enumerate(self.options)
        ]
        select = Select(placeholder="Choose a Pokémon...", options=opts or [SelectOption(label="No other Pokémon", value="__none__")])
        select.callback = self._on_pick
        self.add_item(select)

        back = Button(label="Back", style=ButtonStyle.grey)
        back.callback = self._on_back
        self.add_item(back)

    async def _on_pick(self, interaction: Interaction) -> None:
        idx = interaction.data["values"][0]
        if idx == "__none__":
            await interaction.response.defer()
            return
        replacement = self.options[int(idx)]
        action = SwitchAction(user=self.user, replacement=replacement)
        await self.parent.submit_and_advance(interaction, action)

    async def _on_back(self, interaction: Interaction) -> None:
        self.parent._build_menu()
        await self.parent.render_and_show(interaction)


_BAG_TABS = (
    ("ball", "Poké Balls", "🔴"), ("medicine", "Medicine", "💊"),
    ("battle", "Battle Items", "⚔️")
)


def _queued_items(parent: BattleView, uid: int) -> list:
    return [a for (sid, _), a in parent.engine._pending.items()
            if sid == id(parent.my_side) and isinstance(a, ItemAction) and a.trainer_id == uid]


def _my_bag(parent: BattleView, uid: int) -> dict[str, int]:
    bag = dict(parent.my_side.bags.get(uid, {}))
    for a in _queued_items(parent, uid):
        bag[a.item_name] = bag.get(a.item_name, 0) - 1
    return bag


class BagCategoryView(_ChildBattleView):
    def __init__(self, parent: BattleView, user: Battler, timeout: float = 180):
        super().__init__(parent, timeout=timeout)
        self.user = user
        self._built_for: int | None = None

    def _build_for(self, uid: int) -> None:
        self.clear_items()
        bag = _my_bag(self.parent, uid)
        for cat, label, emoji in _BAG_TABS:
            n = sum(q for name, q in bag.items() if q > 0 and (it := resolve_bag_item(name)) and it.category == cat)
            btn = Button(label=f"{label} ({n})", emoji=emoji, style=ButtonStyle.blurple, disabled=n == 0)
            btn.callback = self._tab_callback(cat)
            self.add_item(btn)
        back = Button(label="Back", style=ButtonStyle.grey)
        back.callback = self._on_back
        self.add_item(back)

    def _tab_callback(self, cat: str):
        async def cb(interaction: Interaction) -> None:
            view = ItemSelectView(self.parent, self.user, cat, interaction.user.id)
            embed, file = await render_battle_message(
                self.parent.engine, self.parent.my_side, self.parent.opp_side, is_wild=self.parent.is_wild)
            await interaction.response.edit_message(embed=embed, attachments=[file], view=view)
        return cb

    async def _on_back(self, interaction: Interaction) -> None:
        self.parent._build_menu()
        await self.parent.render_and_show(interaction)


class ItemSelectView(_ChildBattleView):
    def __init__(self, parent: BattleView, user: Battler, category: str, uid: int, timeout: float = 180):
        super().__init__(parent, timeout=timeout)
        self.user, self.category, self.uid = user, category, uid
        self._build()

    def _items(self):
        order = {n: i for i, n in enumerate((*POKEBALL_DATA, *BATTLE_ITEMS))}
        owned = [(resolve_bag_item(n), q) for n, q in _my_bag(self.parent, self.uid).items() if q > 0]
        return sorted(((it, q) for it, q in owned if it and it.category == self.category),
                      key=lambda t: order.get(t[0].name, 999))

    def _build(self) -> None:
        self.clear_items()
        opts = [SelectOption(label=f"{it.name} ×{q}", value=it.name,
                             description=(it.data.get("desc") or "")[:100] or None)
                for it, q in self._items()[:25]]
        select = Select(placeholder="Choose an item...",
                        options=opts or [SelectOption(label="Nothing here", value="__none__")])
        select.callback = self._on_pick
        self.add_item(select)
        back = Button(label="Back", style=ButtonStyle.grey)
        back.callback = self._on_back
        self.add_item(back)

    async def _on_pick(self, interaction: Interaction) -> None:
        name = interaction.data["values"][0]
        item = resolve_bag_item(name) if name != "__none__" else None
        if item is None:
            await interaction.response.defer()
            return
        if item.target_kind == "none":
            action = ItemAction(user=self.user, item_name=name, trainer_id=self.uid)
            await self.parent.submit_and_advance(interaction, action)
            return
        view = ItemTargetSelectView(self.parent, self.user, item, self.uid)
        embed, file = await render_battle_message(
            self.parent.engine, self.parent.my_side, self.parent.opp_side, is_wild=self.parent.is_wild)
        await interaction.response.edit_message(embed=embed, attachments=[file], view=view)

    async def _on_back(self, interaction: Interaction) -> None:
        view = BagCategoryView(self.parent, self.user)
        view._build_for(interaction.user.id)
        embed, file = await render_battle_message(
            self.parent.engine, self.parent.my_side, self.parent.opp_side, is_wild=self.parent.is_wild)
        await interaction.response.edit_message(embed=embed, attachments=[file], view=view)


class ItemTargetSelectView(_ChildBattleView):
    def __init__(self, parent: BattleView, user: Battler, item, uid: int, timeout: float = 180):
        super().__init__(parent, timeout=timeout)
        self.user, self.item, self.uid = user, item, uid
        side = parent.my_side
        queued = {id(a.target) for a in _queued_items(parent, uid) if a.item_name == item.name}
        self.candidates = [b for b in side.roster
                           if b.owner_id == uid and id(b) not in queued
                           and item.blocked_reason(parent.engine, side, b) is None][:25]
        self._build()

    def _build(self) -> None:
        self.clear_items()
        opts = [SelectOption(label=f"{b.name} (Lv. {b.identity.level})",
                             value=str(i), description=f"HP {b.vitals.hp}/{b.vitals.max_hp}"
                             + (f" · {b.vitals.status}" if b.vitals.status else ""))
                for i, b in enumerate(self.candidates)]
        select = Select(placeholder=f"Use {self.item.name} on...",
                        options=opts or [SelectOption(label="Nothing to use it on", value="__none__")])
        select.callback = self._on_pick
        self.add_item(select)
        back = Button(label="Back", style=ButtonStyle.grey)
        back.callback = self._on_back
        self.add_item(back)

    async def _on_pick(self, interaction: Interaction) -> None:
        val = interaction.data["values"][0]
        if val == "__none__":
            await interaction.response.defer()
            return
        target = self.candidates[int(val)]
        action = ItemAction(user=self.user, item_name=self.item.name, target=target, trainer_id=self.uid)
        await self.parent.submit_and_advance(interaction, action)

    async def _on_back(self, interaction: Interaction) -> None:
        view = BagCategoryView(self.parent, self.user)
        view._build_for(interaction.user.id)
        embed, file = await render_battle_message(self.parent.engine, self.parent.my_side, self.parent.opp_side, is_wild=self.parent.is_wild)
        await interaction.response.edit_message(embed=embed, attachments=[file], view=view)
