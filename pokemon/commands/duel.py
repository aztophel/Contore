from __future__ import annotations

from json import dumps, loads
from math import inf

from discord import AllowedMentions, ButtonStyle, Interaction, User
from discord.app_commands import allowed_contexts, choices, describe
from discord.ui import Button, View

from core import i18n
from core.choices import ChoiceSet
from core.i18n import DEFAULT_LANGUAGE
from core.text import cmd_mention

from pokemon.commands import repository
from pokemon.commands.boss import get_boss_team, is_boss, server_generation, start_boss_battle
from pokemon.commands.groups import pokemon_group
from pokemon.commands.stats import pokemon_max_hp
from pokemon.commands.team import get_battle_team
from pokemon.dex.items_repo import BATTLE_ITEMS
from pokemon.dex.species import get_default_repository as get_species_repo
from pokemon.ui.battle_registry import ACTIVE_BATTLES
from pokemon.ui.battle_view import start_pvp_encounter
from pokemon.ui.dm_panel import start_private_encounter


def normalize_pokemon_for_practice(
    p: dict, *, set_level: bool, restore_condition: bool, generation: int | None = None
) -> dict:
    q = dict(p)
    if set_level:
        q["level"] = 50
    if restore_condition:
        q["current_hp"] = None
        q["fainted_at"] = None
        q["hurt_at"] = None
        q["status_cond"] = None
        q["pp_reset_at"] = None
        moves = loads(q.get("moves") or "[]")
        for mv in moves:
            mv["pp"] = mv.get("max_pp", mv.get("pp", 0))
        q["moves"] = dumps(moves)
    elif set_level and q.get("current_hp") is not None and not q.get("fainted_at"):
        species = get_species_repo().get(q["species_id"])
        if species:
            old_max = pokemon_max_hp(p, species, generation)
            new_max = pokemon_max_hp(q, species, generation)
            pct = (p["current_hp"] / old_max) if old_max > 0 else 1.0
            q["current_hp"] = max(1, min(new_max, round(new_max * pct)))
    return q


def find_cheapest_heal_plan(deficit: int, item_qties: dict[str, int]) -> tuple[float, list]:
    if deficit <= 0:
        return 0, []

    heal_items = [
        name for name, data in BATTLE_ITEMS.items()
        if data.get("type") in {"heal", "full"} and item_qties.get(name, 0) > 0
    ]
    if not heal_items:
        return inf, []

    chunks: list[tuple[str, int, int, int]] = []
    for name in heal_items:
        data = BATTLE_ITEMS[name]
        heal = data.get("heal_amount", 20)
        cost = data.get("price", 100)
        chunks.append((name, heal, cost, item_qties.get(name, 0)))

    chunks.sort(key=lambda c: c[2] / max(1, c[1]))
    remaining = deficit
    plan: list[tuple[str, int]] = []
    total_cost = 0
    for name, heal, cost, qty in chunks:
        if remaining <= 0:
            break
        needed = min(qty, -(-remaining // heal))
        if needed <= 0:
            continue
        plan.append((name, needed))
        total_cost += needed * cost
        remaining -= needed * heal
    if remaining > 0:
        return inf, []
    return total_cost, plan


def _t(lang: str, key: str, /, **fmt) -> str:
    return i18n.tr(lang, f"pokemon.commands.duel.{key}", **fmt)


class DuelOfferView(View):
    def __init__(self, challenger_id: int, required: list[int],
                 accept_label: str | None = None, decline_label: str | None = None, lang: str = DEFAULT_LANGUAGE):
        super().__init__(timeout=120)
        self.lang = lang
        self.challenger_id = challenger_id
        self.required = set(required)
        self.accepted: set[int] = set()
        self.declined = False
        self.cancelled = False

        accept_btn = Button(label=accept_label or _t(lang, "offer.accept"), style=ButtonStyle.success, emoji="✅")
        decline_btn = Button(label=decline_label or _t(lang, "offer.decline"), style=ButtonStyle.danger, emoji="❌")
        cancel_btn = Button(label=_t(lang, "offer.cancel"), style=ButtonStyle.gray, emoji="🚫")
        accept_btn.callback = self._on_accept
        decline_btn.callback = self._on_decline
        cancel_btn.callback = self._on_cancel
        self.add_item(accept_btn)
        self.add_item(decline_btn)
        self.add_item(cancel_btn)

    async def _on_accept(self, ctx: Interaction):
        if ctx.user.id not in self.required:
            await ctx.response.send_message(await i18n.t(ctx.user.id, "pokemon.commands.duel.offer_not_for_you"), ephemeral=True)
            return
        self.accepted.add(ctx.user.id)
        if self.accepted >= self.required:
            for item in self.children:
                item.disabled = True
            await ctx.response.edit_message(content=_t(self.lang, "offer.accepted"), view=self)
            self.stop()
        else:
            await ctx.response.send_message(await i18n.t(ctx.user.id, "pokemon.commands.duel.offer_accepted_waiting"), ephemeral=True)

    async def _on_decline(self, ctx: Interaction):
        if ctx.user.id not in self.required:
            await ctx.response.send_message(await i18n.t(ctx.user.id, "pokemon.commands.duel.offer_not_for_you"), ephemeral=True)
            return
        self.declined = True
        for item in self.children:
            item.disabled = True
        await ctx.response.edit_message(content=_t(self.lang, "offer.declined"), view=self)
        self.stop()

    async def _on_cancel(self, ctx: Interaction):
        if ctx.user.id != self.challenger_id:
            await ctx.response.send_message(await i18n.t(ctx.user.id, "pokemon.commands.duel.offer_only_challenger_cancels"), ephemeral=True)
            return
        self.cancelled = True
        self.declined = True
        for item in self.children:
            item.disabled = True
        await ctx.response.edit_message(content=_t(self.lang, "offer.cancelled"), view=self)
        self.stop()

    async def on_timeout(self):
        self.declined = True


async def _handle_boss_duel(
    ctx: Interaction, opponent: User, format: str, your_partner: User | None, practice: bool, allow_items: bool
) -> None:
    if practice:
        await ctx.response.send_message(await i18n.t(ctx.user.id, "pokemon.commands.duel.no_practice_vs_boss"), ephemeral=True)
        return
    if not await repository.has_starter(ctx.user.id):
        await ctx.response.send_message(
            await i18n.t(ctx.user.id, "pokemon.commands.duel.no_starter", cmd_mention=cmd_mention('pokemon starter')),
            ephemeral=True
        )
        return
    if ctx.user.id in ACTIVE_BATTLES:
        await ctx.response.send_message(await i18n.t(ctx.user.id, "pokemon.commands.duel.already_in_battle_self"), ephemeral=True)
        return

    cfg = await repository.get_boss_config(opponent.id)
    guild_cfg = await repository.get_pokemon_config(ctx.guild_id) if ctx.guild_id else None
    boss_team = await get_boss_team(opponent.id, server_generation(guild_cfg))
    if not boss_team:
        await ctx.response.send_message(await i18n.t(ctx.user.id, "pokemon.commands.duel.boss_no_team", cfg=cfg['display_name']), ephemeral=True)
        return

    is_doubles = format in ("Doubles", "Doubles 2v2")
    has_partner = (
        format == "Doubles 2v2" and your_partner is not None
        and your_partner.id != ctx.user.id and not await is_boss(your_partner.id))
    if format == "Doubles 2v2" and not has_partner:
        await ctx.response.send_message(
            await i18n.t(ctx.user.id, "pokemon.commands.duel.boss_2v2_needs_partner"),
            ephemeral=True
        )
        return

    participants = [ctx.user] + ([your_partner] if has_partner else [])
    for u in participants:
        if not await repository.has_starter(u.id):
            await ctx.response.send_message(
                await i18n.t(ctx.user.id, "pokemon.commands.duel.partner_no_starter", u=u.mention), ephemeral=True,
                allowed_mentions=AllowedMentions.none())
            return
        if u.id in ACTIVE_BATTLES:
            await ctx.response.send_message(
                await i18n.t(ctx.user.id, "pokemon.commands.duel.trainer_already_in_battle", u=u.mention), ephemeral=True, allowed_mentions=AllowedMentions.none()
            )
            return

    need_each = 2 if is_doubles and not has_partner else 1
    for u in participants:
        team = [p for p in await get_battle_team(u.id) if not p["fainted_at"]]
        if len(team) < need_each:
            await ctx.response.send_message(
                await i18n.t(ctx.user.id, "pokemon.commands.duel.boss_needs_healthy", u=u.mention, need_each=need_each), ephemeral=True,
                allowed_mentions=AllowedMentions.none()
            )
            return

    required = [u.id for u in participants if u.id != ctx.user.id]
    lang = await i18n.get_public_language(ctx.guild_id, ctx.user.id)
    accept_label = cfg.get("accept_label", _t(lang, "boss_defy"))
    decline_label = cfg.get("decline_label", _t(lang, "boss_back_down"))
    view = DuelOfferView(ctx.user.id, required or [ctx.user.id], accept_label, decline_label, lang)
    if required:
        await ctx.response.send_message(
            _t(lang, "boss_partner_request", partner=your_partner.mention, user=ctx.user.mention, boss=cfg['display_name']),
            view=view, allowed_mentions=AllowedMentions(users=True)
        )
    else:
        await ctx.response.send_message(cfg.get("challenge_line", _t(lang, "boss_challenge_line")), view=view, allowed_mentions=AllowedMentions.none())

    await view.wait()
    needed = set(required) if required else {ctx.user.id}
    if view.declined or view.accepted < needed:
        return

    rosters: dict[int, list[dict]] = {}
    for u in participants:
        team = [p for p in await get_battle_team(u.id) if not p["fainted_at"]]
        if len(team) < need_each:
            await ctx.followup.send(
                _t(lang, "battle_cancelled_unhealthy", user=u.mention, count=need_each),
                allowed_mentions=AllowedMentions.none()
            )
            return
        rosters[u.id] = await get_battle_team(u.id)

    embed, file, view = await start_boss_battle(
        ctx.client, participants, opponent.id, boss_team, format=format, allow_items=allow_items,
        channel_id=ctx.channel_id, guild_id=ctx.guild_id)
    if view is None:
        await ctx.followup.send(embed=embed)
    else:
        message = await ctx.followup.send(embed=embed, file=file, view=view, wait=True)
        view.message = message


FORMAT = ChoiceSet(("Singles", "Doubles", "Doubles 2v2"))


@pokemon_group.command(name="duel", description="Challenge trainer(s) to a Pokémon battle")
@describe(
    opponent="The trainer you're challenging (or one of the two opposing trainers, for 2v2)",
    format="Singles (1v1), Doubles (you & opponent each run 2 Pokémon), or Doubles 2v2 (4 separate trainers)",
    your_partner="Your tag partner (required for Doubles 2v2)",
    opponent_partner="Your opponent's tag partner (required for Doubles 2v2)",
    practice="Disables HP and PP loss during the duel",
    private="Battle decisions are made in DMs so as to not grant an unfair advantage to whoever moves second",
    allow_items="Allow using Bag items during the duel",
    normalize_levels="Practice only: sets every Pokémon's level to 50",
    normalize_condition="Practice only: full HP, no status, no faints, full PP for every Pokémon"
)
@choices(format=FORMAT.choices)
@allowed_contexts(guilds=True, dms=True, private_channels=True)
async def pokemon_duel(
    ctx: Interaction, opponent: User,
    format: str = "Singles",
    your_partner: User | None = None, opponent_partner: User | None = None,
    practice: bool = False, private: bool = False, allow_items: bool = True,
    normalize_levels: bool = False, normalize_condition: bool = False
):
    format = FORMAT.resolve(format)
    if opponent.id == ctx.user.id:
        await ctx.response.send_message(await i18n.t(ctx.user.id, "pokemon.commands.duel.pick_real_opponent"), ephemeral=True)
        return

    if await is_boss(opponent.id):
        await _handle_boss_duel(ctx, opponent, format, your_partner, practice, allow_items)
        return

    if opponent.bot:
        await ctx.response.send_message(await i18n.t(ctx.user.id, "pokemon.commands.duel.no_bot_opponent", cmd_mention=cmd_mention('boss set')), ephemeral=True)
        return
    if (normalize_levels or normalize_condition) and not practice:
        await ctx.response.send_message(await i18n.t(ctx.user.id, "pokemon.commands.duel.normalize_needs_practice"), ephemeral=True)
        return
    if not await repository.has_starter(ctx.user.id):
        await ctx.response.send_message(
            await i18n.t(ctx.user.id, "pokemon.commands.duel.no_starter", cmd_mention=cmd_mention('pokemon starter')),
            ephemeral=True
        )
        return

    if ctx.user.id in ACTIVE_BATTLES:
        await ctx.response.send_message(await i18n.t(ctx.user.id, "pokemon.commands.duel.already_in_battle_self"), ephemeral=True)
        return

    for u in [opponent] + ([your_partner, opponent_partner] if format == "Doubles 2v2" else []):
        if u and not await repository.has_starter(u.id):
            await ctx.response.send_message(await i18n.t(ctx.user.id, "pokemon.commands.duel.opponent_no_starter", u=u.mention, cmd_mention=cmd_mention('pokemon starter')), ephemeral=True, allowed_mentions=AllowedMentions.none())
            return

    if format == "Doubles 2v2":
        if not your_partner or not opponent_partner:
            await ctx.response.send_message(await i18n.t(ctx.user.id, "pokemon.commands.duel.needs_both_partners"), ephemeral=True)
            return
        squad = [ctx.user, opponent, your_partner, opponent_partner]
        if len({u.id for u in squad}) < 4 or any(u.bot for u in squad):
            await ctx.response.send_message(await i18n.t(ctx.user.id, "pokemon.commands.duel.four_distinct_trainers"), ephemeral=True)
            return
        side_a_trainers, side_b_trainers, need_each = [ctx.user, your_partner], [opponent, opponent_partner], 1
    else:
        side_a_trainers, side_b_trainers = [ctx.user], [opponent]
        need_each = 2 if format == "Doubles" else 1

    all_trainers = side_a_trainers + side_b_trainers
    for u in all_trainers:
        if u.id in ACTIVE_BATTLES:
            await ctx.response.send_message(await i18n.t(ctx.user.id, "pokemon.commands.duel.trainer_already_in_battle", u=u.mention), ephemeral=True, allowed_mentions=AllowedMentions.none())
            return

    async def _gather_roster(u: User) -> list[dict]:
        full_team = await get_battle_team(u.id)
        if practice and (normalize_levels or normalize_condition):
            generation = await repository.guild_generation(ctx.guild_id)
            full_team = [
                normalize_pokemon_for_practice(p, set_level=normalize_levels, restore_condition=normalize_condition, generation=generation)
                for p in full_team]
        return full_team

    for u in all_trainers:
        team = [p for p in await _gather_roster(u) if not p["fainted_at"]]
        if len(team) < need_each:
            await ctx.response.send_message(
                await i18n.t(ctx.user.id, "pokemon.commands.duel.needs_healthy", u=u.mention, need_each=need_each),
                ephemeral=True, allowed_mentions=AllowedMentions.none()
            )
            return

    required = [u.id for u in all_trainers if u.id != ctx.user.id]
    lang = await i18n.get_public_language(ctx.guild_id, ctx.user.id)
    view = DuelOfferView(ctx.user.id, required, lang=lang)
    battle = _t(lang, f"format.{format.lower().replace(' ', '_')}")
    if practice:
        battle = _t(lang, "format.practice", format=battle)
    await ctx.response.send_message(
        _t(lang, "proposal", user=ctx.user.mention, battle=battle, mentions=" ".join(f"<@{u}>" for u in required)),
        view=view, allowed_mentions=AllowedMentions(users=True)
    )
    await view.wait()
    if view.declined or view.accepted < set(required):
        return

    rosters: dict[int, list[dict]] = {}
    for u in all_trainers:
        full_team = await _gather_roster(u)
        team = [p for p in full_team if not p["fainted_at"]]
        if len(team) < need_each:
            await ctx.followup.send(
                _t(lang, "battle_cancelled_unhealthy", user=u.mention, count=need_each),
                allowed_mentions=AllowedMentions.none()
            )
            return
        rosters[u.id] = full_team

    side_a_ids, side_b_ids = [u.id for u in side_a_trainers], [u.id for u in side_b_trainers]
    if private:
        embed, file, observer, failed = await start_private_encounter(
            ctx.client, rosters, side_a_ids, side_b_ids, format=format, practice=practice, allow_items=allow_items,
            channel_id=ctx.channel_id, guild_id=ctx.guild_id)
        if observer is None:
            users = ", ".join(f"<@{uid}>" for uid in failed)
            await ctx.followup.send(_t(lang, "dm_failed", users=users), allowed_mentions=AllowedMentions.none())
            return
        observer.message = await ctx.followup.send(embed=embed, file=file, wait=True)
        await ctx.followup.send(_t(lang, "dm_sent"))
        return

    embed, file, view = await start_pvp_encounter(
        ctx.client, rosters, side_a_ids, side_b_ids, format=format, practice=practice, allow_items=allow_items,
        channel_id=ctx.channel_id, guild_id=ctx.guild_id)
    if view is None:
        await ctx.followup.send(embed=embed)
    else:
        view.message = await ctx.followup.send(embed=embed, file=file, view=view, wait=True)


async def setup(bot) -> None:
    pass
