from __future__ import annotations

import asyncio
import logging

from discord import ButtonStyle, Embed, Forbidden, HTTPException, Interaction, NotFound
from discord.ui import Button, Select, View

from core import i18n

from .actions import ForfeitAction, SwitchAction
from .battle_view import BattleView, DuelObserver, _bench_option, battle_title, build_pvp_hubs, edit_message
from .text import ut, ut_user

log = logging.getLogger(__name__)


class DmPanelView(BattleView):

    def __init__(self, hub: BattleView, user_id: int, lang: str):
        self.hub = hub
        self.user_id = user_id
        super().__init__(
            hub.engine, hub.my_side, hub.opp_side, is_wild=False, practice=hub.practice, bot=hub.bot,
            guild_id=hub.guild_id, allow_items=hub.allow_items, channel_id=hub.channel_id)
        self.lang = self.child_lang = lang
        self.title = battle_title(is_wild=False, lang=lang)
        self._build_menu()

    @property
    def message(self):
        return self._message

    @message.setter
    def message(self, value) -> None:
        self._message = value

    def stop(self) -> None:
        View.stop(self)

    def _drop(self) -> None:
        self.hub.panels.pop(self.user_id, None)
        self.message = None
        self.stop()

    def _bump_idle(self) -> None:
        self.hub._bump_idle()

    async def interaction_check(self, interaction: Interaction) -> bool:
        if interaction.user.id != self.user_id:
            await self._say(interaction, "reply.not_for_you")
            return False
        self._bump_idle()
        return True

    def _replacement_options(self) -> list:
        eng, side, uid = self.engine, self.my_side, self.user_id
        bench = self._forced_switch_options()
        mine = [b for b in bench if self._owns(b, uid)]
        vacated = [side.active[i] for i in eng._awaiting_replacement.get(id(side), [])
                   if i < len(side.active) and side.active[i] is not None and not eng.has_action(side, side.active[i])]
        if not mine or not vacated:
            return []
        if any(v.owner_id == uid for v in vacated):
            return mine
        return mine if any(not any(self._owns(b, v.owner_id) for b in bench) for v in vacated) else []

    def _add_button(self, key: str, callback, *, emoji: str | None = None, style=ButtonStyle.grey, **fmt) -> None:
        button = Button(label=ut(self.lang, f"battle_view.menu.{key}", **fmt)[:80], emoji=emoji, style=style, disabled=callback is None)
        if callback is not None:
            button.callback = callback
        self.add_item(button)

    def _build_menu(self) -> None:
        self.current_child = None
        self.clear_items()
        eng, side, uid = self.engine, self.my_side, self.user_id
        if eng.is_over:
            return
        has_pending = any(b.owner_id == uid and eng.has_action(side, b) for b in side.active if b is not None)
        can_undo = has_pending and not self._choices_done()

        if eng.is_awaiting_replacement(side):
            bench = self._replacement_options()
            if bench:
                options = [_bench_option(i, b, self.lang) for i, b in enumerate(bench[:25])]
                for option, battler in zip(options, bench):
                    option.value = str(battler.id)
                placeholder = ut(self.lang, "battle_view.menu.revive_choose" if eng.is_awaiting_revival(side) else "battle_view.menu.forced_choose")
                select = Select(placeholder=placeholder, options=options)
                select.callback = self._on_forced_pick
                self.add_item(select)
            else:
                self._add_button("waiting_partner", None)
            if can_undo:
                self._add_button("undo", self._on_undo, emoji="↩️")
            return
        if eng._awaiting_replacement:
            self._add_button("waiting_replacement", None, opponent=self.opponent_name())
            return

        if self._unchosen(uid):
            actor = self._unchosen(uid)[0]
            if eng.must_recharge(actor):
                self._add_button("recharge_actor", self._on_recharge, emoji="💤", style=ButtonStyle.blurple, name=actor.identity.name)
            else:
                self._add_button("fight", self._on_fight, emoji="⚔️", style=ButtonStyle.danger)
                if self.allow_items:
                    self._add_button("bag", self._on_bag, emoji="🎒", style=ButtonStyle.blurple)
                self._add_button("switch", self._on_switch, emoji="🔄", style=ButtonStyle.blurple)
        else:
            self._add_button("waiting_partner", None)
            if can_undo:
                self._add_button("undo", self._on_undo, emoji="↩️")
        self._add_button("forfeit", self._on_exit, emoji="🏳️")

    async def _actor_for(self, interaction: Interaction):
        todo = self._unchosen(self.user_id)
        if todo:
            return todo[0]
        await self._say(interaction, "reply.already_chosen")
        return None

    async def _on_forced_pick(self, interaction: Interaction) -> None:
        value = interaction.data["values"][0]
        replacement = next((b for b in self._replacement_options() if str(b.id) == value), None)
        if replacement is None:
            await self._say(interaction, "reply.pokemon_unavailable")
            return
        await self.submit_and_advance(
            interaction, SwitchAction(user=self._vacated_battler(self.user_id), replacement=replacement))

    def _may_submit(self, action) -> bool:
        if self.engine.is_awaiting_replacement(self.my_side):
            return isinstance(action, SwitchAction) and action.replacement in self._replacement_options()
        if isinstance(action, ForfeitAction):
            return True
        return action.user in self.my_side.active and not self.engine.has_action(self.my_side, action.user)

    async def submit_and_advance(self, interaction: Interaction, action) -> None:
        eng = self.engine
        if eng.is_over:
            await interaction.response.defer()
            return
        if eng.is_awaiting_replacement(self.my_side) and not isinstance(action, SwitchAction):
            await self._say(interaction, "reply.choose_replacement")
            return
        if eng._awaiting_replacement and not eng.is_awaiting_replacement(self.my_side):
            await self._say(interaction, "reply.waiting_for_replacement", opponent=self.opponent_name())
            return
        if not self._may_submit(action):
            await self._say(interaction, "reply.menu_expired")
            return
        epoch = eng.ui_epoch
        if isinstance(action, ForfeitAction):
            eng.forfeited_by = interaction.user
        await interaction.response.defer()
        if not await self.hub._advance(None, action, self.user_id, epoch) and not eng.is_over:
            await interaction.followup.send(await ut_user(self.user_id, "battle_view.reply.menu_expired"), ephemeral=True)

    async def _on_undo(self, interaction: Interaction) -> None:
        await interaction.response.defer()
        eng, side = self.engine, self.my_side
        async with eng.ui_lock:
            if eng.is_over:
                return
            eng.retract_actions(side, [b for b in side.active if b is not None and b.owner_id == self.user_id])
            self._build_menu()
            await edit_message(interaction, **await self.render_kwargs(rebuild_image=False), view=self)
            self.hub._build_menu()
            await self.hub._redraw()

    async def edit_own_message(self, **kwargs) -> None:
        if self.message is None:
            return
        try:
            await self.message.edit(**kwargs)
        except (NotFound, Forbidden):
            self._drop()
        except HTTPException:
            log.exception("could not update a DM battle menu")

    async def move_to_dms(self) -> bool:
        self._drop()
        return False

    async def sync(self, *, rebuild_image: bool = True) -> None:
        if self.engine.is_over:
            return
        try:
            self._build_menu()
            await self.edit_own_message(**await self.render_kwargs(rebuild_image=rebuild_image), view=self)
        except Exception:
            log.exception("could not refresh a DM battle menu")

    async def finish(self, final: Embed) -> None:
        try:
            _, file = await self.render()
            self.clear_items()
            await self.edit_own_message(embed=final.copy(), attachments=[file], view=None)
        except Exception:
            log.exception("could not show the end of the battle in DMs")
        finally:
            self._drop()


async def open_dm_panels(hubs, *, hold_lock: bool = True) -> list[int]:
    hubs = [h for h in hubs if h is not None]
    engine = hubs[0].engine
    failed: list[int] = []

    async def open_one(hub: BattleView, uid: int) -> None:
        try:
            user = hub.bot.get_user(uid) or await hub.bot.fetch_user(uid)
            panel = DmPanelView(hub, uid, await i18n.get_user_language(uid))
            embed, file = await panel.render()
            panel.message = await user.send(embed=embed, file=file, view=panel)
            hub.panels[uid] = panel
        except Exception:
            log.warning("could not DM a battle menu to %s", uid, exc_info=True)
            failed.append(uid)

    async def open_all() -> None:
        if not engine.is_over:
            await asyncio.gather(*(open_one(hub, uid) for hub in hubs for uid in sorted(hub._participants())))

    if hold_lock:
        async with engine.ui_lock:
            await open_all()
    else:
        await open_all()
    return failed


async def _close_panels(hubs) -> None:
    for hub in hubs:
        for panel in list(hub.panels.values()):
            try:
                if panel.message is not None:
                    await panel.message.delete()
            except Exception:
                log.debug("could not remove a DM battle menu", exc_info=True)
            panel._drop()


def _attach_observer(hubs, observer: DuelObserver) -> None:
    for hub in hubs:
        hub.observer = observer


async def start_private_encounter(
    bot, rosters: dict[int, list[dict]], side_a_ids: list[int], side_b_ids: list[int], *,
    format: str, practice: bool, allow_items: bool, channel_id: int, guild_id: int | None
):
    view_a, view_b = await build_pvp_hubs(
        bot, rosters, side_a_ids, side_b_ids, format=format, practice=practice, allow_items=allow_items,
        channel_id=channel_id, guild_id=guild_id)
    hubs = (view_a, view_b)
    failed = await open_dm_panels(hubs)
    if failed:
        await _close_panels(hubs)
        for hub in hubs:
            hub.stop()
        return None, None, None, failed

    observer = DuelObserver(view_a)
    _attach_observer(hubs, observer)
    for hub in hubs:
        hub._register()
    embed, file = await observer.render()
    return embed, file, observer, []


async def convert_to_private(hub: BattleView) -> None:
    if hub.observer is not None:
        return
    hubs = [h for h in (hub, hub.sibling) if h is not None]
    channel = hub.bot.get_channel(hub.channel_id) or await hub.bot.fetch_channel(hub.channel_id)
    old_messages = [h.message for h in hubs if h.message is not None]

    failed = await open_dm_panels(hubs, hold_lock=False)
    if failed:
        await _close_panels(hubs)
        raise RuntimeError(f"could not DM a battle menu to {failed}")

    observer = DuelObserver(hub)
    _attach_observer(hubs, observer)
    embed, file = await observer.render()
    note = ut(hub.lang, "battle_view.notes.duel_message_deleted")
    embed.description = "\n".join([note, *([embed.description] if embed.description else [])])
    observer.message = await channel.send(embed=embed, file=file)
    for h in hubs:
        h.message = None
    for message in old_messages:
        try:
            await message.delete()
        except Exception:
            log.debug("could not remove the old duel message", exc_info=True)
