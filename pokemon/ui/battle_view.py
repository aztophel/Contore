from __future__ import annotations

import asyncio
import logging
from random import getrandbits
from dataclasses import replace
from time import monotonic

from discord import ButtonStyle, Embed, Forbidden, HTTPException, Interaction, NotFound, PartialEmoji, SelectOption
from discord.ui import Button, Select, View

from core import i18n

from pokemon.battle.ai import policy
from pokemon.battle.ai import legacy
from pokemon.battle.ai.profile import AIProfile
from pokemon.commands import repository
from pokemon.commands.battle_bridge import (
    award_duel_win_rewards,
    award_trainer_battle_xp,
    award_wild_defeat_rewards,
    build_boss_battle_engine,
    build_pvp_battle_engine,
    build_wild_battle_engine,
    finalize_catch,
    flush_bag_usage,
    persist_battle_result,
    populate_bags,
    populate_battle_gear
)
from pokemon.commands.boss_rewards import run_boss_rewards, summarize_battle
from pokemon.commands.display import TYPE_EMOJI, species_emoji
from pokemon.commands.spawn_state import update_wild_spawn_embed
from pokemon.commands.team import get_battle_team
from pokemon.dex.items_repo import BATTLE_ITEMS, MEGA_STONES, POKEBALL_DATA, POKEBALL_EMOJI, item_desc
from pokemon.dex.species import get_default_repository as get_species_repo
from pokemon.generations.ruleset import ALL_GENERATIONS, GEN_6
from pokemon.ui.assets import MEGA_BADGE
from pokemon.battle.gimmicks import gimmick_status, max_move_info, z_option
from pokemon.ui.battle_registry import ACTIVE_BATTLES, CHANNEL_BATTLES

from ..battle.bag import resolve_bag_item
from ..battle.battler import Battler
from ..battle.context import BattleContext
from ..battle.field import Side
from ..battle.targeting import target_choices
from ..battle.volatile import Encore, Substitute, Torment
from .actions import Z_IGNORED_REASONS, ForfeitAction, ItemAction, MoveAction, PassAction, RunAction, SwitchAction
from .battle_render import render_battle_png
from .text import ut, ut_user


BOSS_EMOJI = "<:beyond:1514039587788292236>"
_SEP = " \u200b · \u200b "
_BATTLE_COLOR = 0xF52754
_SHINY_COLOR = 0xFFD700
_CONFIRM_RUN_RARITIES = {"legendary", "mythical"}
MAX_TURN_FAILURES = 3
BATTLE_TIMEOUT_QUIET = 12 * 60 * 60
BATTLE_TIMEOUT_BUSY = 5 * 60
BATTLE_BUSY_THRESHOLD = 5
log = logging.getLogger(__name__)
_WIN_COLOR = 0xF7B71E
_BOSS_WIN_COLOR = 0x880000


def _battler_to_slot_data(battler: Battler | None) -> dict | None:
    if battler is None:
        return None
    identity = battler.identity
    shown = battler.illusion or battler
    shown_id = shown.identity
    return {
        "name": shown_id.name,
        "level": identity.level,
        "hp": battler.vitals.hp,
        "max_hp": battler.vitals.max_hp,
        "status": battler.vitals.status,
        "gender": shown_id.gender,
        "species_id": shown.render_species_id or shown_id.species_id,
        "form": (shown.render_form if shown.render_form is not None else shown_id.form_slug) or None,
        "shiny": shown_id.shiny,
        "mega_evolved": shown.mega_evolved,
        "substitute_active": battler.has(Substitute),
        "caught_ball": battler.caught_ball
    }


def _party_summary(side: Side) -> list[dict] | None:
    roster = getattr(side, "roster", None)
    if roster is None:
        return None
    return [
        {
            "fainted": b.fainted,
            "status": b.vitals.status,
            "active": b in side.active,
            "ball": b.origin_ball
        } for b in roster
    ]


def battle_title(*, is_wild: bool, boss_name: str | None = None, lang: str = i18n.DEFAULT_LANGUAGE) -> str:
    if is_wild:
        return ut(lang, "battle_view.title.wild")
    if boss_name:
        return f"{BOSS_EMOJI} {boss_name.upper()}"
    return ut(lang, "battle_view.title.battle")


async def resolve_trainer_names(bot, guild_id: int | None, user_ids) -> dict[int, str]:
    guild = bot.get_guild(guild_id) if bot is not None and guild_id else None
    names: dict[int, str] = {}
    for uid in user_ids:
        if not isinstance(uid, int) or uid in names:
            continue
        user = (guild.get_member(uid) if guild is not None else None) or (bot.get_user(uid) if bot is not None else None)
        if user is None and bot is not None:
            try:
                user = await bot.fetch_user(uid)
            except HTTPException:
                user = None
        if user is not None:
            names[uid] = user.display_name
    return names


def _fit_description(lines: list[str], limit: int = 4000) -> str:
    text = "\n".join(lines)
    while len(text) > limit and len(lines) > 1:
        lines = lines[1:]
        text = "\n".join(lines)
    return text[-limit:]


def _emoji_for(b: Battler):
    return species_emoji(b.identity.species_id, b.identity.shiny, b.identity.form_slug)


def wild_battle_color(is_wild: bool, opp_side: Side) -> int:
    encounter = opp_side.wild_encounter
    return _SHINY_COLOR if is_wild and encounter is not None and encounter.shiny else _BATTLE_COLOR


async def render_battle_message(engine, my_side: Side, opp_side: Side, *, is_wild: bool,
                                title: str | None = None, rebuild_image: bool = True) -> tuple[Embed, any]:
    color = wild_battle_color(is_wild, opp_side)
    if not rebuild_image:
        return battle_embed(engine, title=title or battle_title(is_wild=is_wild, lang=engine.lang), color=color), None
    my_slots = [_battler_to_slot_data(b) for b in my_side.active]
    opp_slots = [_battler_to_slot_data(b) for b in opp_side.active]
    weather = engine.field.get_weather()
    terrain = engine.field.get_terrain()

    bg_seed = getattr(engine, "bg_seed", None)
    if bg_seed is None:
        bg_seed = engine.bg_seed = getrandbits(32)

    file = await render_battle_png(
        my_slots, opp_slots, weather=weather, terrain=terrain,
        my_party=_party_summary(my_side), opp_party=_party_summary(opp_side),
        trainer_ids=None if is_wild else [getattr(opp_side, "trainer_id", 0)],
        bg_seed=bg_seed
    )
    return battle_embed(engine, title=title or battle_title(is_wild=is_wild, lang=engine.lang), color=color), file


def battle_embed(engine, *, title: str | None = None, color: int = _BATTLE_COLOR) -> Embed:
    embed = Embed(title=title or ut(engine.lang, "battle_view.title.battle"), color=color)
    lines = engine.log[getattr(engine, "turn_log_start", 0):]
    if lines:
        embed.description = _fit_description(lines)
    embed.set_image(url="attachment://battle.png")
    return embed


async def edit_message(interaction: Interaction, **kwargs) -> None:
    if interaction.response.is_done():
        await interaction.edit_original_response(**kwargs)
    else:
        await interaction.response.edit_message(**kwargs)


async def start_wild_encounter(
    bot, user, team: list[dict], encounter, *, channel_id: int, guild_id: int | None,
    spawn: dict | None = None, hunt_trainer_id: int | None = None
):
    cfg = await repository.get_pokemon_config(guild_id) if guild_id else {}
    ruleset = ALL_GENERATIONS.get(cfg.get("generation", 6), GEN_6)

    lang = await i18n.get_user_language(user.id)
    engine, my_side, opp_side = build_wild_battle_engine(bot, user, team, encounter, ruleset, lang=lang)
    engine.trainer_names[user.id] = user.display_name
    await populate_bags(my_side)
    await populate_battle_gear(my_side)
    await engine.start()
    view = BattleView(engine, my_side, opp_side, is_wild=True, ai_side=opp_side, bot=bot, guild_id=guild_id, spawn=spawn, channel_id=channel_id, hunt_trainer_id=hunt_trainer_id)
    embed, file = await view.render()
    return embed, file, view


async def build_pvp_hubs(
    bot, rosters: dict[int, list[dict]], side_a_ids: list[int], side_b_ids: list[int], *,
    format: str, practice: bool, allow_items: bool, channel_id: int, guild_id: int | None
) -> tuple[BattleView, BattleView]:
    cfg = await repository.get_pokemon_config(guild_id) if guild_id else {}
    ruleset = ALL_GENERATIONS.get(cfg.get("generation", 6), GEN_6)

    lang = await i18n.get_public_language(guild_id, side_a_ids[0] if side_a_ids else None)
    engine, side_a, side_b = build_pvp_battle_engine(bot, rosters, side_a_ids, side_b_ids, ruleset, format=format, lang=lang)
    engine.trainer_names.update(await resolve_trainer_names(bot, guild_id, [*side_a_ids, *side_b_ids]))

    if allow_items:
        await populate_bags(side_a, side_b)
    await populate_battle_gear(side_a, side_b)
    await engine.start()
    view_a = BattleView(engine, side_a, side_b, is_wild=False, practice=practice, bot=bot, guild_id=guild_id, allow_items=allow_items, channel_id=channel_id)
    view_b = BattleView(engine, side_b, side_a, is_wild=False, sibling=view_a, practice=practice, bot=bot, guild_id=guild_id, allow_items=allow_items, channel_id=channel_id)
    view_a.sibling = view_b
    return view_a, view_b


async def start_pvp_encounter(
    bot, rosters: dict[int, list[dict]], side_a_ids: list[int], side_b_ids: list[int], *,
    format: str, practice: bool, allow_items: bool, channel_id: int, guild_id: int | None
):
    view_a, view_b = await build_pvp_hubs(
        bot, rosters, side_a_ids, side_b_ids, format=format, practice=practice, allow_items=allow_items,
        channel_id=channel_id, guild_id=guild_id)

    channel = bot.get_channel(channel_id) or await bot.fetch_channel(channel_id)
    embed_b, file_b = await view_b.render()
    view_b.message = await channel.send(embed=embed_b, file=file_b, view=view_b)

    embed_a, file_a = await view_a.render()
    return embed_a, file_a, view_a


def _boss_ai_profile(boss_cfg: dict | None) -> AIProfile:
    cfg = boss_cfg or {}
    try:
        return AIProfile.build(float(cfg.get("ai_goodness", 1.0)), cfg.get("ai_personality") or "balanced")
    except Exception:
        logging.getLogger(__name__).exception("invalid boss AI settings %r; using defaults", cfg)
        return AIProfile.build()


async def start_boss_encounter(
    bot, challengers: list, boss_user_id: int, boss_team: list[dict], *,
    format: str, allow_items: bool, channel_id: int, guild_id: int | None
):
    cfg = await repository.get_pokemon_config(guild_id) if guild_id else {}
    ruleset = ALL_GENERATIONS.get(cfg.get("generation", 6), GEN_6)

    boss_cfg = await repository.get_boss_config(boss_user_id)
    rosters = {u.id: await get_battle_team(u.id) for u in challengers}
    lang = await i18n.get_public_language(guild_id, challengers[0].id if challengers else None)
    engine, challenger_side, boss_side = build_boss_battle_engine(bot, rosters, [u.id for u in challengers], boss_user_id, boss_team, ruleset, format=format, lang=lang)
    boss_name = (boss_cfg or {}).get("display_name") or ut(lang, "battle_view.default_boss_name")
    engine.trainer_names.update({u.id: u.display_name for u in challengers})
    engine.trainer_names[boss_user_id] = boss_name
    if allow_items:
        await populate_bags(challenger_side)
    await populate_battle_gear(challenger_side)
    await engine.start()
    engine.ai_profile = _boss_ai_profile(boss_cfg)
    view = BattleView(
        engine, challenger_side, boss_side, is_wild=False, ai_side=boss_side, bot=bot,
        guild_id=guild_id, allow_items=allow_items, channel_id=channel_id,
        boss_name=boss_name,
        boss_user_id=boss_user_id, boss_team=boss_team, boss_format=format
    )
    embed, file = await view.render()
    return embed, file, view


class DuelObserver:
    """The one channel message of a private duel: the battle as a spectator sees it, with no menus.

    Both trainers pick their actions in DM panels; this message just follows the battle along.
    """

    def __init__(self, hub: BattleView):
        self.hub = hub
        self.message = None
        self.finished = False

    async def render(self, *, rebuild_image: bool = True):
        return await self.hub.render(rebuild_image=rebuild_image)

    async def refresh(self) -> None:
        if self.message is None or self.finished:
            return
        embed, file = await self.render()
        await self._edit(embed=embed, attachments=[file])

    async def finish(self, final: Embed) -> None:
        if self.finished:
            return
        self.finished = True
        if self.message is None:
            return
        try:
            _, file = await self.render()
            await self._edit(embed=final.copy(), attachments=[file])
        except Exception:
            log.exception("could not show the end of the duel in the channel")

    async def _edit(self, **kwargs) -> None:
        message = self.message
        try:
            await message.edit(**kwargs, view=None)
        except (NotFound, Forbidden):
            await self._repost(**kwargs)
        except HTTPException as e:
            if e.status != 401 and e.code != 50027:
                raise
            # The command's webhook token expired; the bot can still edit its own message directly.
            await self.hub.bot.get_partial_messageable(message.channel.id).get_partial_message(message.id).edit(**kwargs, view=None)

    async def _repost(self, *, embed: Embed, attachments) -> None:
        """The channel message was deleted: post a fresh one so spectators can still follow along."""
        hub = self.hub
        channel = hub.bot.get_channel(hub.channel_id) or await hub.bot.fetch_channel(hub.channel_id)
        for file in attachments:
            file.reset()
        self.message = await channel.send(embed=embed, files=attachments)


class BattleView(View):
    def __init__(
        self, engine, my_side: Side, opp_side: Side, *, is_wild: bool,
        ai_side: Side | None = None, sibling: BattleView | None = None,
        practice: bool = False, bot=None, guild_id: int | None = None,
        allow_items: bool = True, spawn: dict | None = None, channel_id: int | None = None,
        boss_name: str | None = None, boss_user_id: int | None = None,
        boss_team: list[dict] | None = None, boss_format: str = "Singles", hunt_trainer_id: int | None = None
    ):
        super().__init__(timeout=None)
        self.engine = engine
        self.lang = engine.lang
        self.child_lang = engine.lang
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
        self.boss_name = boss_name
        self.boss_user_id = boss_user_id
        self.boss_team = boss_team or []
        self.boss_format = boss_format
        self.hunt_trainer_id = hunt_trainer_id
        self.title = battle_title(is_wild=is_wild, boss_name=boss_name, lang=self.lang)
        self._message = None
        self.current_child: _ChildBattleView | None = None
        self.bag_pages: dict[int, int] = {}
        self._turn_failures = 0
        self._moving_to_dms = False
        self.panels: dict = {}
        self.observer: DuelObserver | None = None
        self._build_menu()

    @property
    def message(self):
        return self._message

    @message.setter
    def message(self, value) -> None:
        self._message = value
        if value is not None:
            self._register()

    async def render(self, *, rebuild_image: bool = True):
        return await render_battle_message(
            self.engine, self.my_side, self.opp_side, is_wild=self.is_wild,
            title=self.title, rebuild_image=rebuild_image
        )

    async def render_kwargs(self, *, rebuild_image: bool = True) -> dict:
        embed, file = await self.render(rebuild_image=rebuild_image)
        return { "embed": embed } if file is None else { "embed": embed, "attachments": [file] }

    def _trainer_name(self, trainer_id: int | None) -> str | None:
        guild = self.bot.get_guild(self.guild_id) if self.bot and self.guild_id else None
        member = guild.get_member(trainer_id) if guild and trainer_id else None
        user = member or (self.bot.get_user(trainer_id) if self.bot and trainer_id else None)
        return user.display_name if user else None

    def _waiting_line(self) -> str:
        foe = next((b for b in self.opp_side.active if b is not None and not b.fainted), None)
        if foe is not None:
            return ut(self.lang, "battle_view.waiting_on_foe", opponent=self.opponent_name(), foe=foe.name)
        return ut(self.lang, "battle_view.waiting_on", opponent=self.opponent_name())

    def opponent_name(self) -> str:
        trainer_id = self.opp_side.trainer_id
        guild = self.bot.get_guild(self.guild_id) if self.guild_id else None
        member = guild.get_member(trainer_id) if guild and trainer_id else None
        user = member or (self.bot.get_user(trainer_id) if trainer_id else None)
        return user.display_name if user else ut(self.lang, "battle_view.your_opponent")

    def _participants(self) -> set[int]:
        ids = {self.my_side.trainer_id, *(b.owner_id for b in self.my_side.roster)}
        return {i for i in ids if isinstance(i, int) and i > 0}

    def _register(self) -> None:
        ACTIVE_BATTLES.update(self._participants())
        if self.channel_id is not None:
            CHANNEL_BATTLES[self.channel_id].add(self)
        self._bump_idle()

    def _release(self) -> None:
        ACTIVE_BATTLES.difference_update(self._participants())
        if self.channel_id is not None:
            CHANNEL_BATTLES[self.channel_id].discard(self)
            if not CHANNEL_BATTLES[self.channel_id]:
                del CHANNEL_BATTLES[self.channel_id]

    def stop(self) -> None:
        self._release()
        task = self.engine.idle_task
        if self.engine.is_over and task is not None and task is not asyncio.current_task():
            task.cancel()
        super().stop()

    def _bump_idle(self) -> None:
        eng = self.engine
        eng.idle_deadline = monotonic() + (eng.idle_seconds or BATTLE_TIMEOUT_QUIET)
        if (eng.idle_task is None or eng.idle_task.done()) and not eng.is_over:
            eng.idle_task = asyncio.create_task(self._idle_watch())

    def on_channel_message(self, author_id: int, message_id: int | None = None) -> None:
        eng = self.engine
        if author_id in self._participants():
            self._bump_idle()
        if message_id is not None and eng.last_busy_message_id == message_id:
            return

        eng.last_busy_message_id = message_id
        eng.busy_messages += 1
        if eng.busy_messages >= BATTLE_BUSY_THRESHOLD and (eng.idle_seconds or BATTLE_TIMEOUT_QUIET) > BATTLE_TIMEOUT_BUSY:
            eng.idle_seconds = BATTLE_TIMEOUT_BUSY
            self._bump_idle()

    async def _idle_watch(self) -> None:
        eng = self.engine
        try:
            while not eng.is_over:
                delay = eng.idle_deadline - monotonic()
                if delay > 0:
                    await asyncio.sleep(delay)
                    continue
                await self._handle_idle()
                if not eng.is_over and eng.idle_deadline - monotonic() <= 0:
                    eng.idle_deadline = monotonic() + (eng.idle_seconds or BATTLE_TIMEOUT_QUIET)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("idle handling failed; ending the battle")
            if not eng.is_over:
                eng.conclude(None, "error")
                await self._show_battle_end(None)
                if self.sibling is not None:
                    await self.sibling._show_battle_end(None)

    def _side_owes(self, side: Side) -> bool:
        eng = self.engine
        if side is self.ai_side or not side.has_any_left():
            return False
        slots = eng._awaiting_replacement.get(id(side))
        if slots:
            return sum(1 for k in eng._pending if k[0] == id(side)) < len(slots)
        if eng._awaiting_replacement:
            return False
        return not eng._side_ready(side)

    async def _handle_idle(self) -> None:
        eng = self.engine
        if eng.is_over:
            return
        if self.is_wild:
            await self._idle_wild()
            return

        owing = [side for side in eng.sides if self._side_owes(side)]
        winner = next(s for s in eng.sides if s is not owing[0]) if len(owing) == 1 else None
        eng.conclude(winner, "timeout")
        await self._show_battle_end(None)
        if self.sibling is not None:
            await self.sibling._show_battle_end(None)

    async def _idle_wild(self) -> None:
        eng = self.engine
        if eng.is_awaiting_replacement(self.my_side):
            options = self._forced_switch_options()
            if options:
                await eng.submit_action(self.my_side, SwitchAction(user=self._vacated_battler(), replacement=options[0]))
        else:
            mine = self._my_active_battler()
            if await eng.attempt_escape(BattleContext(eng, eng.field), mine):
                eng.conclude(None, "timeout")
                await self._show_battle_end(None)
                return
            await eng.submit_action(self.my_side, PassAction(user=mine))

        await self._ai_submit_if_needed()
        if eng.ready_to_resolve:
            try:
                await self._resolve_and_settle()
            except Exception:
                log.exception("idle turn resolution failed")
                eng._pending.clear()
                return
            await self._flush_bags()
        if eng.is_over:
            await self._show_battle_end(None)
            return
        self._build_menu()
        await self._redraw()

    async def _say(self, interaction: Interaction, key: str, **fmt) -> None:
        await interaction.response.send_message(await ut_user(interaction.user.id, "battle_view." + key, **fmt), ephemeral=True)

    async def interaction_check(self, interaction: Interaction) -> bool:
        allowed = {self.my_side.trainer_id, *(b.owner_id for b in self.my_side.roster)}
        allowed.discard(None)
        if interaction.user.id not in allowed:
            await self._say(interaction, "reply.not_for_you")
            return False
        self._bump_idle()
        return True

    def _forced_switch_options(self) -> list[Battler]:
        taken = self.engine.chosen_replacements(self.my_side)
        return [b for b in self.engine.legal_switches(self.my_side) if b not in taken]

    def _build_menu(self) -> None:
        self.current_child = None
        self.clear_items()
        if self.engine.is_awaiting_replacement(self.my_side):
            options = self._forced_switch_options()
            owner_id = next((b.owner_id for b in self.my_side.active if b is not None and b.fainted), None)
            who = self._trainer_name(owner_id or self.my_side.trainer_id)
            if self.engine.is_awaiting_revival(self.my_side):
                placeholder = ut(self.lang, "battle_view.menu.revive_choose")
            else:
                placeholder = ut(self.lang, "battle_view.menu.forced_choose_who", who=who) if who else ut(self.lang, "battle_view.menu.forced_choose")
            select = Select(
                placeholder=placeholder,
                options=[_bench_option(i, b, self.lang) for i, b in enumerate(options[:25])]
                or [SelectOption(label=ut(self.lang, "battle_view.menu.no_other_pokemon"), value="__none__")]
            )
            select.callback = self._on_forced_pick
            self.add_item(select)
            if self.engine.has_pending(self.my_side) and not self._choices_done():
                undo = Button(label=ut(self.lang, "battle_view.menu.undo"), emoji="↩️", style=ButtonStyle.grey)
                undo.callback = self._on_undo
                self.add_item(undo)
            return
        if self.engine._awaiting_replacement:
            wait = Button(
                label=ut(self.lang, "battle_view.menu.waiting_replacement", opponent=self.opponent_name())[:80],
                style=ButtonStyle.grey, disabled=True
            )
            self.add_item(wait)
            return
        actor = self._menu_actor()
        recharging = [b for b in self._unchosen() if self.engine.must_recharge(b)]
        recharge_only = bool(recharging) and (actor is None and len(recharging) == len(self._unchosen())
                                              or actor is not None and self.engine.must_recharge(actor))
        if recharge_only:
            self._add_recharge_button(actor)
        else:
            fight = Button(
                label=ut(self.lang, "battle_view.menu.fight_actor", name=actor.identity.name) if actor is not None else ut(self.lang, "battle_view.menu.fight"), emoji="⚔️",
                style=ButtonStyle.danger
            )
            fight.callback = self._on_fight
            self.add_item(fight)

            if self.allow_items:
                bag = Button(label=ut(self.lang, "battle_view.menu.bag"), emoji="🎒", style=ButtonStyle.blurple)
                bag.callback = self._on_bag
                self.add_item(bag)

            switch = Button(label=ut(self.lang, "battle_view.menu.switch"), emoji="🔄", style=ButtonStyle.blurple)
            switch.callback = self._on_switch
            self.add_item(switch)

            if recharging:
                self._add_recharge_button(None)

        if self.engine.has_pending(self.my_side) and not self._choices_done():
            undo = Button(label=ut(self.lang, "battle_view.menu.undo"), emoji="↩️", style=ButtonStyle.grey)
            undo.callback = self._on_undo
            self.add_item(undo)

        if self.is_wild and recharge_only:
            return
        kind, emoji = ("run", "🏃") if self.is_wild else ("forfeit", "🏳️")
        exit_btn = Button(label=ut(self.lang, f"battle_view.menu.{kind}"), emoji=emoji, style=ButtonStyle.grey)
        exit_btn.callback = self._on_exit
        self.add_item(exit_btn)

    def _add_recharge_button(self, actor: Battler | None) -> None:
        label = ut(self.lang, "battle_view.menu.recharge_actor", name=actor.identity.name) if actor is not None else ut(self.lang, "battle_view.menu.recharge")
        button = Button(label=label[:80], emoji="💤", style=ButtonStyle.blurple)
        button.callback = self._on_recharge
        self.add_item(button)

    async def _refuse_if_recharging(self, interaction: Interaction, battler: Battler | None) -> bool:
        if battler is None or not self.engine.must_recharge(battler):
            return False
        await self._say(interaction, "reply.must_recharge", name=battler.name)
        return True

    async def _on_recharge(self, interaction: Interaction) -> None:
        actor = await self._actor_for(interaction)
        if actor is None:
            return
        if not self.engine.must_recharge(actor):
            await self._say(interaction, "reply.not_recharging", name=actor.name)
            return
        await self.submit_and_advance(interaction, self.engine.recharge_action(actor))

    async def _on_forced_pick(self, interaction: Interaction) -> None:
        val = interaction.data["values"][0]
        if val == "__none__":
            await interaction.response.defer()
            return
        uid = interaction.user.id
        options = self._forced_switch_options()
        replacement = options[int(val)] if int(val) < len(options) else None
        if replacement is None or not self._owns(replacement, uid):
            await self._say(interaction, "reply.pokemon_unavailable")
            return
        await self.submit_and_advance(interaction, SwitchAction(user=self._vacated_battler(uid), replacement=replacement))

    async def render_and_show(self, interaction: Interaction | None, *, rebuild_image: bool = True) -> None:
        if interaction is None and self.message is None:
            return
        kwargs = await self.render_kwargs(rebuild_image=rebuild_image)
        if interaction is None:
            await self.edit_own_message(**kwargs, view=self)
        else:
            await edit_message(interaction, **kwargs, view=self)

    async def _open_child(self, interaction: Interaction, view: _ChildBattleView, prompt: str) -> None:
        await interaction.response.edit_message(**await self.render_kwargs(rebuild_image=False), view=view)

    async def _on_fight(self, interaction: Interaction) -> None:
        active = await self._actor_for(interaction)
        if active is None or await self._refuse_if_recharging(interaction, active):
            return
        moves = [replace(m, type_name=await self.engine.effective_move_type(active, m.slug))
                 for m in self.engine.legal_moves(active)]
        self.child_lang = lang = self.lang
        view = MoveSelectView(self, active, moves)
        await self._open_child(interaction, view, ut(lang, "battle_view.prompt.fight", name=active.name))

    async def _on_bag(self, interaction: Interaction) -> None:
        active = await self._actor_for(interaction)
        if active is None or await self._refuse_if_recharging(interaction, active):
            return
        self.child_lang = lang = self.lang
        view = BagSelectView(self, active, interaction.user.id)
        await self._open_child(interaction, view, ut(lang, "battle_view.prompt.bag"))

    async def _on_switch(self, interaction: Interaction) -> None:
        uid = interaction.user.id
        active = await self._actor_for(interaction)
        if active is None or await self._refuse_if_recharging(interaction, active):
            return
        taken = self.engine.chosen_replacements(self.my_side)
        options = [b for b in self.engine.legal_switches(self.my_side, active) if b not in taken and self._owns(b, uid)]
        self.child_lang = lang = self.lang
        view = SwitchSelectView(self, active, options)
        await self._open_child(interaction, view, ut(lang, "battle_view.prompt.switch", name=active.name))

    def _opponent_needs_run_confirmation(self) -> bool:
        encounter = self.opp_side.wild_encounter
        return self.is_wild and encounter is not None and encounter.species.rarity in _CONFIRM_RUN_RARITIES

    async def _on_exit(self, interaction: Interaction) -> None:
        if self.is_wild and await self._refuse_if_recharging(interaction, self._my_active_battler()):
            return
        if self.is_wild:
            stuck = next((b for b in self.my_side.active if b is not None and not b.fainted and not self.engine.can_escape(b)), None)
            if stuck is not None:
                await self._say(interaction, "reply.cant_escape", name=stuck.name)
                return
        if self._opponent_needs_run_confirmation():
            kwargs = await self.render_kwargs(rebuild_image=False)
            rarity = self.opp_side.wild_encounter.species.rarity
            self.child_lang = self.lang
            warning = ut(self.lang, "battle_view.run_confirm.warning", rarity=rarity)
            kwargs["embed"].description = f"{warning}\n\n{kwargs['embed'].description}" if kwargs["embed"].description else warning
            await interaction.response.edit_message(**kwargs, view=RunConfirmView(self))
            return
        await self.run_away(interaction)

    async def run_away(self, interaction: Interaction) -> None:
        if self.is_wild:
            await self.submit_and_advance(interaction, RunAction(user=self._my_active_battler()))
            return
        living = [b for b in self.my_side.active if b is not None and not b.fainted] or [self._my_active_battler()]
        if not self.engine._awaiting_replacement:
            for b in living[1:]:
                await self.engine.submit_action(self.my_side, ForfeitAction(user=b))
        await self.submit_and_advance(interaction, ForfeitAction(user=living[0]))

    async def _on_undo(self, interaction: Interaction) -> None:
        uid = interaction.user.id
        self.engine.retract_actions(self.my_side, [b for b in self.my_side.active if b is not None and self._owns(b, uid)])
        self._build_menu()
        await self.render_and_show(interaction, rebuild_image=False)
        await self._refresh_panels({uid})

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
            await self._say(interaction, "reply.already_chosen")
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
        if push and interaction is not None:
            try:
                await edit_message(interaction, embed=battle_embed(self.engine, title=self.title, color=wild_battle_color(self.is_wild, self.opp_side)), view=None)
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
        if self.is_wild:
            actions = legacy.choose_next_actions(eng, self.ai_side, self.my_side)
        else:
            actions = await asyncio.to_thread(policy.choose_next_actions, eng, self.ai_side, self.my_side)
        for action in actions:
            await eng.submit_action(self.ai_side, action)

    async def _resolve_and_settle(self) -> None:
        eng = self.engine
        try:
            await eng.resolve_turn()
            for _ in range(8):
                if eng.is_over or self.ai_side is None or not eng.is_awaiting_replacement(self.ai_side):
                    break
                await self._ai_submit_if_needed()
                if not eng.ready_to_resolve:
                    break
                await eng.resolve_turn()
        finally:
            eng.ui_epoch += 1

    async def _refresh_panels(self, trainer_ids: set[int], *, rebuild_image: bool = False) -> None:
        for uid in trainer_ids:
            panel = self.panels.get(uid)
            if panel is not None:
                await panel.sync(rebuild_image=rebuild_image)

    async def _refresh_all_panels(self) -> None:
        views = [v for v in (self, self.sibling) if v is not None]
        await asyncio.gather(*(p.sync() for v in views for p in list(v.panels.values())))

    async def submit_and_advance(self, interaction: Interaction, action) -> None:
        if self.engine.is_awaiting_replacement(self.my_side) and not isinstance(action, SwitchAction):
            await self._say(interaction, "reply.choose_replacement")
            return
        if self.engine._awaiting_replacement and not self.engine.is_awaiting_replacement(self.my_side):
            await self._say(interaction, "reply.waiting_for_replacement", opponent=self.opponent_name())
            return
        epoch = self.engine.ui_epoch
        actor_id = interaction.user.id
        if isinstance(action, ForfeitAction):
            self.engine.forfeited_by = interaction.user
        if not interaction.response.is_done():
            await interaction.response.defer()
        if not await self._advance(interaction, action, actor_id, epoch) and not self.engine.is_over:
            await interaction.followup.send(await ut_user(actor_id, "battle_view.reply.menu_expired"), ephemeral=True)

    async def _advance(self, interaction: Interaction | None, action, actor_id: int, epoch: int) -> bool:
        """Queue an action and resolve the turn if it was the last one. False if the turn moved on first."""
        async with self.engine.ui_lock:
            if self.engine.is_over or epoch != self.engine.ui_epoch:
                return False
            await self._apply_action(interaction, action, actor_id)
            return True

    async def _apply_action(self, interaction: Interaction | None, action, actor_id: int) -> None:
        await self.engine.submit_action(self.my_side, action)
        await self._ai_submit_if_needed()
        if self.engine.ready_to_resolve:
            self.engine.on_throw = lambda pause, push=True: self._throw_frame(interaction, pause, push)
            try:
                await self._resolve_and_settle()
            except Exception:
                log.exception("turn resolution failed")
                await self._abort_turn(interaction)
                return
            finally:
                self.engine.on_throw = None
            self._turn_failures = 0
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
                try:
                    await self.sibling._redraw()
                except Exception:
                    log.exception("could not refresh the sibling battle message")
            await self._refresh_observer()
            await self._refresh_all_panels()
        elif self.sibling is not None and self._choices_done():
            self.clear_items()
            if interaction is not None or self.message is not None:
                kwargs = await self.render_kwargs(rebuild_image=False)
                embed = kwargs["embed"]
                waiting = self._waiting_line()
                embed.description = f"{waiting}\n\n{embed.description}" if embed.description else waiting
                if interaction is None:
                    await self.edit_own_message(**kwargs, view=self)
                else:
                    await edit_message(interaction, **kwargs, view=self)
            await self._refresh_panels({actor_id})
        else:
            self._build_menu()
            await self.render_and_show(interaction, rebuild_image=False)
            await self._refresh_panels({actor_id})

    async def edit_own_message_final(self, **kwargs) -> None:
        message = self.message
        try:
            await message.edit(**kwargs)
        except HTTPException as e:
            if e.status != 401 and e.code != 50027:
                raise
            await self.bot.get_partial_messageable(message.channel.id).get_partial_message(message.id).edit(**kwargs)

    async def edit_own_message(self, **kwargs) -> None:
        message = self.message
        if message is None:
            return
        try:
            try:
                await message.edit(**kwargs)
            except NotFound:
                raise
            except HTTPException as e:
                if e.status != 401 and e.code != 50027:
                    raise
                channel = self.bot.get_partial_messageable(message.channel.id)
                await channel.get_partial_message(message.id).edit(**kwargs)
        except (NotFound, Forbidden):
            await self.move_to_dms()

    async def _abort_turn(self, interaction: Interaction) -> None:
        self._turn_failures += 1
        self.engine._pending.clear()
        if self._turn_failures >= MAX_TURN_FAILURES:
            self.engine.conclude(None, "error")
            await self._show_battle_end(interaction)
            if self.sibling is not None:
                await self.sibling._show_battle_end(None)
            return
        for view in (self, self.sibling):
            if view is not None:
                view._build_menu()
        await self.recover(interaction, ut(self.lang, "battle_view.error.turn_reset"))
        if self.sibling is not None:
            await self.sibling.recover(None)
        await self._refresh_all_panels()

    async def _refresh_observer(self) -> None:
        if self.observer is None:
            return
        try:
            await self.observer.refresh()
        except Exception:
            log.exception("could not refresh the duel's channel message")

    async def _redraw(self) -> None:
        if self.message is None:
            return
        await self.edit_own_message(**await self.render_kwargs(), view=self)

    async def on_error(self, interaction: Interaction, error: Exception, item) -> None:
        log.error("battle view error (item=%r)", item, exc_info=error)
        await self.recover(interaction, ut(self.lang, "battle_view.error.action_failed"))

    async def recover(self, interaction: Interaction | None, note: str | None = None) -> None:
        if self.engine.is_over:
            return
        try:
            self._build_menu()
            kwargs = await self.render_kwargs(rebuild_image=False)
            if note and kwargs["embed"].description:
                kwargs["embed"].description = f"{note}\n\n{kwargs['embed'].description}"
            elif note:
                kwargs["embed"].description = note
            if interaction is None:
                await self.edit_own_message(**kwargs, view=self)
            else:
                await edit_message(interaction, **kwargs, view=self)
        except (NotFound, Forbidden):
            await self.move_to_dms()
        except Exception:
            log.exception("could not restore the battle menu")

    async def restore_after_child_timeout(self, child: _ChildBattleView) -> None:
        if self.current_child is not child or self.engine.is_over or self.message is None:
            return
        await self.recover(None)

    async def _dm_target(self):
        user_id = self.my_side.trainer_id if isinstance(self.my_side.trainer_id, int) else next(iter(self._participants()), None)
        if user_id is None or self.bot is None:
            return None
        return self.bot.get_user(user_id) or await self.bot.fetch_user(user_id)

    async def move_to_dms(self) -> bool:
        if self.engine.is_over or self._moving_to_dms:
            return False
        self._moving_to_dms = True
        try:
            if self.sibling is not None and self.guild_id and self.bot is not None:
                from .dm_panel import convert_to_private
                await convert_to_private(self)
                return True
            user = await self._dm_target()
            self._build_menu()
            embed, file = await self.render()
            notes = [ut(self.lang, "battle_view.notes.battle_message_deleted")]
            if len(self._participants()) > 1:
                notes.append(ut(self.lang, "battle_view.notes.only_starter_in_dms"))
            embed.description = "\n".join([*notes, *([embed.description] if embed.description else [])])
            self.message = await user.send(embed=embed, file=file, view=self)
            return True
        except Exception:
            log.exception("could not move the battle to DMs; ending it")
            self.engine.conclude(None, "error")
            await self._show_battle_end(None)
            return False
        finally:
            self._moving_to_dms = False

    def _side_mentions(self, side: Side) -> str:
        ids = [side.trainer_id, *(b.owner_id for b in side.roster)]
        seen = [i for n, i in enumerate(ids) if isinstance(i, int) and i > 0 and i not in ids[:n]]
        return " & ".join(f"<@{i}>" for i in seen) or ut(self.lang, "battle_view.someone")

    async def _show_battle_end(self, interaction: Interaction | None) -> None:
        eng = self.engine
        winner, conclusion = eng.winner, eng.conclusion
        caught = conclusion == "caught"
        bot = self.bot or (interaction.client if interaction is not None else None)

        if not self.practice:
            await persist_battle_result(self.my_side, self.opp_side)
            await self._flush_bags()
            try:
                if caught:
                    eng.end_reward_lines = await finalize_catch(
                        bot, eng, self.my_side, guild_id=self.guild_id, spawn=self.spawn, channel_id=self.channel_id)
                elif self.is_wild and winner is self.my_side and conclusion is None:
                    wild = next((b for b in self.opp_side.active if b is not None), None) or self.opp_side.roster[0]
                    species = get_species_repo().get(wild.identity.species_id)
                    if species and self.my_side.trainer_id is not None:
                        eng.end_reward_lines = await award_wild_defeat_rewards(
                            bot, eng, self.my_side, wild, species,
                            shiny=bool(getattr(self.opp_side.wild_encounter, "shiny", False)),
                            hunt_trainer_id=self.hunt_trainer_id
                        )
                    if self.spawn is not None:
                        await update_wild_spawn_embed(self.channel_id, self.spawn.get("message_id"), self.spawn, "pokemon.ui.battle_view.end.slain")
                elif self.boss_user_id is not None and winner is not None and not getattr(eng, "_boss_rewards_done", False):
                    eng._boss_rewards_done = True
                    eng.end_reward_lines = await self._boss_rewards(bot, won=winner is self.my_side)
                elif (not self.is_wild and self.ai_side is None and winner is not None
                      and not getattr(eng, "_duel_rewards_done", False)):
                    eng._duel_rewards_done = True
                    loser_side = next(s for s in eng.sides if s is not winner)
                    if loser_side.trainer_id is not None:
                        eng.end_reward_lines = await award_duel_win_rewards(bot, eng, winner, loser_side.trainer_id)
                        await repository.record_duel_win(winner.trainer_id)
                        await repository.record_duel_loss(loser_side.trainer_id)
            except Exception:
                logging.getLogger(__name__).exception("battle-end rewards/catch failed")
                if caught:
                    eng.end_reward_lines = [ut(self.lang, "battle_view.end.catch_save_failed")]

            if self.spawn is not None and not caught and not self.spawn.get("claimed"):
                self.spawn["in_battle"] = False

            if self.bot is not None and self.guild_id is not None and self.my_side.trainer_id is not None:
                try:
                    await repository.sync_achievement_progress(self.bot, self.guild_id, self.my_side.trainer_id)
                except Exception:
                    pass

        reward_lines = list(getattr(eng, "end_reward_lines", []))
        embed, file = await self.render()
        log_text = embed.description or ""
        prefix = f"{log_text}\n\n" if log_text else ""
        forfeiter = None
        if conclusion == "forfeit":
            forfeiter = eng.forfeited_by or (interaction.user if interaction is not None else None)

        if conclusion == "error" and winner is None:
            embed.description = f"{prefix}{ut(self.lang, 'battle_view.end.error')}"
        elif self.is_wild:
            if caught or winner is self.my_side:
                embed.description = "\n".join(x for x in (log_text, *reward_lines) if x)
            elif conclusion == "forfeit":
                embed.description = log_text
            elif conclusion == "timeout":
                embed.description = f"{log_text}\n\n{ut(self.lang, 'battle_view.end.wild_timeout')}"
            else:
                embed.description = f"{log_text}\n\n{ut(self.lang, 'battle_view.end.wild_lost')}"
        elif winner is None:
            embed.description = f"{prefix}{ut(self.lang, 'battle_view.end.draw')}"
        elif self.boss_name and winner is not self.my_side:
            embed.color = _BOSS_WIN_COLOR
            if forfeiter is not None:
                suffix = i18n.sentence_separator(self.lang) + ut(self.lang, "battle_view.end.forfeited", name=forfeiter.display_name)
            elif conclusion == "timeout":
                suffix = i18n.sentence_separator(self.lang) + ut(self.lang, "battle_view.end.ran_out_of_time")
            else:
                suffix = ""
            text = prefix + ut(self.lang, "battle_view.end.boss_won", boss=self.boss_name, trainers=self._side_mentions(self.my_side), suffix=suffix)
            embed.description = "\n".join(x for x in (text, *reward_lines) if x)
        else:
            embed.color = _WIN_COLOR
            winners = self._side_mentions(winner)
            if self.boss_name:
                text = prefix + ut(self.lang, "battle_view.end.boss_beaten", winners=winners, boss=self.boss_name)
            else:
                if forfeiter is not None:
                    suffix = i18n.sentence_separator(self.lang) + ut(self.lang, "battle_view.end.forfeited", name=forfeiter.mention)
                elif conclusion == "timeout":
                    suffix = i18n.sentence_separator(self.lang) + ut(self.lang, "battle_view.end.side_ran_out_of_time", side=self._side_mentions(next(x for x in eng.sides if x is not winner)))
                else:
                    suffix = ""
                text = prefix + ut(self.lang, "battle_view.end.winner", winners=winners, suffix=suffix)
            embed.description = "\n".join(x for x in (text, *reward_lines) if x)

        self.clear_items()
        try:
            try:
                if interaction is not None:
                    await edit_message(interaction, embed=embed, attachments=[file], view=None)
                elif self.message is not None:
                    await self.edit_own_message_final(embed=embed, attachments=[file], view=None)
            except (NotFound, Forbidden):
                file.reset()
                user = await self._dm_target()
                await user.send(embed=embed, file=file)
        except Exception:
            log.exception("could not show the end of the battle")
        finally:
            if self.observer is not None:
                await self.observer.finish(embed)
            for panel in list(self.panels.values()):
                await panel.finish(embed)
            self.stop()

    async def _boss_rewards(self, bot, *, won: bool) -> list[str]:
        eng = self.engine
        lines = await award_trainer_battle_xp(bot, eng)
        challengers: list[int] = []
        for uid in (self.my_side.trainer_id, *(b.owner_id for b in self.my_side.roster)):
            if isinstance(uid, int) and uid > 0 and uid not in challengers:
                challengers.append(uid)

        summary = summarize_battle(
            eng, self.my_side, self.opp_side, outcome="win" if won else "loss", challenger_ids=challengers,
            format=self.boss_format
        )
        lines += await run_boss_rewards(
            bot, boss_user_id=self.boss_user_id, boss_name=self.boss_name or ut(self.lang, "battle_view.the_boss"), summary=summary,
            boss_team=self.boss_team, channel_id=self.channel_id
        )
        return lines


def _bench_option(i: int, b: Battler, lang: str) -> SelectOption:
    v = b.vitals
    desc = ut(lang, "battle_view.bench.fainted") if v.hp <= 0 else ut(lang, "battle_view.bench.hp_level", hp=v.hp, max_hp=v.max_hp, sep=_SEP, level=b.identity.level)
    return SelectOption(label=b.identity.name[:25], value=str(i), emoji=_emoji_for(b), description=desc[:100])


def _back_button(lang: str) -> Button:
    return Button(label=ut(lang, "battle_view.button.back"), style=ButtonStyle.grey, emoji="↩️")


class _ChildBattleView(View):
    def __init__(self, parent: BattleView, timeout: float = 180):
        super().__init__(timeout=timeout)
        self.parent = parent
        self.lang = parent.child_lang
        self.epoch = parent.engine.ui_epoch
        previous = parent.current_child
        if previous is not None and previous is not self:
            previous.stop()
        parent.current_child = self

    async def interaction_check(self, interaction: Interaction) -> bool:
        if self.epoch != self.parent.engine.ui_epoch:
            await self.parent._say(interaction, "reply.menu_expired")
            return False
        allowed = await self.parent.interaction_check(interaction)
        if allowed:
            self.parent._bump_idle()
        return allowed

    async def on_error(self, interaction: Interaction, error: Exception, item) -> None:
        await self.parent.on_error(interaction, error, item)

    def _add_back(self) -> None:
        back = _back_button(self.lang)
        back.callback = self._on_back
        self.add_item(back)

    async def _on_back(self, interaction: Interaction) -> None:
        self.parent._build_menu()
        await self.parent.render_and_show(interaction, rebuild_image=False)

    async def on_timeout(self) -> None:
        await self.parent.restore_after_child_timeout(self)


class RunConfirmView(_ChildBattleView):
    def __init__(self, parent: BattleView, timeout: float = 60):
        super().__init__(parent, timeout=timeout)
        run = Button(label=ut(self.lang, "battle_view.run_confirm.yes"), emoji="🏃", style=ButtonStyle.danger)
        run.callback = self._on_confirm
        self.add_item(run)
        stay = Button(label=ut(self.lang, "battle_view.run_confirm.no"), emoji="⚔️", style=ButtonStyle.green)
        stay.callback = self._on_back
        self.add_item(stay)

    async def _on_confirm(self, interaction: Interaction) -> None:
        await self.parent.run_away(interaction)


_GIMMICKS = {
    "z": ("battle_view.gimmick.z", PartialEmoji(name="z_ring", id=1585094386352656515)),
    "dynamax": ("battle_view.gimmick.dynamax", PartialEmoji(name="dynamax_band", id=1582295785507397783)),
    "tera": ("battle_view.gimmick.tera", PartialEmoji(name="tera_orb", id=1585094382166736926))
}


class MoveSelectView(_ChildBattleView):
    def __init__(self, parent: BattleView, user: Battler, moves: list, timeout: float = 180):
        super().__init__(parent, timeout=timeout)
        self.user = user
        self.moves = moves
        self.mega_status = parent.engine.mega_status(user)
        self.mega_pending = False
        self.gimmick_status = { k: gimmick_status(parent.engine, user, k) for k in _GIMMICKS }
        self.gimmick_pending: str | None = None
        self._build()

    def _action(self, slug: str, targets: tuple = ()) -> MoveAction:
        return MoveAction(user=self.user, move_slug=slug, targets=targets, mega=self.mega_pending, gimmick=self.gimmick_pending)

    def _add_gimmick_buttons(self) -> None:
        for kind, (label_key, emoji) in _GIMMICKS.items():
            label = ut(self.lang, label_key)
            state = self.gimmick_status.get(kind)
            if state is None:
                continue
            if self.gimmick_pending == kind:
                btn = Button(label=ut(self.lang, "battle_view.gimmick.pending", label=label), emoji=emoji, style=ButtonStyle.green)
            elif state == "ready":
                btn = Button(label=label, emoji=emoji, style=ButtonStyle.blurple)
            else:
                btn = Button(label=ut(self.lang, "battle_view.gimmick.used", label=label), emoji=emoji, style=ButtonStyle.grey, disabled=True)
            btn.callback = self._make_gimmick_callback(kind)
            self.add_item(btn)

    def _make_gimmick_callback(self, kind: str):
        async def callback(interaction: Interaction) -> None:
            self.gimmick_pending = None if self.gimmick_pending == kind else kind
            self._build()
            await interaction.response.edit_message(view=self)
        return callback

    def _powered(self, m) -> tuple[str, str, str] | None:
        engine = self.parent.engine
        if self.user.dynamax_turns or self.gimmick_pending == "dynamax":
            slug, name, type_name, _cat, power, _fx, _gmax = max_move_info(engine, m.slug, self.user)
            return name, type_name, str(power or "—")
        if self.gimmick_pending == "z":
            option = z_option(engine, self.user, m.slug)
            if option is not None:
                return option.name, option.type_name, str(option.power or "—")
        return None

    def _add_mega_button(self) -> None:
        if self.mega_status is None:
            return
        state, _form = self.mega_status
        stone = MEGA_STONES.get(self.user.identity.held_item or "")
        if self.mega_pending:
            btn = Button(label=ut(self.lang, "battle_view.mega.evolving"), emoji=MEGA_BADGE, style=ButtonStyle.green, disabled=True)
        elif state == "ready":
            btn = Button(label=ut(self.lang, "battle_view.mega.evolve"), emoji=MEGA_BADGE, style=ButtonStyle.blurple)
        else:
            btn = Button(label=ut(self.lang, "battle_view.mega.used"), emoji=MEGA_BADGE, style=ButtonStyle.grey, disabled=True)
        btn.callback = self._on_mega
        self.add_item(btn)

    async def _on_mega(self, interaction: Interaction) -> None:
        self.mega_pending = True
        self._build()
        await interaction.response.edit_message(view=self)

    def _option(self, m, *, prefix: str = "", description: str | None = None, emoji=...) -> SelectOption:
        power = self.parent.engine.moves.spec(m.slug).base_power or "—"
        name, type_name = m.display_name, m.type_name
        powered = self._powered(m)
        if powered is not None:
            (name, type_name, power), prefix = powered, prefix # + emoji here?
        description = description or _SEP.join(
            (type_name, ut(self.lang, f"battle_view.move.category.{m.category.value}"), ut(self.lang, "battle_view.move.power", power=power),
             ut(self.lang, "battle_view.move.pp", current=m.pp_current, max=m.pp_max))
        )
        kwargs = { "emoji": TYPE_EMOJI.get(type_name, TYPE_EMOJI["Normal"]) } if emoji is ... else ({ "emoji": emoji } if emoji else {})
        return SelectOption(label=f"{prefix}{name}"[:25], value=m.slug, description=description[:100], **kwargs)

    def _fallback_option(self) -> SelectOption:
        return SelectOption(label=ut(self.lang, "battle_view.move.struggle"), value="struggle", description=ut(self.lang, "battle_view.move.no_pp"), emoji=TYPE_EMOJI["Typeless"])

    def _build(self) -> None:
        self.clear_items()
        usable = [m for m in self.moves if not m.disabled]
        reasons = {m.disabled_reason for m in self.moves if m.disabled}
        placeholder = ut(self.lang, "battle_view.move.choose")
        if len(usable) == 1 and "Choice-locked" in reasons:
            m = usable[0]
            item = self.user.identity.held_item or ut(self.lang, "battle_view.move.its_item")
            options = [self._option(
                m, prefix="🔒 ",
                description=ut(self.lang, "battle_view.move.locked_by", item=item) + _SEP + ut(self.lang, "battle_view.move.pp", current=m.pp_current, max=m.pp_max)
            )]
            placeholder = ut(self.lang, "battle_view.move.locked", move=m.display_name)
        elif len(usable) == 1 and "Encored" in reasons:
            m = usable[0]
            enc = self.user.get(Encore)
            options = [self._option(
                m, prefix="🎭 ", emoji=None,
                description=ut(self.lang, "battle_view.move.encore_turns", turns=enc.turns_remaining if enc else '?')
            )]
            placeholder = ut(self.lang, "battle_view.move.encore", move=m.display_name)
        else:
            if self.user.has(Torment) and len(usable) > 1:
                usable = [m for m in usable if m.slug != self.user.last_move_slug] or usable
            if self.gimmick_pending == "z":
                pool = usable + [m for m in self.moves if m.disabled_reason in Z_IGNORED_REASONS] if usable else usable
                usable = [m for m in pool if z_option(self.parent.engine, self.user, m.slug) is not None] or usable
            options = [self._option(m) for m in usable] or [self._fallback_option()]
        select = Select(placeholder=placeholder, options=options[:25])
        select.callback = self._on_pick
        self.add_item(select)
        self._add_mega_button()
        self._add_gimmick_buttons()
        self._add_back()

    def _z_ignores_disable(self, m) -> bool:
        return (self.gimmick_pending == "z" and m.disabled_reason in Z_IGNORED_REASONS
                and any(not other.disabled for other in self.moves)
                and z_option(self.parent.engine, self.user, m.slug) is not None)

    async def _on_pick(self, interaction: Interaction) -> None:
        slug = interaction.data["values"][0]
        parent = self.parent
        if slug == "struggle":
            await parent.submit_and_advance(interaction, self._action("struggle"))
            return
        chosen = next((m for m in self.moves if m.slug == slug), None)
        if chosen is None or (chosen.disabled and not self._z_ignores_disable(chosen)):
            await interaction.response.defer()
            return
        if chosen.needs_target_prompt:
            targets = target_choices(parent.engine.moves.spec(chosen.slug).target, self.user, parent.my_side, parent.opp_side)
            if len(targets) > 1:
                await interaction.response.edit_message(
                    **await parent.render_kwargs(rebuild_image=False),
                    view=TargetSelectView(parent, self.user, chosen.slug, targets, mega=self.mega_pending, gimmick=self.gimmick_pending))
                return
            await parent.submit_and_advance(interaction, self._action(chosen.slug, tuple(targets)))
            return
        await parent.submit_and_advance(interaction, self._action(chosen.slug))


class TargetSelectView(_ChildBattleView):
    def __init__(self, parent: BattleView, user: Battler, move_slug: str, targets: list[Battler], timeout: float = 180,
                 mega: bool = False, gimmick: str | None = None):
        super().__init__(parent, timeout=timeout)
        self.user, self.move_slug, self.targets, self.mega, self.gimmick = user, move_slug, targets, mega, gimmick
        select = Select(
            placeholder=ut(self.lang, "battle_view.target.choose"),
            options=[SelectOption(label=t.identity.name[:25], emoji=_emoji_for(t), value=str(i)) for i, t in enumerate(targets[:25])]
        )
        select.callback = self._on_pick
        self.add_item(select)
        self._add_back()

    async def _on_pick(self, interaction: Interaction) -> None:
        target = self.targets[int(interaction.data["values"][0])]
        await self.parent.submit_and_advance(interaction, MoveAction(user=self.user, move_slug=self.move_slug, targets=(target,), mega=self.mega, gimmick=self.gimmick))


class SwitchSelectView(_ChildBattleView):
    def __init__(self, parent: BattleView, user: Battler, options: list[Battler], timeout: float = 180):
        super().__init__(parent, timeout=timeout)
        self.user = user
        self.options = options
        select = Select(
            placeholder=ut(self.lang, "battle_view.switch.to"),
            options=[_bench_option(i, b, self.lang) for i, b in enumerate(options[:25])]
            or [SelectOption(label=ut(self.lang, "battle_view.menu.no_other_pokemon"), value="__none__")]
        )
        select.callback = self._on_pick
        self.add_item(select)
        self._add_back()

    async def _on_pick(self, interaction: Interaction) -> None:
        idx = interaction.data["values"][0]
        if idx == "__none__":
            await interaction.response.defer()
            return
        await self.parent.submit_and_advance(
            interaction, SwitchAction(user=self.user, replacement=self.options[int(idx)]))


def _queued_items(parent: BattleView, uid: int) -> list:
    return [a for (sid, _), a in parent.engine._pending.items()
            if sid == id(parent.my_side) and isinstance(a, ItemAction) and a.trainer_id == uid]


def _my_bag(parent: BattleView, uid: int) -> dict[str, int]:
    bag = dict(parent.my_side.bags.get(uid, {}))
    for a in _queued_items(parent, uid):
        bag[a.item_name] = bag.get(a.item_name, 0) - 1
    return bag


class BagSelectView(_ChildBattleView):
    PAGE_SIZE = 25

    def __init__(self, parent: BattleView, user: Battler, uid: int, timeout: float = 180):
        super().__init__(parent, timeout=timeout)
        self.user, self.uid = user, uid
        bag = _my_bag(parent, uid)
        self.options: list[SelectOption] = []
        for name in (*BATTLE_ITEMS, *POKEBALL_DATA):
            qty = bag.get(name, 0)
            item = resolve_bag_item(name) if qty > 0 else None
            if item is None:
                continue
            emoji = POKEBALL_EMOJI.get(name, "🔴") if name in POKEBALL_DATA else item.data.get("emoji", "🎒")
            self.options.append(SelectOption(label=name[:25], value=name, emoji=emoji, description=f"{item_desc(item.data, self.lang)} ×{qty}"[:100]))
        self.pages = max(1, -(-len(self.options) // self.PAGE_SIZE))
        self.page = self._remembered_page()
        self._build()

    def _remembered_page(self) -> int:
        page = min(max(self.parent.bag_pages.get(self.uid, 0), 0), self.pages - 1)
        self.parent.bag_pages[self.uid] = page
        return page

    def _build(self) -> None:
        self.clear_items()
        shown = self.options[self.page * self.PAGE_SIZE:(self.page + 1) * self.PAGE_SIZE]
        placeholder = ut(self.lang, "battle_view.bag.use_item")
        if self.pages > 1:
            placeholder = f"{placeholder} ({ut(self.lang, 'battle_view.bag.page', page=self.page + 1, pages=self.pages)})"
        select = Select(placeholder=placeholder[:150], options=shown or [SelectOption(label=ut(self.lang, "battle_view.bag.none"), value="__none__")])
        select.callback = self._on_pick
        self.add_item(select)
        if self.pages > 1:
            prev_btn = Button(emoji="◀️", style=ButtonStyle.grey, disabled=self.page == 0)
            prev_btn.callback = self._on_prev
            self.add_item(prev_btn)
            self.add_item(Button(label=ut(self.lang, "battle_view.bag.page", page=self.page + 1, pages=self.pages), style=ButtonStyle.grey, disabled=True))
            next_btn = Button(emoji="▶️", style=ButtonStyle.grey, disabled=self.page >= self.pages - 1)
            next_btn.callback = self._on_next
            self.add_item(next_btn)
        self._add_back()

    async def _turn_page(self, interaction: Interaction, delta: int) -> None:
        self.page = min(max(self.page + delta, 0), self.pages - 1)
        self.parent.bag_pages[self.uid] = self.page
        self._build()
        await interaction.response.edit_message(view=self)

    async def _on_prev(self, interaction: Interaction) -> None:
        await self._turn_page(interaction, -1)

    async def _on_next(self, interaction: Interaction) -> None:
        await self._turn_page(interaction, 1)

    async def _on_pick(self, interaction: Interaction) -> None:
        name = interaction.data["values"][0]
        item = resolve_bag_item(name) if name != "__none__" else None
        if item is None:
            await interaction.response.defer()
            return
        if item.target_kind == "none":
            await self.parent.submit_and_advance(
                interaction, ItemAction(user=self.user, item_name=name, trainer_id=self.uid))
            return
        view = ItemTargetSelectView(self.parent, self.user, item, self.uid)
        await interaction.response.edit_message(**await self.parent.render_kwargs(rebuild_image=False), view=view)


class ItemTargetSelectView(_ChildBattleView):
    def __init__(self, parent: BattleView, user: Battler, item, uid: int, timeout: float = 180):
        super().__init__(parent, timeout=timeout)
        self.user, self.item, self.uid = user, item, uid
        side = parent.my_side
        queued = {id(a.target) for a in _queued_items(parent, uid) if a.item_name == item.name}
        self.candidates = [
            b for b in side.roster
            if (b.owner_id if b.owner_id is not None else side.trainer_id) == uid and id(b) not in queued
            and item.blocked_reason(parent.engine, side, b) is None
        ][:25]
        options = [
            SelectOption(
                label=b.identity.name[:25], emoji=_emoji_for(b), value=str(i),
                description=(ut(self.lang, "battle_view.item_target.fainted") if b.fainted else ut(self.lang, "battle_view.item_target.hp", hp=b.vitals.hp, max_hp=b.vitals.max_hp))[:100]
            ) for i, b in enumerate(self.candidates)
        ]
        select = Select(
            placeholder=ut(self.lang, "battle_view.item_target.use_on", item=item.name),
            options=options or [SelectOption(label=ut(self.lang, "battle_view.item_target.nothing"), value="__none__")]
        )
        select.callback = self._on_pick
        self.add_item(select)
        back = _back_button(self.lang)
        back.callback = self._on_back
        self.add_item(back)

    async def _on_pick(self, interaction: Interaction) -> None:
        val = interaction.data["values"][0]
        if val == "__none__":
            await interaction.response.defer()
            return
        target = self.candidates[int(val)]
        if getattr(self.item, "needs_move_choice", False):
            view = ItemMoveSelectView(self.parent, self.user, self.item, self.uid, target)
            await interaction.response.edit_message(**await self.parent.render_kwargs(rebuild_image=False), view=view)
            return
        await self.parent.submit_and_advance(
            interaction, ItemAction(user=self.user, item_name=self.item.name, target=target, trainer_id=self.uid))

    async def _on_back(self, interaction: Interaction) -> None:
        view = BagSelectView(self.parent, self.user, self.uid)
        await interaction.response.edit_message(**await self.parent.render_kwargs(rebuild_image=False), view=view)


class ItemMoveSelectView(_ChildBattleView):
    def __init__(self, parent: BattleView, user: Battler, item, uid: int, target: Battler, timeout: float = 180):
        super().__init__(parent, timeout=timeout)
        self.user, self.item, self.uid, self.target = user, item, uid, target
        restore = item.data["pp"]
        self.slots = [s for s in target.moves.slots if s.pp < s.max_pp][:25]
        options = [
            SelectOption(
                label=parent.engine.moves.spec(s.move_slug).display_name[:100], value=str(i),
                description=f"PP {s.pp}/{s.max_pp} → {min(s.max_pp, s.pp + restore)}/{s.max_pp}"
            ) for i, s in enumerate(self.slots)
        ]
        select = Select(
            placeholder=ut(self.lang, "battle_view.restore_pp_placeholder", pokemon=target.identity.name[:40])[:150],
            options=options or [SelectOption(label=ut(self.lang, "battle_view.all_moves_full_pp")[:100], value="__none__")]
        )
        select.callback = self._on_pick
        self.add_item(select)
        self._add_back()

    async def _on_pick(self, interaction: Interaction) -> None:
        val = interaction.data["values"][0]
        if val == "__none__":
            await interaction.response.defer()
            return
        slot = self.slots[int(val)]
        await self.parent.submit_and_advance(
            interaction, ItemAction(user=self.user, item_name=self.item.name, target=self.target, trainer_id=self.uid, move_slug=slot.move_slug))

    async def _on_back(self, interaction: Interaction) -> None:
        view = ItemTargetSelectView(self.parent, self.user, self.item, self.uid)
        await interaction.response.edit_message(**await self.parent.render_kwargs(rebuild_image=False), view=view)
