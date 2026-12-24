from __future__ import annotations

from dataclasses import replace

from collections import defaultdict

from discord import ButtonStyle, Embed, Interaction, SelectOption
from discord.app_commands import Choice, allowed_contexts, autocomplete, choices, describe
from discord.ui import Button, Select, View

from core import i18n
from core.choices import ChoiceSet
from core.text import cmd_mention

from pokemon.commands import repository
from pokemon.commands.display import item_display, pokedisplay
from pokemon.commands.groups import item_group, pokemon_group
from pokemon.commands.milestones import DEX_BALL_UNLOCKS, dex_ball_prices
from pokemon.commands.moveset import get_move_registry, move_display_name
from pokemon.commands.resolve import resolve_owned_pokemon, respond, strip_item_label
from pokemon.dex.form_rules import resolve_held_item_form
from pokemon.dex.learnsets_repo import get_default_repository as get_learnsets
from pokemon.dex.items_repo import (
    item_desc, shop_category_label,
    ARCEUS_PLATES,
    BATTLE_ITEMS,
    CUSTOM_TRAINING_ITEMS,
    EV_BERRIES,
    EV_VITAMINS,
    EVOLUTION_ITEMS,
    FORM_ITEMS,
    GENESECT_DRIVES,
    HELD_ITEMS,
    HOLDABLE_ITEMS,
    MEGA_STONES,
    PLACEHOLDER_EMOJI_ID,
    POKEBALL_DATA,
    POKEBALL_EMOJI,
    SHOP_CATEGORIES,
    TM_EMOJIS,
    TRADE_EVOLUTION_ITEMS
)
from pokemon.dex.tm_shop import compute_tm_shop_moves, tm_price
from pokemon.generations import overlays
from pokemon.generations.ruleset import ALL_GENERATIONS
from pokemon.dex.type_chart import TYPE_ORDER
from pokemon.ui.battle_registry import ACTIVE_BATTLES

BAG_CATEGORIES: list[str] = [c for c, *_ in SHOP_CATEGORIES if c != "TMs"]
TYPE_RANK = { t: i for i, t in enumerate(TYPE_ORDER) }

_tm_pools: dict[int | None, list[str]] = {}


def tm_shop_moves(generation: int | None = None) -> list[str]:
    if generation not in _tm_pools:
        registry = get_move_registry()
        learnsets = get_learnsets().all()
        ruleset = ALL_GENERATIONS.get(generation)
        if ruleset is not None and ruleset.number < 9:
            overlays.ensure_loaded()
            ruleset = ALL_GENERATIONS[generation]
            learnsets = [
                get_learnsets().get(ls.species_id, generation)
                for ls in learnsets if ruleset.species_allowed(ls.species_id)
            ]
            if generation < 7:
                learnsets = [replace(ls, tutor_moves=()) for ls in learnsets]
            _tm_pools[generation] = [
                m for m in compute_tm_shop_moves(learnsets, lambda slug: slug in registry) if ruleset.move_allowed(m)
            ]
        else:
            _tm_pools[generation] = compute_tm_shop_moves(learnsets, lambda slug: slug in registry)
    return _tm_pools[generation]


def _tm_spec(slug: str):
    try:
        return get_move_registry().spec(slug)
    except KeyError:
        return None


def _tm_emoji(spec) -> object:
    return TM_EMOJIS.get(spec.type_name, TM_EMOJIS["Normal"])


def _add_chunked_field(embed: Embed, name: str, lines: list[str]) -> None:
    chunk, size = [], 0
    for line in lines:
        if size + len(line) + 1 > 1000 and chunk:
            embed.add_field(name=name, value="\n".join(chunk), inline=False)
            chunk, size = [], 0
        chunk.append(line)
        size += len(line) + 1
    if chunk:
        embed.add_field(name=name, value="\n".join(chunk), inline=False)


def _bag_category_items(category: str) -> dict[str, dict]:
    if category == "Poké Balls":
        return POKEBALL_DATA
    if category == "Battle Items":
        return BATTLE_ITEMS
    if category == "Held Items":
        return HELD_ITEMS
    if category == "Evolution Items":
        return { **EVOLUTION_ITEMS, **TRADE_EVOLUTION_ITEMS }
    if category == "Training Items":
        return { **EV_VITAMINS, **EV_BERRIES, **CUSTOM_TRAINING_ITEMS }
    if category == "Mega Stones":
        return MEGA_STONES
    if category == "Miscellaneous":
        return {
            **FORM_ITEMS, **{k: HELD_ITEMS[k] for k in ("Blue Orb", "Red Orb", "Griseous Orb")},
            **ARCEUS_PLATES, **GENESECT_DRIVES
        }
    return {}


def _shop_category_items(category: str) -> dict[str, dict]:
    if category == "Poké Balls":
        return { n: d for n, d in POKEBALL_DATA.items() if d.get("price") is not None }
    if category == "Battle Items":
        return { n: d for n, d in BATTLE_ITEMS.items() if d.get("price") is not None }
    if category == "Held Items":
        return {
            n: { **d, "emoji": d.get("emoji", "🎒") }
            for n, d in HELD_ITEMS.items()
            if d.get("price") is not None
        }
    if category == "Evolution Items":
        return {
            n: { **d, "emoji": d.get("emoji", "🔮") }
            for n, d in { **EVOLUTION_ITEMS, **TRADE_EVOLUTION_ITEMS }.items()
        }
    if category == "Training Items":
        merged = {}
        for src, emoji_fallback in ((EV_VITAMINS, "💊"), (EV_BERRIES, "🍒"), (CUSTOM_TRAINING_ITEMS, "🧬")):
            for n, d in src.items():
                merged[n] = { **d, "emoji": d.get("emoji", emoji_fallback) }
        return merged
    if category == "Miscellaneous":
        return {
            **FORM_ITEMS, **{ k: HELD_ITEMS[k] for k in ("Blue Orb", "Red Orb", "Griseous Orb") },
            **ARCEUS_PLATES, **GENESECT_DRIVES
        }
    return {}


def _balls_in_generation(items: dict[str, dict], generation: int | None) -> dict[str, dict]:
    return { n: d for n, d in items.items() if generation is None or d.get("gen", 1) <= generation }


async def _shop_items_for(user_id: int, category: str, generation: int | None = None) -> dict[str, dict]:
    items = _shop_category_items(category)
    if category != "Poké Balls":
        return items
    prices = dex_ball_prices(await repository.get_pokedex_seen(user_id))
    unlocked = { n: { **POKEBALL_DATA[n], "price": price } for n, price in prices.items() }
    balls = { n: unlocked.get(n, d) for n, d in POKEBALL_DATA.items() if n in unlocked or d.get("price") is not None }
    return _balls_in_generation(balls, generation)


async def _usable_mega_stones(user_id: int) -> list[str]:
    owned = await repository.get_user_pokemon(user_id)
    held_counts: dict[str, int] = defaultdict(int)
    for p in owned:
        if p.get("held_item") in MEGA_STONES:
            held_counts[p["held_item"]] += 1

    usable = []
    for name in MEGA_STONES:
        already_have = await repository.get_item_qty(user_id, name) + held_counts.get(name, 0)
        if already_have > 0:
            continue
        usable.append(name)
    return usable


async def held_item_autocomplete(ctx: Interaction, current: str) -> list[Choice[str]]:
    qties = await repository.get_item_qties(ctx.user.id)
    options = []
    current = strip_item_label(current)
    for name in HOLDABLE_ITEMS:
        qty = qties.get(name, 0)
        if qty > 0 and current.lower() in name.lower():
            options.append(Choice(name=f"{name} (×{qty})", value=name))
    return options[:25]


async def _apply_held_item_form(pokemon_id: int, held_item: str | None) -> None:
    p_after = await repository.get_pokemon(pokemon_id)
    if not p_after:
        return
    new_form = resolve_held_item_form(p_after["species_id"], held_item, p_after.get("form"), in_battle=False)
    if new_form != p_after.get("form"):
        await repository.set_pokemon_form(pokemon_id, new_form)


@item_group.command(name="give", description="Give one of your Pokémon an item to hold")
@describe(pokemon="The Pokémon to give the item to (ID, nickname, or species name)", item="The item to give")
@autocomplete(item=held_item_autocomplete)
async def item_give(ctx: Interaction, pokemon: str, item: str):
    lang = await i18n.get_user_language(ctx.user.id)
    if ctx.user.id in ACTIVE_BATTLES:
        await respond(ctx, i18n.tr(lang, "pokemon.item.give_in_battle"), ephemeral=True)
        return
    p = await resolve_owned_pokemon(ctx, pokemon)
    if not p or p["owner_id"] != ctx.user.id:
        await respond(ctx, i18n.tr(lang, "pokemon.item.no_match", pokemon=pokemon), ephemeral=True)
        return
    pokemon_id = p["id"]

    item = strip_item_label(item)
    matched = next((n for n in HOLDABLE_ITEMS if n.lower() == item.lower()), None)
    if not matched:
        await respond(ctx, i18n.tr(lang, "pokemon.item.cant_hold"), ephemeral=True)
        return
    if await repository.get_item_qty(ctx.user.id, matched) <= 0:
        await respond(ctx, i18n.tr(
            lang, "pokemon.item.not_in_bag",
            article='n' if matched[0].lower() in 'aeiou' else '',
            item=item_display(matched)
        ), ephemeral=True)
        return

    current = p.get("held_item")
    if not await repository.consume_item(ctx.user.id, matched, 1):
        await respond(ctx, i18n.tr(
            lang, "pokemon.item.not_in_bag",
            article='n' if matched[0].lower() in 'aeiou' else '',
            item=item_display(matched)
        ), ephemeral=True)
        return
    if current:
        await repository.add_item(ctx.user.id, current, 1)
    await repository.set_held_item(pokemon_id, matched)
    await _apply_held_item_form(pokemon_id, matched)

    await respond(
        ctx, i18n.join_sentences(
            lang, i18n.tr(lang, "pokemon.item.now_holding", pokemon=pokedisplay(p), item=item_display(matched)),
            i18n.tr(lang, "pokemon.item.returned", item=item_display(current)) if current else ""
        ),
        ephemeral=True
    )


@item_group.command(name="take", description="Take the held item back from one of your Pokémon")
@describe(pokemon="The Pokémon to take the item from (ID, nickname, or species name)")
async def item_take(ctx: Interaction, pokemon: str):
    lang = await i18n.get_user_language(ctx.user.id)
    if ctx.user.id in ACTIVE_BATTLES:
        await respond(ctx, i18n.tr(lang, "pokemon.item.take_in_battle"), ephemeral=True)
        return
    p = await resolve_owned_pokemon(ctx, pokemon)
    if not p or p["owner_id"] != ctx.user.id:
        await respond(ctx, i18n.tr(lang, "pokemon.item.no_match", pokemon=pokemon), ephemeral=True)
        return
    pokemon_id = p["id"]

    current = p.get("held_item")

    if not current:
        await respond(ctx, i18n.tr(lang, "pokemon.item.not_holding", pokemon=pokedisplay(p)), ephemeral=True)
        return
    await repository.add_item(ctx.user.id, current, 1)
    await repository.set_held_item(pokemon_id, None)
    await _apply_held_item_form(pokemon_id, None)
    await respond(ctx, i18n.tr(lang, "pokemon.item.took", item=item_display(current), pokemon=pokedisplay(p)), ephemeral=True)


CATEGORY = ChoiceSet(( "Poké Balls", "Battle Items", "Held Items", "Evolution Items", "TMs", "Training Items", "Mega Stones", "Miscellaneous" ))


@pokemon_group.command(name="bag", description="View the items in your bag")
@describe(category="Only show one category (leave blank to show everything you own)")
@choices(category=CATEGORY.choices)
async def pokemon_bag(ctx: Interaction, category: str | None = None):
    lang = await i18n.get_user_language(ctx.user.id)
    qties = await repository.get_item_qties(ctx.user.id)
    owned = {name: qty for name, qty in qties.items() if qty > 0}
    if not owned:
        await ctx.response.send_message(i18n.tr(lang, "pokemon.item.bag_empty"), ephemeral=True)
        return

    cat_value = CATEGORY.resolve(category)
    embed = Embed(title=i18n.tr(lang, "pokemon.item.bag_title", user=ctx.user.display_name), color=0xF52754)
    shown_any = False
    for cat in ([cat_value] if cat_value else BAG_CATEGORIES):
        cat_items = _bag_category_items(cat)
        lines = [
            f"**{cat_items[name].get('emoji', '❔')} {name}** ×{qty}"
            for name, qty in sorted(owned.items()) if name in cat_items and qty > 0
        ]
        if not lines:
            continue
        shown_any = True
        _add_chunked_field(embed, shop_category_label(cat, lang), lines)

    if not cat_value or cat_value == "TMs":
        tm_owned = {n: q for n, q in owned.items() if n.startswith("TM: ")}
        if tm_owned:
            shown_any = True
            tm_lines = []
            for n, q in sorted(tm_owned.items()):
                spec = _tm_spec(n[4:])
                tm_lines.append(f"**{_tm_emoji(spec) if spec else '·'} {move_display_name(n[4:])}** ×{q}")
            _add_chunked_field(embed, shop_category_label("TMs", lang), tm_lines)

    if not shown_any:
        msg = i18n.tr(lang, "pokemon.item.none_in_category", category=i18n.tr(lang, "pokemon.item.category_in_sentence." + cat_value.lower().replace("é", "e").replace(" ", "_"))) if cat_value else i18n.tr(lang, "pokemon.item.bag_empty")
        await ctx.response.send_message(msg, ephemeral=True)
        return

    balance = await repository.get_pokedollars(ctx.user.id)
    embed.set_footer(text=i18n.tr(lang, "pokemon.item.balance", balance=balance))
    await ctx.response.send_message(embed=embed, ephemeral=True)


class ShopView(View):
    def __init__(self, user_id: int, lang: str = i18n.DEFAULT_LANGUAGE, generation: int | None = None):
        super().__init__(timeout=None)
        self.user_id = user_id
        self.lang = lang
        self.generation = generation
        self.category: str | None = None
        self.tm_type: str | None = None
        self.page = 0
        self.purchase_log: list[list] = []
        self._show_categories()

    async def interaction_check(self, ctx: Interaction) -> bool:
        lang = await i18n.get_user_language(ctx.user.id)
        if ctx.user.id != self.user_id:
            await ctx.response.send_message(i18n.tr(lang, "pokemon.item.not_your_shop"), ephemeral=True)
            return False
        return True

    def _log_purchase(self, display: str, price: int) -> None:
        if self.purchase_log and self.purchase_log[-1][0] == display:
            self.purchase_log[-1][1] += 1
            self.purchase_log[-1][2] += price
        else:
            self.purchase_log.append([display, 1, price])

    def _log_content(self) -> str | None:
        if not self.purchase_log:
            return None
        lines = []
        for display, count, total_price in self.purchase_log[-10:]:
            if count > 1:
                lines.append(i18n.tr(self.lang, "pokemon.item.bought_many", display=display, count=count, total_price=total_price))
            else:
                lines.append(i18n.tr(self.lang, "pokemon.item.bought_one", display=display, total_price=total_price))
        return "\n".join(lines)

    async def render_embed(self) -> Embed:
        balance = await repository.get_pokedollars(self.user_id)
        embed = Embed(title=i18n.tr(self.lang, "pokemon.item.shop_title"), color=0xF7B71E, description=i18n.tr(self.lang, "pokemon.item.shop_intro"))
        if self.category == "Poké Balls":
            unlocked = dex_ball_prices(await repository.get_pokedex_seen(self.user_id))
            locked = [
                f"{POKEBALL_EMOJI[n]} **{n}** — {i18n.tr(self.lang, 'pokemon.shop.requirement.' + n.lower().replace(' ', '_'))}" for n in DEX_BALL_UNLOCKS
                if n not in unlocked and n in _balls_in_generation(POKEBALL_DATA, self.generation)
            ]
            if locked:
                embed.add_field(name=i18n.tr(self.lang, "pokemon.item.locked"), value="\n".join(locked), inline=False)
        embed.set_footer(text=i18n.tr(self.lang, "pokemon.item.your_balance", balance=balance))
        return embed

    def _show_categories(self):
        self.clear_items()
        sel = Select(placeholder=i18n.tr(self.lang, "pokemon.item.browse"), options=[
            SelectOption(label=shop_category_label(c, self.lang), value=c, emoji=emoji)
            for c, emoji, _ in SHOP_CATEGORIES
        ])
        sel.callback = self._on_category
        self.add_item(sel)

    def _back_button(self) -> Button:
        back = Button(label=i18n.tr(self.lang, "pokemon.item.back"), style=ButtonStyle.gray, emoji="↩️")

        async def _cb(ctx: Interaction):
            self.page = 0
            self.tm_type = None
            self._show_categories()
            await ctx.response.edit_message(content=self._log_content(), embed=await self.render_embed(), view=self)

        back.callback = _cb
        return back

    def _add_pager(self, total_pages: int):
        prev_btn = Button(label="◀", style=ButtonStyle.gray, disabled=self.page <= 0)
        next_btn = Button(label="▶", style=ButtonStyle.gray, disabled=self.page >= total_pages - 1)

        async def _prev(ctx: Interaction):
            self.page -= 1
            await self._render_category(ctx)

        async def _next(ctx: Interaction):
            self.page += 1
            await self._render_category(ctx)

        prev_btn.callback, next_btn.callback = _prev, _next
        self.add_item(prev_btn)
        self.add_item(next_btn)

    async def _on_category(self, ctx: Interaction):
        self.category = ctx.data["values"][0]
        self.page = 0
        await self._render_category(ctx)

    async def _render_category(self, ctx: Interaction):
        if self.category == "Mega Stones":
            await self._render_mega_stones(ctx)
            return
        if self.category == "TMs":
            await self._render_tms(ctx)
            return

        items = await _shop_items_for(self.user_id, self.category, self.generation)
        names = list(items.keys())
        pages = [names[i:i + 24] for i in range(0, len(names), 24)] or [[]]
        page = pages[min(self.page, len(pages) - 1)]
        self.clear_items()
        options = [
            SelectOption(
                label=n[:25], value=n,
                description=f"{item_desc(items[n], self.lang)} \u200b · \u200b ₽{items[n]['price']:,}"[:100],
                emoji=items[n].get("emoji", "🛍️")
            ) for n in page
        ] or [SelectOption(label=i18n.tr(self.lang, "pokemon.item.nothing_here"), value="__none__")]
        sel = Select(placeholder=i18n.tr(self.lang, "pokemon.item.buy_from", category=shop_category_label(self.category or "", self.lang)), options=options)
        sel.callback = self._buy_simple
        self.add_item(sel)
        if len(pages) > 1:
            self._add_pager(len(pages))
        self.add_item(self._back_button())
        await ctx.response.edit_message(content=self._log_content(), embed=await self.render_embed(), view=self)

    async def _render_mega_stones(self, ctx: Interaction):
        usable = await _usable_mega_stones(self.user_id)
        self.clear_items()
        if not usable:
            self.add_item(self._back_button())
            await ctx.response.edit_message(
                content=(self._log_content() or "") + "\n" + i18n.tr(self.lang, "pokemon.item.all_mega"),
                embed=await self.render_embed(), view=self
            )
            return
        pages = [usable[i:i + 24] for i in range(0, len(usable), 24)]
        page = pages[min(self.page, len(pages) - 1)]
        options = [
            SelectOption(
                label=name[:25], value=name, description=f"₽{MEGA_STONES[name]['price']:,}"[:100],
                emoji=MEGA_STONES[name].get("emoji", "💎")
            ) for name in page
        ]
        sel = Select(placeholder=i18n.tr(self.lang, "pokemon.item.choose_mega"), options=options)
        sel.callback = self._buy_simple
        self.add_item(sel)
        if len(pages) > 1:
            self._add_pager(len(pages))
        self.add_item(self._back_button())
        await ctx.response.edit_message(content=self._log_content(), embed=await self.render_embed(), view=self)

    async def _render_tms(self, ctx: Interaction):
        pool = tm_shop_moves(self.generation)
        self.clear_items()
        if not pool:
            self.add_item(self._back_button())
            await ctx.response.edit_message(
                content=(self._log_content() or "")
                + "\n" + i18n.tr(self.lang, "pokemon.item.tms_unavailable"),
                embed=await self.render_embed(), view=self
            )
            return

        by_type: dict[str, list[str]] = {}
        for mv in pool:
            by_type.setdefault(_tm_spec(mv).type_name, []).append(mv)

        if self.tm_type not in by_type:
            self.tm_type = None
            options = [
                SelectOption(label=t, value=t, emoji=TM_EMOJIS.get(t, TM_EMOJIS["Normal"]))
                for t in sorted(by_type, key=lambda t: (TYPE_RANK.get(t, len(TYPE_ORDER)), t))
            ]
            sel = Select(placeholder=i18n.tr(self.lang, "pokemon.item.choose_tm_type"), options=options)

            async def _pick_type(ctx2: Interaction):
                self.tm_type = ctx2.data["values"][0]
                self.page = 0
                await self._render_tms(ctx2)

            sel.callback = _pick_type
            self.add_item(sel)
            self.add_item(self._back_button())
            await ctx.response.edit_message(content=self._log_content(), embed=await self.render_embed(), view=self)
            return

        moves_of_type = by_type[self.tm_type]
        pages = [moves_of_type[i:i + 24] for i in range(0, len(moves_of_type), 24)]
        page = pages[min(self.page, len(pages) - 1)]
        options = []
        for mv in page:
            spec = _tm_spec(mv)
            options.append(SelectOption(
                label=spec.display_name[:25], value=mv,
                description=(
                    f"{spec.type_name} \u200b · \u200b {spec.category.value.title()} \u200b · \u200b "
                    f"{spec.base_power or '—'} BP \u200b · \u200b ₽{tm_price(spec):,}"
                )[:100],
                emoji=_tm_emoji(spec)))
        sel = Select(placeholder=i18n.tr(self.lang, "pokemon.item.choose_tm", tm_type=self.tm_type), options=options)
        sel.callback = self._buy_tm
        self.add_item(sel)
        if len(pages) > 1:
            self._add_pager(len(pages))
        back = Button(label=i18n.tr(self.lang, "pokemon.item.back"), style=ButtonStyle.gray, emoji="↩️")

        async def _back_types(ctx2: Interaction):
            self.tm_type = None
            self.page = 0
            await self._render_tms(ctx2)

        back.callback = _back_types
        self.add_item(back)
        await ctx.response.edit_message(content=self._log_content(), embed=await self.render_embed(), view=self)

    async def _buy_simple(self, ctx: Interaction):
        lang = await i18n.get_user_language(ctx.user.id)
        item_name = ctx.data["values"][0]
        if item_name == "__none__":
            await ctx.response.defer()
            return
        d = MEGA_STONES.get(item_name) if self.category == "Mega Stones" else (await _shop_items_for(self.user_id, self.category, self.generation)).get(item_name)
        if not d:
            await ctx.response.send_message(i18n.tr(lang, "pokemon.item.item_gone"), ephemeral=True)
            return
        price = d["price"]
        balance = await repository.get_pokedollars(self.user_id)
        if balance < price:
            await ctx.response.send_message(i18n.tr(lang, "pokemon.item.need_money", price=price, balance=balance), ephemeral=True)
            return
        if not await repository.spend_pokedollars(self.user_id, price):
            await ctx.response.send_message(i18n.tr(lang, "pokemon.item.need_money", price=price, balance=await repository.get_pokedollars(self.user_id)), ephemeral=True)
            return
        await repository.add_item(self.user_id, item_name, 1)
        emoji = d.get("emoji", "❔")
        self._log_purchase(f"{emoji} {item_name}", price)
        await ctx.response.edit_message(content=self._log_content(), embed=await self.render_embed(), view=self)

    async def _buy_tm(self, ctx: Interaction):
        lang = await i18n.get_user_language(ctx.user.id)
        move_name = ctx.data["values"][0]
        spec = _tm_spec(move_name)
        if spec is None or move_name not in tm_shop_moves(self.generation):
            await ctx.response.send_message(i18n.tr(lang, "pokemon.item.tm_gone"), ephemeral=True)
            return
        price = tm_price(spec)
        balance = await repository.get_pokedollars(self.user_id)
        if balance < price:
            await ctx.response.send_message(i18n.tr(lang, "pokemon.item.need_money", price=price, balance=balance), ephemeral=True)
            return
        if not await repository.spend_pokedollars(self.user_id, price):
            await ctx.response.send_message(i18n.tr(lang, "pokemon.item.need_money", price=price, balance=await repository.get_pokedollars(self.user_id)), ephemeral=True)
            return
        await repository.add_item(self.user_id, f"TM: {move_name}", 1)
        self._log_purchase(f"{_tm_emoji(spec)} {spec.display_name} (TM)", price)
        await ctx.response.edit_message(
            content=(self._log_content() or "") + "\n" + i18n.tr(self.lang, "pokemon.item.teach_hint", command=cmd_mention('pokemon item use')),
            embed=await self.render_embed(), view=self
        )


@pokemon_group.command(name="shop", description="Browse and buy items for your Pokémon journey")
@allowed_contexts(guilds=True, dms=True, private_channels=True)
async def pokemon_shop(ctx: Interaction):
    lang = await i18n.get_user_language(ctx.user.id)
    if ctx.user.id in ACTIVE_BATTLES:
        await ctx.response.send_message(i18n.tr(lang, "pokemon.item.shop_in_battle"), ephemeral=True)
        return
    view = ShopView(ctx.user.id, lang, await repository.guild_generation(ctx.guild_id))
    await ctx.response.send_message(embed=await view.render_embed(), view=view, ephemeral=True)


async def setup(bot) -> None:
    pass
