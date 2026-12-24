from __future__ import annotations

import re
from json import loads

from discord import AllowedMentions, ButtonStyle, Embed, Interaction, SelectOption
from discord.abc import Messageable
from discord.app_commands import choices, describe
from discord.ui import Button, Select, View, button

from core import i18n
from core.text import cmd_mention

from pokemon.commands import repository, transfer
from pokemon.commands.choice_sets import GENDER
from pokemon.commands.dex_search import resolve_species
from pokemon.commands.display import SHINY, gender_str, item_display, pokedisplay, pokedisplay_naked
from pokemon.commands.evolution import maybe_trigger_trade_evolution
from pokemon.commands.groups import gts_group
from pokemon.commands.milestones import check_and_notify_milestones
from pokemon.commands.moveset import move_display_name
from pokemon.commands.resolve import resolve_owned_pokemon, respond
from pokemon.commands.spawning import has_natures
from pokemon.commands.stats import iv_avg_percent
from pokemon.dex.items_repo import MEGA_STONES, POKEBALL_EMOJI
from pokemon.dex.natures import NATURES
from pokemon.dex.species import get_default_repository as get_species_repo
from pokemon.dex.stat_keys import STAT_KEYS, STAT_LABEL
from pokemon.ui.battle_registry import ACTIVE_BATTLES


_MONEY_CHOICE = "__money__"


def _parse_min_ivs(text: str | None) -> dict[str, int] | None:
    if not text:
        return None
    parsed = {}
    for k, v in re.findall(r"([a-z]+)\s*:\s*(\d+)", text.lower()):
        if k in STAT_KEYS:
            parsed[k] = int(v)
    return parsed or None


def _achievable_genders(species) -> set[str]:
    gr = species.gender_rate
    if gr is None or gr == -1:
        return {"genderless"}
    if gr == 0:
        return {"male"}
    if gr == 8:
        return {"female"}
    return {"male", "female"}


def _validate_condition(
    species, min_ivs: dict | None, nature: str | None, ability: str | None,
    gender: str | None, lang: str = i18n.DEFAULT_LANGUAGE
) -> tuple[bool, str]:
    if min_ivs:
        for stat, val in min_ivs.items():
            if stat not in STAT_KEYS:
                return False, i18n.tr(lang, "pokemon.gts.bad_stat", stat=stat)
            if not (0 <= val <= 31):
                return False, i18n.tr(lang, "pokemon.gts.bad_iv", val=val, stat=stat)
    if nature and nature not in NATURES:
        return False, i18n.tr(lang, "pokemon.gts.bad_nature", nature=nature)
    if gender and gender not in ("male", "female", "genderless"):
        return False, i18n.tr(lang, "pokemon.gts.bad_gender")
    if species:
        if gender and gender not in _achievable_genders(species):
            return False, i18n.tr(lang, "pokemon.gts.gender_impossible", species=species.name, gender=i18n.tr(lang, f"pokemon.common.{gender}"))
        if ability and ability not in {a.name for a in species.abilities}:
            return False, i18n.tr(lang, "pokemon.gts.ability_impossible", species=species.name, ability=ability.title())
    return True, ""


def _condition_matches(cond: dict, candidate: dict, money: int | None = None) -> bool:
    if cond.get("species_id") and candidate["species_id"] != cond["species_id"]:
        return False
    if cond.get("nature") and candidate["nature"] != cond["nature"]:
        return False
    if cond.get("ability") and candidate.get("ability") != cond["ability"]:
        return False
    if cond.get("gender") and candidate.get("gender") != cond["gender"]:
        return False
    if cond.get("shiny") is not None and bool(candidate["shiny"]) != bool(cond["shiny"]):
        return False
    if cond.get("min_ivs"):
        cand_ivs = repository.parse_ivs(candidate["ivs"])
        for stat, val in cond["min_ivs"].items():
            if cand_ivs[stat] < val:
                return False
    if cond.get("money") and money is not None and money < cond["money"]:
        return False
    return True


def _matches_want(candidate: dict, conditions: list[dict]) -> dict | bool:
    if not conditions:
        return True
    needs_money = None
    current = None
    for c in conditions:
        if _condition_matches(c, candidate):
            if c.get("money"):
                if current is None or needs_money is None or needs_money > c["money"]:
                    needs_money = c["money"]
                    current = c
            else:
                return c
    return current


def _condition_desc(cond: dict, lang: str = i18n.DEFAULT_LANGUAGE) -> list[str]:
    species_repo = get_species_repo()
    parts = []
    if cond.get("species_id"):
        sp = species_repo.get(cond["species_id"])
        parts.append(i18n.tr(lang, "pokemon.gts.cond_species", species=sp.name if sp else '?'))
    if cond.get("min_ivs"):
        parts.append("IVs: " + ", ".join(f"{STAT_LABEL[k]}≥{v}" for k, v in cond["min_ivs"].items()))
    if cond.get("nature"):
        parts.append(i18n.tr(lang, "pokemon.gts.cond_nature", nature=cond['nature']))
    if cond.get("ability"):
        parts.append(i18n.tr(lang, "pokemon.gts.cond_ability", ability=cond['ability'].title()))
    if cond.get("gender"):
        parts.append(i18n.tr(lang, f"pokemon.common.{cond['gender']}"))
    if cond.get("shiny"):
        parts.append(i18n.tr(lang, "pokemon.gts.cond_shiny"))
    if cond.get("money"):
        parts.append(f"₽{cond['money']:,}")
    return parts


def _condition_needs_pokemon(cond: dict) -> bool:
    return bool(
        cond.get("species_id") or cond.get("min_ivs") or cond.get("nature")
        or cond.get("ability") or cond.get("gender")
    ) or cond.get("shiny") is not None


def _pokemon_line(p: dict) -> str:
    ball_emoji = POKEBALL_EMOJI.get(p.get("ball_type", "Poké Ball"), "🔴")
    g = gender_str(p.get("gender"))
    return f"{ball_emoji} {pokedisplay(p)}{f' {g}' if g else ''} \u200b · \u200b Lv.{p['level']}"


def _build_detail_embed(listing: dict, p: dict, lang: str = i18n.DEFAULT_LANGUAGE, generation: int | None = None) -> Embed:
    ivs = repository.parse_ivs(p["ivs"])
    moves = loads(p.get("moves") or "[]")

    move_lines = "\n".join(f"• {move_display_name(m['name'])}" for m in moves) or i18n.tr(lang, "pokemon.gts.none_moves")
    g = gender_str(p.get("gender")) or "Genderless"

    ball = POKEBALL_EMOJI.get(p.get("ball_type", "Poké Ball"), "🔴")

    embed = Embed(title=i18n.tr(lang, "pokemon.gts.detail_title", pokemon=pokedisplay_naked(p), id=listing['id']), color=0x2ECC71)
    embed.add_field(name=i18n.tr(lang, "pokemon.gts.level"), value=str(p["level"]), inline=True)
    if has_natures(generation):
        embed.add_field(name=i18n.tr(lang, "pokemon.gts.nature"), value=p.get("nature", "?"), inline=True)
    embed.add_field(name=i18n.tr(lang, "pokemon.gts.gender"), value=g, inline=True)
    embed.add_field(name=i18n.tr(lang, "pokemon.gts.ability"), value=p["ability"].title() if p.get("ability") else "—", inline=True)
    embed.add_field(name=i18n.tr(lang, "pokemon.gts.caught_in"), value=f"{ball} {p.get('ball_type', 'Poké Ball')}", inline=True)
    embed.add_field(name=i18n.tr(lang, "pokemon.gts.shiny"), value=i18n.tr(lang, "pokemon.gts.yes", shiny=SHINY) if p["shiny"] else i18n.tr(lang, "pokemon.gts.no"), inline=True)
    if p.get("held_item"):
        embed.add_field(name=i18n.tr(lang, "pokemon.gts.held_item"), value=item_display(p["held_item"]), inline=True)
    iv_line = " / ".join(f"{STAT_LABEL[k]} {ivs[k]}" for k in STAT_KEYS)
    embed.add_field(name=i18n.tr(lang, "pokemon.gts.ivs", iv=iv_avg_percent(ivs)), value=iv_line, inline=False)
    embed.add_field(name=i18n.tr(lang, "pokemon.gts.moves"), value=move_lines, inline=False)
    return embed


async def _user_can_fulfill_listing(user_id: int, listing: dict) -> bool:
    conditions = repository.listing_conditions(listing)
    if not conditions:
        return True
    money = await repository.get_pokedollars(user_id)
    owned = await repository.get_user_pokemon(user_id)
    return any(any(_condition_matches(c, p, money) for c in conditions) for p in owned)


class GTSBrowseView(View):
    def __init__(self, user_id: int, listings: list[dict], pokemons: dict[int, dict], filters: dict, lang: str = i18n.DEFAULT_LANGUAGE):
        super().__init__(timeout=180)
        self.user_id, self.listings, self.pokemons, self.filters = user_id, listings, pokemons, filters
        self.page = 0
        self.lang = lang
        self.details_btn.label = i18n.tr(lang, "pokemon.gts.details")
        self.buy_btn.label = i18n.tr(lang, "pokemon.gts.buy")
        self.exhausted = not listings or len(listings) < filters["_page_size"]
        self._before_created_at = listings[-1]["created_at"] if listings else None
        self._update_buttons()

    def _update_buttons(self):
        self.prev_btn.disabled = self.page <= 0
        self.next_btn.disabled = self.page >= len(self.listings) - 1 and self.exhausted

    async def _fetch_more(self) -> int:
        f, added, cursor = self.filters, 0, self._before_created_at
        for _ in range(4):
            page = await repository.get_active_gts_listings_page(
                limit=f["_page_size"], before_created_at=cursor,
                species_id=f.get("species_id"), nature=f.get("nature"), ability=f.get("ability"),
                gender=f.get("gender"), shiny=f.get("shiny"), exclude_lister_id=self.user_id)
            if not page:
                self.exhausted = True
                break
            cursor = self._before_created_at = page[-1]["created_at"]
            batch = await repository.get_pokemon_batch([listing["pokemon_id"] for listing in page])
            for listing in page:
                p = batch.get(listing["pokemon_id"])
                if not p or p["owner_id"] != listing["lister_id"]:
                    continue
                if f.get("min_ivs"):
                    p_ivs = repository.parse_ivs(p["ivs"])
                    if any(p_ivs[s] < v for s, v in f["min_ivs"].items()):
                        continue
                if f.get("fulfillable_only") and not await _user_can_fulfill_listing(self.user_id, listing):
                    continue
                self.listings.append(listing)
                self.pokemons[listing["pokemon_id"]] = p
                added += 1
            if len(page) < f["_page_size"]:
                self.exhausted = True
            if added:
                break
        return added

    def current_embed(self) -> Embed:
        listing = self.listings[self.page]
        p = self.pokemons[listing["pokemon_id"]]
        conds = [", ".join(_condition_desc(c, self.lang)) or i18n.tr(self.lang, "pokemon.gts.anything") for c in repository.listing_conditions(listing)]
        want = " **OR** ".join(f"({c})" for c in conds) if conds else i18n.tr(self.lang, "pokemon.gts.anything_reasonable")
        embed = Embed(
            title=i18n.tr(self.lang, "pokemon.gts.listing_title", id=listing['id']),
            color=0x5865F2, description=i18n.tr(self.lang, "pokemon.gts.listing_wants",
            pokemon=_pokemon_line(p), lister_id=listing['lister_id'], want=want)
        )
        embed.set_footer(text=i18n.tr(
            self.lang, "pokemon.gts.listing_footer",
            page=self.page + 1,
            count=len(self.listings),
            more='' if self.exhausted else '+'
        ))
        return embed

    async def interaction_check(self, ctx: Interaction) -> bool:
        lang = await i18n.get_user_language(ctx.user.id)
        if ctx.user.id != self.user_id:
            await ctx.response.send_message(i18n.tr(lang, "pokemon.gts.browser_not_yours"), ephemeral=True)
            return False
        return True

    @button(label="◀", style=ButtonStyle.gray)
    async def prev_btn(self, ctx: Interaction, _: Button):
        self.page -= 1
        self._update_buttons()
        await ctx.response.edit_message(embed=self.current_embed(), view=self)

    @button(label="▶", style=ButtonStyle.gray)
    async def next_btn(self, ctx: Interaction, _: Button):
        if self.page >= len(self.listings) - 1 and not self.exhausted:
            await ctx.response.defer()
            await self._fetch_more()
            self._update_buttons()
            if self.page < len(self.listings) - 1:
                self.page += 1
            await ctx.edit_original_response(embed=self.current_embed(), view=self)
            return
        self.page += 1
        self._update_buttons()
        await ctx.response.edit_message(embed=self.current_embed(), view=self)

    @button(label="Details", style=ButtonStyle.blurple, emoji="🔍")
    async def details_btn(self, ctx: Interaction, _: Button):
        listing = self.listings[self.page]
        p = self.pokemons[listing["pokemon_id"]]
        await ctx.response.send_message(
            embed=_build_detail_embed(listing, p, self.lang, await repository.guild_generation(ctx.guild_id)),
            ephemeral=True
        )

    @button(label="Buy", style=ButtonStyle.green, emoji="🛒")
    async def buy_btn(self, ctx: Interaction, _: Button):
        lang = await i18n.get_user_language(ctx.user.id)
        if ctx.user.id in ACTIVE_BATTLES:
            await ctx.response.send_message(i18n.tr(lang, "pokemon.gts.in_battle"), ephemeral=True)
            return
        listing = await repository.get_gts_listing(self.listings[self.page]["id"])
        if not listing or listing["status"] != "active":
            self._drop_current()
            await self._refresh_after_drop(ctx, i18n.tr(lang, "pokemon.gts.no_longer_active"))
            return
        buy_view = await GTSBuyView.create(self, listing)
        await ctx.response.edit_message(embed=buy_view.embed(), view=buy_view)

    def _drop_current(self) -> None:
        listing = self.listings.pop(self.page)
        self.pokemons.pop(listing["pokemon_id"], None)
        self.page = max(0, min(self.page, len(self.listings) - 1))
        self._update_buttons()

    async def _refresh_after_drop(self, ctx: Interaction, note: str) -> None:
        if not self.listings and not self.exhausted:
            await self._fetch_more()
        self._update_buttons()
        if not self.listings:
            await ctx.response.edit_message(content=note, embed=None, view=None)
            return
        await ctx.response.edit_message(content=note, embed=self.current_embed(), view=self)


class GTSBuyView(View):
    def __init__(self, browser: GTSBrowseView, listing: dict, offers: list[dict], money_cost: int | None, money_ok: bool):
        super().__init__(timeout=180)
        self.browser, self.listing, self.offers = browser, listing, offers
        self.lang = browser.lang
        self.money_cost, self.money_ok = money_cost, money_ok
        self.free = not repository.listing_conditions(listing) or money_cost == 0
        self.choice: dict | str | None = None
        self.target = browser.pokemons[listing["pokemon_id"]]
        self._build_choice_menu()

    @classmethod
    async def create(cls, browser: GTSBrowseView, listing: dict) -> "GTSBuyView":
        user_id = browser.user_id
        conditions = repository.listing_conditions(listing)
        money = await repository.get_pokedollars(user_id)
        money_only = [c for c in conditions if not _condition_needs_pokemon(c)]
        money_cost = min((c.get("money") or 0 for c in money_only), default=None)
        money_ok = money_cost is not None and money >= money_cost
        offers: list[dict] = []
        if any(_condition_needs_pokemon(c) for c in conditions):
            owned = await repository.get_user_pokemon(user_id)
            offers = [p for p in owned if any(_condition_needs_pokemon(c) and _condition_matches(c, p, money) for c in conditions)]
        return cls(browser, listing, offers, money_cost, money_ok)

    def embed(self) -> Embed:
        embed = Embed(title=i18n.tr(self.lang, "pokemon.gts.buy_title", id=self.listing['id']), color=0x2ECC71,
                      description=i18n.tr(self.lang, "pokemon.gts.buy_owner", pokemon=_pokemon_line(self.target), lister_id=self.listing['lister_id']))
        if self.free:
            embed.add_field(name=i18n.tr(self.lang, "pokemon.gts.you_give"), value=i18n.tr(self.lang, "pokemon.gts.give_nothing"), inline=False)
            embed.add_field(name=i18n.tr(self.lang, "pokemon.gts.you_receive"), value=_pokemon_line(self.target), inline=False)
        elif self.choice is None:
            if not self.offers and not self.money_ok:
                embed.add_field(name=i18n.tr(self.lang, "pokemon.gts.cant_buy"), value=self._unaffordable_text(), inline=False)
            else:
                embed.add_field(name=i18n.tr(self.lang, "pokemon.gts.choose_pay"), value=i18n.tr(self.lang, "pokemon.gts.pick_what"), inline=False)
        else:
            embed.add_field(name=i18n.tr(self.lang, "pokemon.gts.you_give"), value=self._choice_text(), inline=False)
            embed.add_field(name=i18n.tr(self.lang, "pokemon.gts.you_receive"), value=_pokemon_line(self.target), inline=False)
        return embed

    def _choice_text(self) -> str:
        if self.choice == _MONEY_CHOICE:
            return f"**₽{self.money_cost:,}**"
        return _pokemon_line(self.choice) if isinstance(self.choice, dict) else i18n.tr(self.lang, "pokemon.gts.nothing")

    def _unaffordable_text(self) -> str:
        if self.money_cost is not None and not self.money_ok:
            return i18n.tr(self.lang, "pokemon.gts.cant_afford", money_cost=self.money_cost)
        return i18n.tr(self.lang, "pokemon.gts.none_qualify")

    def _build_choice_menu(self) -> None:
        self.clear_items()
        if self.free:
            self._build_confirm_menu(free=True)
            return
        options: list[SelectOption] = []
        if self.money_ok and self.money_cost:
            options.append(SelectOption(label=i18n.tr(self.lang, "pokemon.gts.pay", money_cost=self.money_cost), value=_MONEY_CHOICE, emoji="💰"))
        for p in self.offers[:24 if options else 25]:
            ivs = repository.parse_ivs(p["ivs"])
            options.append(SelectOption(
                label=f"{pokedisplay_naked(p)}"[:25] or "Pokémon", value=str(p["id"]),
                description=f"Lv.{p['level']} \u200b · \u200b IV {iv_avg_percent(ivs):.0f}% \u200b · \u200b #{p['id']}"[:100]))
        if options:
            select = Select(placeholder=i18n.tr(self.lang, "pokemon.gts.pay_with"), options=options)
            select.callback = self._on_pick
            self.add_item(select)
        self._add_back()

    def _build_confirm_menu(self, free: bool = False) -> None:
        self.clear_items()
        confirm = Button(label=i18n.tr(self.lang, "pokemon.gts.confirm_purchase"), style=ButtonStyle.green, emoji="✅")
        confirm.callback = self._on_confirm
        self.add_item(confirm)
        self._add_back(label=i18n.tr(self.lang, "pokemon.gts.change") if not free else i18n.tr(self.lang, "pokemon.gts.back"))

    def _add_back(self, label: str | None = None) -> None:
        back = Button(label=label or i18n.tr(self.lang, "pokemon.gts.back"), style=ButtonStyle.gray, emoji="↩️")
        back.callback = self._on_back
        self.add_item(back)

    async def interaction_check(self, ctx: Interaction) -> bool:
        return await self.browser.interaction_check(ctx)

    async def _on_pick(self, ctx: Interaction) -> None:
        value = ctx.data["values"][0]
        self.choice = _MONEY_CHOICE if value == _MONEY_CHOICE else next((p for p in self.offers if str(p["id"]) == value), None)
        if self.choice is None:
            await ctx.response.defer()
            return
        self._build_confirm_menu()
        await ctx.response.edit_message(embed=self.embed(), view=self)

    async def _on_back(self, ctx: Interaction) -> None:
        if self.choice is not None and not self.free:
            self.choice = None
            self._build_choice_menu()
            await ctx.response.edit_message(embed=self.embed(), view=self)
            return
        await ctx.response.edit_message(embed=self.browser.current_embed(), view=self.browser)

    async def _on_confirm(self, ctx: Interaction) -> None:
        lang = await i18n.get_user_language(ctx.user.id)
        if ctx.user.id in ACTIVE_BATTLES:
            await ctx.response.send_message(i18n.tr(lang, "pokemon.gts.in_battle"), ephemeral=True)
            return
        listing = await repository.get_gts_listing(self.listing["id"])
        if not listing or listing["status"] != "active":
            self.browser._drop_current()
            await self.browser._refresh_after_drop(ctx, i18n.tr(lang, "pokemon.gts.snapped_up"))
            return
        offered = self.choice if isinstance(self.choice, dict) else None
        if offered is not None:
            fresh = await repository.get_pokemon(offered["id"])
            if not fresh or fresh["owner_id"] != ctx.user.id or await repository.pokemon_is_gts_listed(fresh["id"]):
                await ctx.response.send_message(i18n.tr(lang, "pokemon.gts.offer_gone"), ephemeral=True)
                return
            offered = fresh
        try:
            want_money = await _fulfillment_cost(ctx.user.id, listing, offered, lang)
        except FulfillError as e:
            await ctx.response.send_message(str(e), ephemeral=True)
            return
        await ctx.response.defer()
        error = await _execute_fulfillment(ctx.client, ctx.channel, ctx.user, listing["id"], offered, want_money, lang)
        self.browser._drop_current()
        self.browser._update_buttons()
        note = error or i18n.tr(lang, "pokemon.gts.bought", pokemon=pokedisplay(self.target))
        if not self.browser.listings and not self.browser.exhausted:
            await self.browser._fetch_more()
            self.browser._update_buttons()
        if self.browser.listings:
            await ctx.edit_original_response(content=note, embed=self.browser.current_embed(), view=self.browser)
        else:
            await ctx.edit_original_response(content=note, embed=None, view=None)


@gts_group.command(name="list", description="Put one of your Pokémon up on the GTS")
@describe(
    pokemon="The Pokémon you're offering",
    want_pokemon="Species you want in return (leave blank if you only want money/traits)",
    want_min_ivs="Minimum IVs required, e.g. 'atk:31 spe:31' (stats: hp atk def spa spd spe)",
    want_nature="Required nature", want_ability="Required ability",
    want_gender="Required gender", want_shiny="Require the trade to be shiny",
    want_money="Pokédollars you want instead of/alongside a Pokémon"
)
@choices(want_gender=GENDER.choices)
async def gts_list(
    ctx: Interaction, pokemon: str, want_pokemon: str | None = None, want_min_ivs: str | None = None,
    want_nature: str | None = None, want_ability: str | None = None,
    want_gender: str | None = None,
    want_shiny: bool | None = None, want_money: int | None = None
):
    lang = await i18n.get_user_language(ctx.user.id)
    if ctx.user.id in ACTIVE_BATTLES:
        await respond(ctx, i18n.tr(lang, "pokemon.gts.in_battle"), ephemeral=True)
        return
    p = await resolve_owned_pokemon(ctx, pokemon)
    if not p or p["owner_id"] != ctx.user.id:
        await respond(ctx, i18n.tr(lang, "pokemon.gts.no_match", pokemon=pokemon), ephemeral=True)
        return
    if p.get("held_item") in MEGA_STONES:
        await respond(ctx, i18n.tr(lang, "pokemon.gts.mega_stone"), ephemeral=True)
        return

    want_species = resolve_species(want_pokemon) if want_pokemon else None
    if want_pokemon and not want_species:
        await respond(ctx, i18n.tr(lang, "pokemon.gts.no_species", want_pokemon=want_pokemon), ephemeral=True)
        return

    min_ivs = _parse_min_ivs(want_min_ivs)
    gender_key = (GENDER.resolve(want_gender) or "").lower() or None
    ok, err = _validate_condition(want_species, min_ivs, want_nature, want_ability, gender_key, lang)
    if not ok:
        await respond(ctx, f"❌ {err}", ephemeral=True)
        return
    if not any((want_species, want_money, min_ivs, want_nature, want_ability, want_shiny is not None, gender_key)):
        await respond(ctx, i18n.tr(lang, "pokemon.gts.need_something"), ephemeral=True)
        return

    condition = {
        "species_id": want_species.id if want_species else None, "min_ivs": min_ivs, "nature": want_nature,
        "ability": want_ability, "gender": gender_key, "shiny": want_shiny, "money": want_money or None,
    }
    listing_id = await repository.create_gts_listing(ctx.user.id, p["id"], [condition])
    want_desc = _condition_desc(condition, lang)
    await respond(
        ctx, i18n.tr(
            lang, "pokemon.gts.listed",
            pokemon=pokedisplay(p),
            listing_id=listing_id,
            wanting=', '.join(want_desc) or i18n.tr(lang, 'pokemon.gts.anything_reasonable')), ephemeral=True)


@gts_group.command(name="addcondition", description="Add an alternative (OR) way to fulfill one of your GTS listings")
@describe(
    listing_id="The GTS listing ID", want_pokemon="Species that would satisfy this alternative condition",
    want_min_ivs="Minimum IVs required, e.g. 'atk:31 spe:31' (stats: hp atk def spa spd spe)",
    want_nature="Required nature", want_ability="Required ability",
    want_gender="Required gender", want_shiny="Require the trade to be shiny"
)
@choices(want_gender=GENDER.choices)
async def gts_add_condition(
    ctx: Interaction, listing_id: int, want_pokemon: str | None = None, want_min_ivs: str | None = None,
    want_nature: str | None = None, want_ability: str | None = None, want_gender: str | None = None,
    want_shiny: bool | None = None, want_money: int | None = None
):
    lang = await i18n.get_user_language(ctx.user.id)
    listing = await repository.get_gts_listing(listing_id)
    if not listing or listing["lister_id"] != ctx.user.id or listing["status"] != "active":
        await ctx.response.send_message(i18n.tr(lang, "pokemon.gts.not_your_listing"), ephemeral=True)
        return

    want_species = resolve_species(want_pokemon) if want_pokemon else None
    if want_pokemon and not want_species:
        await respond(ctx, i18n.tr(lang, "pokemon.gts.no_species", want_pokemon=want_pokemon), ephemeral=True)
        return

    min_ivs = _parse_min_ivs(want_min_ivs)
    gender_key = (GENDER.resolve(want_gender) or "").lower() or None
    ok, err = _validate_condition(want_species, min_ivs, want_nature, want_ability, gender_key, lang)
    if not ok:
        await respond(ctx, f"❌ {err}", ephemeral=True)
        return
    if not any((want_species, min_ivs, want_nature, want_ability, want_shiny is not None, gender_key)):
        await respond(ctx, i18n.tr(lang, "pokemon.gts.condition_empty"), ephemeral=True)
        return

    condition = {
        "species_id": want_species.id if want_species else None, "min_ivs": min_ivs, "nature": want_nature,
        "ability": want_ability, "gender": gender_key, "shiny": want_shiny, "money": want_money,
    }
    await repository.add_gts_condition(listing_id, condition)
    await respond(
        ctx, i18n.tr(lang, "pokemon.gts.condition_added", listing_id=listing_id, conditions=', '.join(_condition_desc(condition, lang))), ephemeral=True)


@gts_group.command(name="removecondition", description="Remove one of the fulfillment conditions from your GTS listing")
@describe(listing_id="The GTS listing ID", index="The condition index to remove (1-based)")
async def gts_remove_condition(ctx: Interaction, listing_id: int, index: int):
    lang = await i18n.get_user_language(ctx.user.id)
    listing = await repository.get_gts_listing(listing_id)
    if not listing or listing["lister_id"] != ctx.user.id or listing["status"] != "active":
        await ctx.response.send_message(i18n.tr(lang, "pokemon.gts.not_your_listing"), ephemeral=True)
        return
    conditions = repository.listing_conditions(listing)
    if not conditions:
        await ctx.response.send_message(i18n.tr(lang, "pokemon.gts.no_conditions"), ephemeral=True)
        return
    if index < 1 or index > len(conditions):
        await ctx.response.send_message(i18n.tr(lang, "pokemon.gts.bad_index", count=len(conditions), index=index), ephemeral=True)
        return
    if len(conditions) == 1:
        await ctx.response.send_message(
            i18n.tr(
            lang, "pokemon.gts.only_condition",
            cancel_command=cmd_mention('gts cancel'),
            add_command=cmd_mention('gts addcondition')), ephemeral=True
        )
        return
    removed = conditions.pop(index - 1)
    await repository.set_gts_conditions(listing_id, conditions)
    await ctx.response.send_message(
        i18n.tr(
            lang, "pokemon.gts.condition_removed",
            index=index,
            conditions=', '.join(_condition_desc(removed, lang)) or i18n.tr(lang, 'pokemon.gts.anything'),
            listing_id=listing_id
        ),
        ephemeral=True
    )


@gts_group.command(name="browse", description="Browse GTS listings")
@choices(gender=GENDER.choices)
async def gts_browse(
    ctx: Interaction, species: str | None = None, min_ivs: str | None = None, nature: str | None = None,
    ability: str | None = None, gender: str | None = None,
    shiny: bool | None = None, fulfillable_only: bool = False,
):
    lang = await i18n.get_user_language(ctx.user.id)
    parsed_min_ivs = _parse_min_ivs(min_ivs)
    gender_key = (GENDER.resolve(gender) or "").lower() or None
    species_id = None
    if species:
        sp_match = resolve_species(species)
        if not sp_match:
            await ctx.response.send_message(i18n.tr(lang, "pokemon.gts.no_species_found", species=species), ephemeral=True)
            return
        species_id = sp_match.id

    await ctx.response.defer(ephemeral=True)
    filters = {
        "_page_size": 10, "species_id": species_id, "min_ivs": parsed_min_ivs, "nature": nature,
        "ability": ability, "gender": gender_key, "shiny": shiny, "fulfillable_only": fulfillable_only
    }

    view = GTSBrowseView(ctx.user.id, [], {}, filters, lang)
    if not await view._fetch_more():
        has_filters = any((species, min_ivs, nature, ability, gender_key, shiny is not None))
        msg = (
            i18n.tr(lang, "pokemon.gts.none_fulfillable")
            if fulfillable_only else
            i18n.tr(lang, "pokemon.gts.none_match") if has_filters else i18n.tr(lang, "pokemon.gts.none_now")
        )
        await ctx.followup.send(msg, ephemeral=True)
        return

    view._update_buttons()
    await ctx.followup.send(
        embed=view.current_embed(), view=view, ephemeral=True, allowed_mentions=AllowedMentions.none())


@gts_group.command(name="mine", description="View your own GTS listings")
async def gts_mine(ctx: Interaction):
    lang = await i18n.get_user_language(ctx.user.id)
    listings = await repository.get_user_gts_listings(ctx.user.id)
    if not listings:
        await ctx.response.send_message(i18n.tr(lang, "pokemon.gts.no_listings"), ephemeral=True)
        return
    lines = []
    for listing in listings:
        p = await repository.get_pokemon(listing["pokemon_id"])
        if not p:
            continue
        conditions = repository.listing_conditions(listing)
        cond_lines = "\n".join(
            f"  \u200b\u200b `{i + 1}.` {', '.join(_condition_desc(c, lang)) or i18n.tr(lang, 'pokemon.gts.anything')}"
            for i, c in enumerate(conditions)
        ) or "  \u200b \u200b " + i18n.tr(lang, "pokemon.gts.no_conditions_line")
        lines.append(f"`#{listing['id']}` {_pokemon_line(p)}\n{cond_lines}")
    await ctx.response.send_message(embed=Embed(title=i18n.tr(lang, "pokemon.gts.your_listings"), description="\n\n".join(lines), color=0x5865F2), ephemeral=True)


@gts_group.command(name="cancel", description="Cancel one of your GTS listings")
async def gts_cancel(ctx: Interaction, listing_id: int):
    lang = await i18n.get_user_language(ctx.user.id)
    listing = await repository.get_gts_listing(listing_id)
    if not listing or listing["lister_id"] != ctx.user.id or listing["status"] != "active":
        await ctx.response.send_message(i18n.tr(lang, "pokemon.gts.not_your_listing"), ephemeral=True)
        return
    await repository.close_gts_listing(listing_id, "cancelled")
    await ctx.response.send_message(i18n.tr(lang, "pokemon.gts.cancelled", listing_id=listing_id), ephemeral=True)


class FulfillError(Exception):
    pass


async def _fulfillment_cost(user_id: int, listing: dict, offered: dict | None, lang: str = i18n.DEFAULT_LANGUAGE) -> int | None:
    conditions = repository.listing_conditions(listing)
    if offered is not None:
        matched = _matches_want(offered, conditions)
        if not matched:
            raise FulfillError(i18n.tr(lang, "pokemon.gts.doesnt_meet"))
        matched_cond = matched if isinstance(matched, dict) else {}
        if matched_cond.get("money") and await repository.get_pokedollars(user_id) < matched_cond["money"]:
            raise FulfillError(i18n.tr(lang, "pokemon.gts.need_money", money=matched_cond['money']))
        return matched_cond.get("money")
    if not conditions:
        return None
    money_only = [c for c in conditions if not _condition_needs_pokemon(c)]
    if not money_only:
        raise FulfillError(i18n.tr(lang, "pokemon.gts.wants_pokemon"))
    cheapest = min(money_only, key=lambda cond: cond.get("money") or 0)
    if cheapest.get("money") and await repository.get_pokedollars(user_id) < cheapest["money"]:
        raise FulfillError(i18n.tr(lang, "pokemon.gts.need_money", money=cheapest['money']))
    return cheapest.get("money")


async def _execute_fulfillment(client, channel: Messageable, user, listing_id: int, offered: dict | None, want_money: int | None, lang: str = i18n.DEFAULT_LANGUAGE) -> str | None:
    listing = await repository.get_gts_listing(listing_id)
    if not listing or listing["status"] != "active":
        return i18n.tr(lang, "pokemon.gts.already_closed")
    target_p = await repository.get_pokemon(listing["pokemon_id"])
    if not target_p or target_p["owner_id"] != listing["lister_id"]:
        await repository.close_gts_listing(listing_id, "invalid")
        return i18n.tr(lang, "pokemon.gts.unavailable")

    outcome, _ = await repository.settle_gts(listing_id, user.id, offered["id"] if offered else None, want_money)
    if outcome == "unavailable":
        await repository.close_gts_listing(listing_id, "invalid")
    if outcome != "ok":
        if outcome == "closed":
            return i18n.tr(lang, "pokemon.gts.already_closed")
        if outcome == "no_money":
            return i18n.tr(lang, "pokemon.gts.need_money", money=want_money)
        return i18n.tr(lang, "pokemon.gts.unavailable")

    lister_lang = await i18n.get_user_language(listing["lister_id"])
    public = await i18n.get_public_language(channel.guild.id if channel is not None and getattr(channel, "guild", None) else None, user.id)
    species_repo = get_species_repo()
    target_sp = species_repo.get(target_p["species_id"])
    await transfer.apply_transfer_friendship(target_sp.base_friendship if target_sp else 70, target_p["id"], listing["lister_id"], user.id)
    dex = await repository.get_pokedex_seen(user.id)
    dex.add(target_p["species_id"])
    await repository.set_pokedex_seen(user.id, dex)
    await transfer.auto_add_received_to_team(user.id, target_p["id"])

    await check_and_notify_milestones(client, user.id, dex)

    guild = getattr(channel, "guild", None)
    generation = await repository.guild_generation(guild.id if guild else None)

    async def _dm_lister(text: str) -> None:
        try:
            lister = client.get_user(listing["lister_id"]) or await client.fetch_user(listing["lister_id"])
            await lister.send(text)
        except Exception:
            pass

    if offered:
        offered_sp = species_repo.get(offered["species_id"])
        await transfer.apply_transfer_friendship(
            offered_sp.base_friendship if offered_sp else 70, offered["id"], user.id, listing["lister_id"])
        dex2 = await repository.get_pokedex_seen(listing["lister_id"])
        dex2.add(offered["species_id"])
        await repository.set_pokedex_seen(listing["lister_id"], dex2)
        await transfer.auto_add_received_to_team(listing["lister_id"], offered["id"])
        await check_and_notify_milestones(client, listing["lister_id"], dex2)

        offered_name = offered_sp.name if offered_sp else "?"
        article = "n" if offered_name[:1].lower() in "aeiou" else ""
        await _dm_lister(
            i18n.tr(
            lister_lang, "pokemon.gts.sold_for",
            pokemon=pokedisplay(target_p),
            pokemon_id=listing['pokemon_id'],
            article=article,
            offered_name=offered_name)
        )

        await maybe_trigger_trade_evolution(client, target_p["id"], partner_species_id=offered["species_id"], generation=generation)
        await maybe_trigger_trade_evolution(client, offered["id"], partner_species_id=target_p["species_id"], generation=generation)
    else:
        await _dm_lister(i18n.tr(lister_lang, "pokemon.gts.sold", pokemon=pokedisplay(target_p), pokemon_id=listing['pokemon_id']))
        await maybe_trigger_trade_evolution(client, target_p["id"], generation=generation)

    if channel is not None:
        await channel.send(
            i18n.tr(
            public, "pokemon.gts.trade_complete",
            listing_id=listing_id,
            lister_id=listing['lister_id'],
            user_mention=user.mention),
            allowed_mentions=AllowedMentions.none()
        )
    return None


@gts_group.command(name="fulfill", description="Complete a GTS trade")
@describe(listing_id="The GTS listing ID", offer_pokemon="The Pokémon you're offering (if the listing wants one)")
async def gts_fulfill(ctx: Interaction, listing_id: int, offer_pokemon: str | None = None):
    lang = await i18n.get_user_language(ctx.user.id)
    if ctx.user.id in ACTIVE_BATTLES:
        await respond(ctx, i18n.tr(lang, "pokemon.gts.in_battle"), ephemeral=True)
        return
    listing = await repository.get_gts_listing(listing_id)
    if not listing or listing["status"] != "active":
        await respond(ctx, i18n.tr(lang, "pokemon.gts.no_longer_active"), ephemeral=True)
        return
    if listing["lister_id"] == ctx.user.id:
        await respond(ctx, i18n.tr(lang, "pokemon.gts.own_listing"), ephemeral=True)
        return

    offered = None
    if offer_pokemon:
        offered = await resolve_owned_pokemon(ctx, offer_pokemon)
        if not offered or offered["owner_id"] != ctx.user.id:
            await respond(ctx, i18n.tr(lang, "pokemon.gts.no_match_2", offer_pokemon=offer_pokemon), ephemeral=True)
            return
    try:
        want_money = await _fulfillment_cost(ctx.user.id, listing, offered, lang)
    except FulfillError as e:
        await respond(ctx, str(e), ephemeral=True)
        return

    error = await _execute_fulfillment(ctx.client, ctx.channel, ctx.user, listing_id, offered, want_money, lang)
    if error:
        await respond(ctx, error, ephemeral=True)


async def setup(bot) -> None:
    pass
