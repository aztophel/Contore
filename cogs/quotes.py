from __future__ import annotations

import asyncio
import json
import re
import time
from collections import OrderedDict
from dataclasses import replace
from datetime import datetime, timezone
from io import BytesIO
from typing import Any

import discord
from discord import ButtonStyle, Color, File, Interaction, Message, SelectOption, StickerFormatType, app_commands
from discord.app_commands import ContextMenu, Group, allowed_contexts, allowed_installs, describe
from discord.ext import commands
from discord.ui import Button, Select, View

import core.db as db
from core.choices import ChoiceSet
from core import i18n
from core.attachments import persist_attachment
from core.discord_utils import ALL, ALL_INSTALLS
from core.imaging import fetch_image_bytes
from core.quotes import ALIGNS, FONTS, FONT_LABELS, LIMITS, PALETTES, SIZES, QuoteData, QuoteStyle, ensure_fonts, font_available, icon, render_quote

VIEW_SORT = ChoiceSet(("Date Added", "Display Name (Alphabetical)", "Username (Alphabetical)", "Account ID"))
VIEW_ORDER = ChoiceSet(("Descending", "Ascending"))
VIEW_FILTER = ChoiceSet(("Before Date", "After Date", "From User", "From Server"))

MAX_CHARS = 1200
LINK_RE = re.compile(r"discord(?:app)?\.com/channels/(@me|\d+)/(\d+)/(\d+)")
COOLDOWN = 4.0

_WORDS: dict[str, tuple[str, Any]] = {}
for _t in ("dark", "light", "transparent"):
    _WORDS[_t] = ("theme", _t)
for _k in PALETTES:
    _WORDS[_k] = ("palette", _k)

_WORDS.update({
    "colour": ("palette", "color"),
    "colours": ("palette", "color"),
    "colors": ("palette", "color"),
    "grey": ("palette", "bw"),
    "gray": ("palette", "bw"),
    "blackwhite": ("palette", "bw"),
    "inverted": ("palette", "invert")
})

for _f in FONTS:
    _WORDS[_f] = ("font", _f)

_WORDS.update({
    "bold": ("bold", True), "nobold": ("bold", False), "italic": ("italic", True), "noitalic": ("italic", False),
    "left": ("avatar", "left"), "right": ("avatar", "right"),
    "center": ("align", "center"), "centre": ("align", "center"),
    "textleft": ("align", "left"), "textright": ("align", "right"), "flip": ("flip", True), "background": ("avatar", "background"),
    "bg": ("avatar", "background"), "noavatar": ("avatar", "none"), "handle": ("show_handle", True),
    "nohandle": ("show_handle", False), "time": ("show_time", True), "date": ("show_time", True),
    "notime": ("show_time", False), "watermark": ("watermark", True), "nowatermark": ("watermark", False)
})
for _s in SIZES:
    _WORDS[_s] = ("size", _s)


def parse_options(tokens: list[str], style: QuoteStyle) -> QuoteStyle | None:
    style = replace(style)
    for tok in tokens:
        hit = _WORDS.get(tok.lower().strip(",.!"))
        if hit is None:
            return None
        key, value = hit
        if key == "flip":
            style.avatar = "right" if style.avatar == "left" else "left"
        else:
            setattr(style, key, value)
    return style.clamped()


_MD_PAIRS = [
    (re.compile(r"\|\|(.+?)\|\|", re.S), "[spoiler]"),
    (re.compile(r"\*\*(.+?)\*\*", re.S), r"\1"),
    (re.compile(r"__(.+?)__", re.S), r"\1"),
    (re.compile(r"~~(.+?)~~", re.S), r"\1"),
    (re.compile(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", re.S), r"\1"),
    (re.compile(r"(?<![\w])_(?!\s)(.+?)(?<!\s)_(?![\w])", re.S), r"\1"),
    (re.compile(r"`+([^`]+)`+"), r"\1")
]


def clean_text(text: str) -> str:
    for pat, rep in _MD_PAIRS:
        text = pat.sub(rep, text)
    text = re.sub(r"^(?:-# |#{1,3} |> |>>> )", "", text, flags=re.M)
    text = re.sub(r"https?://\S+", "", text).strip() if re.search(r"\w", re.sub(r"https?://\S+", "", text)) else text
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if len(text) > MAX_CHARS:
        text = text[:MAX_CHARS].rstrip() + "…"
    return text


def message_text(msg: Message) -> str:
    text = msg.clean_content or ""
    if not text.strip():
        snaps = getattr(msg, "message_snapshots", None) or []
        for snap in snaps:
            if getattr(snap, "content", None):
                text = snap.content
                break
    if not text.strip():
        for e in msg.embeds:
            if e.description:
                text = e.description
                break
    return clean_text(text)


def _step(value: float, delta: float, lo: float, hi: float) -> float:
    return round(max(lo, min(hi, value + delta)), 2)


async def _persist_message_snapshot(bot: commands.Bot, message: Message) -> list[dict]:
    snapshot: list[dict] = []

    async def _snap_one(msg: Message, prefix: str = "", color: Color = Color(0x2B2D31)) -> dict:
        content = msg.system_content
        files_meta = []
        image_url = None
        extra_images = []

        if msg.attachments:
            for attachment in msg.attachments:
                try:
                    url = await persist_attachment(bot, attachment)
                except Exception:
                    url = attachment.url
                if attachment.content_type and attachment.content_type.startswith("image/"):
                    if image_url is None:
                        image_url = url
                    else:
                        extra_images.append(url)
                else:
                    files_meta.append({
                        "url": url, "filename": attachment.filename,
                        "spoiler": attachment.is_spoiler(), "description": attachment.description
                    })

        if msg.stickers:
            for sticker in msg.stickers:
                if sticker.format is StickerFormatType.apng:
                    content += f"\n*Sent a sticker: {sticker.name}*"
                elif image_url is None:
                    image_url = sticker.url
                else:
                    extra_images.append(sticker.url)

        return {
            "type": "primary",
            "author_name": f"{prefix}{msg.author.display_name}{' 🤖' if msg.author.bot or msg.author.system else ''}",
            "author_icon": msg.author.display_avatar.url if msg.author.display_avatar else None,
            "jump_url": msg.jump_url,
            "content": content,
            "image_url": image_url,
            "extra_images": extra_images,
            "color": color.value,
            "timestamp": msg.created_at.isoformat(),
            "files": files_meta
        }

    if message.reference and message.reference.message_id:
        try:
            ref_message = message.reference.cached_message or await message.channel.fetch_message(message.reference.message_id)
            snapshot.append(await _snap_one(ref_message, prefix="Replying to "))
        except Exception:
            pass

    snapshot.append(await _snap_one(message, color=Color(0xEEE2A0)))

    for e in message.embeds:
        if e.type == "rich" or not e.url:
            snapshot.append({"type": "raw_embed", "data": e.to_dict()})

    return snapshot


class QuotePanel(View):
    def __init__(self, cog: QuotesCog, owner_id: int, data: QuoteData, avatar: bytes | None, style: QuoteStyle, lang: str = i18n.DEFAULT_LANGUAGE, source: Message | None = None):
        super().__init__(timeout=900)
        self.cog, self.owner_id, self.data, self.avatar, self.style = cog, owner_id, data, avatar, style
        self.lang = lang
        self.source = source
        self.page = "style"
        self.message: Message | None = None
        self.rebuild()

    def _t(self, key: str, **fmt: Any) -> str:
        return i18n.tr(self.lang, f"quote.panel.{key}", **fmt)

    def rebuild(self) -> None:
        self.clear_items()
        s, t = self.style, self._t
        if self.page == "style":
            self._add_button(0, "sun", None, lambda i: self._toggle_theme(i), s.theme == "light")
            self._add_button(0, "wheel", None, lambda i: self._toggle_color(i), s.palette != "bw")
            self._add_button(0, "cycle", None, lambda i: self._flip(i), s.avatar == "right")
            self._add_button(0, "bold", None, lambda i: self._set(i, bold=not s.bold), s.bold)
            self._add_button(0, "adjust", None, lambda i: self._goto(i, "adjust"), False)
            fonts = Select(placeholder=t("font"), row=1, options=[
                SelectOption(label=FONT_LABELS[k], value=k, default=k == s.font)
                for k in FONTS if font_available(k)
            ])
            fonts.callback = self._on_font(fonts)
            self.add_item(fonts)

            pals = Select(placeholder=t("colors"), row=2, options=[
                SelectOption(label=t(f"palette.{k}"), value=k, default=k == s.palette, emoji=icon(f"pal_{k}"))
                for k in PALETTES])
            pals.callback = self._on_palette(pals)
            self.add_item(pals)
            self._add_button(3, "trash", t("remove"), self._remove, False, style=ButtonStyle.danger)
            if self.source is not None:
                self._add_button(3, "save", t("save"), self._save, False)
            self._add_button(3, None, t("size", size=t(f"sizes.{s.size}")), self._cycle_size, False)
            self._add_button(3, None, t("default"), self._set_default, False)
        else:
            self._add_button(0, None, t("brightness_down"), lambda i: self._set(i, brightness=_step(s.brightness, -0.1, *LIMITS["brightness"])), False)
            self._add_button(0, None, t("brightness_up"), lambda i: self._set(i, brightness=_step(s.brightness, 0.1, *LIMITS["brightness"])), False)
            self._add_button(0, None, t("contrast_down"), lambda i: self._set(i, contrast=_step(s.contrast, -0.1, *LIMITS["contrast"])), False)
            self._add_button(0, None, t("contrast_up"), lambda i: self._set(i, contrast=_step(s.contrast, 0.1, *LIMITS["contrast"])), False)
            self._add_button(0, None, t("back"), lambda i: self._goto(i, "style"), False, style=ButtonStyle.primary)
            self._add_button(1, None, t("saturation_down"), lambda i: self._set(i, saturation=_step(s.saturation, -0.15, *LIMITS["saturation"])), False)
            self._add_button(1, None, t("saturation_up"), lambda i: self._set(i, saturation=_step(s.saturation, 0.15, *LIMITS["saturation"])), False)
            self._add_button(1, None, t("blur_down"), lambda i: self._set(i, blur=int(_step(s.blur, -1, *LIMITS["blur"]))), False)
            self._add_button(1, None, t("blur_up"), lambda i: self._set(i, blur=int(_step(s.blur, 1, *LIMITS["blur"]))), False)
            self._add_button(1, None, t("reset"), self._reset_adjust, False, style=ButtonStyle.danger)
            self._add_button(2, None, t("text_down"), lambda i: self._set(i, scale=_step(s.scale, -0.1, *LIMITS["scale"])), False)
            self._add_button(2, None, t("text_up"), lambda i: self._set(i, scale=_step(s.scale, 0.1, *LIMITS["scale"])), False)
            self._add_button(2, None, t("fade_down"), lambda i: self._set(i, fade=int(_step(s.fade, -10, *LIMITS["fade"]))), False)
            self._add_button(2, None, t("fade_up"), lambda i: self._set(i, fade=int(_step(s.fade, 10, *LIMITS["fade"]))), False)
            self._add_button(2, None, t("align", align=t(f"aligns.{s.align}")), self._cycle_align, False)
            layout = Select(placeholder=t("portrait"), row=3, options=[
                SelectOption(label=t("portrait_left"), value="left", default=s.avatar == "left"),
                SelectOption(label=t("portrait_right"), value="right", default=s.avatar == "right"),
                SelectOption(label=t("portrait_background"), value="background", default=s.avatar == "background"),
                SelectOption(label=t("portrait_none"), value="none", default=s.avatar == "none")
            ])
            layout.callback = self._on_layout(layout)
            self.add_item(layout)
            details = Select(placeholder=t("details"), row=4, min_values=0, max_values=4, options=[
                SelectOption(label=t("show_handle"), value="show_handle", default=s.show_handle),
                SelectOption(label=t("show_date"), value="show_time", default=s.show_time),
                SelectOption(label=t("italic"), value="italic", default=s.italic),
                SelectOption(label=t("watermark"), value="watermark", default=s.watermark)
            ])
            details.callback = self._on_details(details)
            self.add_item(details)

    def _add_button(self, row: int, emoji_name: str | None, label: str | None, handler, active: bool, *,
                    style: ButtonStyle | None = None) -> None:
        btn = Button(label=label, emoji=icon(emoji_name) if emoji_name else None, row=row,
                     style=style or (ButtonStyle.primary if active else ButtonStyle.secondary))

        async def callback(interaction: Interaction, h=handler):
            await h(interaction)

        btn.callback = callback
        self.add_item(btn)

    async def interaction_check(self, interaction: Interaction) -> bool:
        if interaction.user.id == self.owner_id:
            return True
        await interaction.response.send_message(await i18n.t(interaction.user.id, "quote.not_yours"), ephemeral=True)
        return False

    async def on_timeout(self) -> None:
        if self.message is not None:
            try:
                await self.message.edit(view=None)
            except discord.HTTPException:
                pass

    async def refresh(self, interaction: Interaction) -> None:
        await interaction.response.defer()
        png = await self.cog.render(self.data, self.style, self.avatar)
        self.rebuild()
        await interaction.edit_original_response(attachments=[File(BytesIO(png), "quote.png")], view=self)

    async def _set(self, interaction: Interaction, **changes: Any) -> None:
        self.style = replace(self.style, **changes).clamped()
        await self.refresh(interaction)

    async def _goto(self, interaction: Interaction, page: str) -> None:
        self.page = page
        self.rebuild()
        await interaction.response.edit_message(view=self)

    async def _toggle_theme(self, i: Interaction) -> None:
        await self._set(i, theme="dark" if self.style.theme == "light" else "light")

    async def _toggle_color(self, i: Interaction) -> None:
        await self._set(i, palette="bw" if self.style.palette != "bw" else "color")

    async def _flip(self, i: Interaction) -> None:
        mode = {"left": "right", "right": "left"}.get(self.style.avatar, "left")
        await self._set(i, avatar=mode)

    def _on_font(self, select: Select):
        async def cb(i: Interaction):
            await self._set(i, font=select.values[0])
        return cb

    def _on_palette(self, select: Select):
        async def cb(i: Interaction):
            await self._set(i, palette=select.values[0])
        return cb

    def _on_layout(self, select: Select):
        async def cb(i: Interaction):
            await self._set(i, avatar=select.values[0])
        return cb

    def _on_details(self, select: Select):
        async def cb(i: Interaction):
            chosen = set(select.values)
            await self._set(i, show_handle="show_handle" in chosen, show_time="show_time" in chosen, italic="italic" in chosen, watermark="watermark" in chosen)
        return cb

    async def _cycle_size(self, i: Interaction) -> None:
        names = list(SIZES)
        await self._set(i, size=names[(names.index(self.style.size) + 1) % len(names)])

    async def _cycle_align(self, i: Interaction) -> None:
        await self._set(i, align=ALIGNS[(ALIGNS.index(self.style.align) + 1) % len(ALIGNS)])

    async def _reset_adjust(self, i: Interaction) -> None:
        d = QuoteStyle()
        await self._set(i, brightness=d.brightness, contrast=d.contrast, saturation=d.saturation, blur=d.blur, scale=d.scale, fade=d.fade)

    async def _set_default(self, i: Interaction) -> None:
        await self.cog.save_prefs(i.user.id, self.style)
        await i.response.send_message(await i18n.t(i.user.id, "quote.default_saved"), ephemeral=True)

    async def _remove(self, i: Interaction) -> None:
        target = i.message
        try:
            if target is not None:
                await target.delete()
            self.stop()
        except discord.HTTPException:
            await i.response.send_message(await i18n.t(i.user.id, "quote.remove_failed"), ephemeral=True)
            return
        if not i.response.is_done():
            await i.response.defer()

    async def _save(self, i: Interaction) -> None:
        src = self.source
        if src is None or src.guild is None:
            await i.response.send_message(await i18n.t(i.user.id, "quote.save_server_only"), ephemeral=True)
            return
        await i.response.defer(ephemeral=True)
        snapshot = await _persist_message_snapshot(self.cog.bot, src)
        await db.db_add_quote(
            i.user.id, src.author.id, src.guild.id, src.channel.id, src.id,
            message_text(src) or src.system_content,
            src.created_at.strftime("%Y-%m-%d %H:%M:%S.%f"),
            datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f"),
            snapshot=snapshot
        )
        await i.followup.send(await i18n.t(i.user.id, "quote.saved", author=src.author.mention), ephemeral=True)


class QuotePageMessage(View):
    def __init__(self, cog: QuotesCog, quotes: list[dict], user_id: int, index: int = 0, timeout: float | None = None):
        super().__init__(timeout=timeout)
        self.cog = cog
        self.quotes = quotes
        self.images: list[bytes | None] = [None] * len(quotes)
        self.user_id = user_id
        self.current_page = index

        self.left_button = Button(label="◀", style=ButtonStyle.gray)
        self.idx = Button(style=ButtonStyle.gray, disabled=True)
        self.right_button = Button(label="▶", style=ButtonStyle.gray)
        self.remove_quote_button = Button(label="X", style=ButtonStyle.red)
        self.left_button.callback = self.left
        self.right_button.callback = self.right
        self.remove_quote_button.callback = self.remove_quote
        self.add_item(self.left_button)
        self.add_item(self.idx)
        self.add_item(self.right_button)
        self.add_item(self.remove_quote_button)
        self._sync_buttons()

    def _sync_buttons(self) -> None:
        self.left_button.disabled = self.current_page <= 0
        self.right_button.disabled = self.current_page >= len(self.quotes) - 1
        self.idx.label = str(self.current_page + 1)

    async def image(self) -> File:
        i = self.current_page
        if self.images[i] is None:
            self.images[i] = await self.cog.render_saved(self.user_id, self.quotes[i])
        return File(BytesIO(self.images[i]), "quote.png")

    async def update_buttons(self, ctx: Interaction):
        self._sync_buttons()
        await ctx.response.defer()
        await ctx.edit_original_response(attachments=[await self.image()], view=self)

    async def left(self, ctx: Interaction):
        if self.current_page >= 1:
            self.current_page -= 1
            await self.update_buttons(ctx)
        else:
            await ctx.response.defer()

    async def right(self, ctx: Interaction):
        if self.current_page < len(self.quotes) - 1:
            self.current_page += 1
            await self.update_buttons(ctx)
        else:
            await ctx.response.defer()

    async def remove_quote(self, ctx: Interaction):
        if ctx.user.id != self.user_id:
            await ctx.response.send_message(f"You can't remove quotes from <@{self.user_id}>'s quotebook.", ephemeral=True)
            return
        removed = self.quotes.pop(self.current_page)
        self.images.pop(self.current_page)
        await db.db_remove_quote(self.user_id, removed["id"])
        if not self.quotes:
            self.stop()
            await ctx.response.edit_message(content="You removed your last quote.", attachments=[], view=None)
            return
        self.current_page = max(0, self.current_page - 1)
        await self.update_buttons(ctx)

    async def on_timeout(self) -> None:
        for item in self.children:
            item.disabled = True


class QuotesCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._prefs: dict[int, QuoteStyle] = {}
        self._avatars: OrderedDict[str, bytes | None] = OrderedDict()
        self._last: dict[int, float] = {}
        self._tasks: set[asyncio.Task] = set()
        self.menu = ContextMenu(name="Make it a Quote", callback=self.make_quote_menu, allowed_contexts=ALL, allowed_installs=ALL_INSTALLS)
        bot.tree.add_command(self.menu)

    async def cog_load(self) -> None:
        task = asyncio.create_task(self._prepare_assets())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def cog_unload(self) -> None:
        self.bot.tree.remove_command(self.menu.name, type=self.menu.type)
        for t in list(self._tasks):
            t.cancel()
    
    quotes_group = Group(name="quotes", description=".", allowed_contexts=ALL, allowed_installs=ALL_INSTALLS)

    async def _prepare_assets(self) -> None:
        try:
            await ensure_fonts()
        except Exception as exc:
            print(f"[quote] asset setup failed: {exc!r}")

    async def load_prefs(self, user_id: int) -> QuoteStyle:
        if user_id in self._prefs:
            return replace(self._prefs[user_id])
        style = QuoteStyle()
        try:
            stored = await db.db_get_quote_prefs(user_id)
            if stored:
                style = QuoteStyle.from_json(stored)
        except Exception:
            pass
        self._prefs[user_id] = style
        return replace(style)

    async def save_prefs(self, user_id: int, style: QuoteStyle) -> None:
        self._prefs[user_id] = replace(style)
        await db.db_set_quote_prefs(user_id, style.to_json())

    async def render(self, data: QuoteData, style: QuoteStyle, avatar: bytes | None) -> bytes:
        try:
            return await asyncio.wait_for(asyncio.to_thread(render_quote, data, style, avatar, emoji=True), 8)
        except asyncio.TimeoutError:
            return await asyncio.to_thread(render_quote, data, style, avatar, emoji=False)

    async def avatar_bytes(self, user: discord.abc.User) -> bytes | None:
        asset = user.display_avatar
        try:
            url = asset.replace(size=512, format="png").url
        except Exception:
            url = asset.url
        if url in self._avatars:
            self._avatars.move_to_end(url)
            return self._avatars[url]
        data = await fetch_image_bytes(url, timeout=6)
        self._avatars[url] = data
        while len(self._avatars) > 64:
            self._avatars.popitem(last=False)
        return data

    async def render_saved(self, viewer_id: int, row: dict) -> bytes:
        snapshot = json.loads(row["snapshot"]) if row.get("snapshot") else []
        entry = next((e for e in reversed(snapshot) if e.get("type") == "primary"), {})
        try:
            user = self.bot.get_user(row["author_id"]) or await self.bot.fetch_user(row["author_id"])
        except discord.HTTPException:
            user = None
        if user is not None:
            name, handle, avatar = user.display_name, user.name, await self.avatar_bytes(user)
        else:
            name, handle = entry.get("author_name") or "Unknown", ""
            avatar = await fetch_image_bytes(entry["author_icon"], timeout=6) if entry.get("author_icon") else None
        try:
            timestamp = datetime.strptime(row["created_at"], "%Y-%m-%d %H:%M:%S.%f").replace(tzinfo=timezone.utc)
        except (TypeError, ValueError):
            timestamp = None
        text = clean_text(row.get("content") or entry.get("content") or "") or "(no text)"
        data = QuoteData(text=text, author=name, handle=handle, timestamp=timestamp)
        return await self.render(data, await self.load_prefs(viewer_id), avatar)

    async def build(self, user_id: int, msg: Message, style: QuoteStyle) -> tuple[QuotePanel, bytes] | str:
        lang = await i18n.get_user_language(user_id)
        text = message_text(msg)
        if not text:
            return i18n.tr(lang, "quote.no_text")
        author = msg.author
        data = QuoteData(text=text, author=author.display_name, handle=author.name,
                         timestamp=msg.created_at)
        avatar = await self.avatar_bytes(author)
        panel = QuotePanel(self, user_id, data, avatar, style, lang, source=msg)
        return panel, await self.render(data, style, avatar)

    @quotes_group.command(name="view", description="View your quotes.")
    @describe(
        sort="The sorting method",
        order="The direction to sort in",
        public="Should the message be visible to everyone (instead of only you)?",
        filter_type="How should the quotes be filtered",
        filter="The value for the filter",
        index="The index of the quote to start on"
    )
    @allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.choices(sort=VIEW_SORT.choices, order=VIEW_ORDER.choices, filter_type=VIEW_FILTER.choices)
    async def quotes_view(
        self, ctx: Interaction,
        sort: str = "Date Added",
        order: str = "Ascending",
        public: bool = False,
        filter_type: str | None = None,
        filter: str = None,
        index: int = 1
    ):
        sort = VIEW_SORT.resolve(sort)
        order = VIEW_ORDER.resolve(order)
        filter_type = VIEW_FILTER.resolve(filter_type)
        quotes = await db.db_get_quotes(ctx.user.id)
        if not quotes:
            await ctx.response.send_message("you don't have any quotes!", ephemeral=True)
            return

        if filter_type and filter:
            try:
                if filter_type in ("Before Date", "After Date"):
                    cutoff = datetime.strptime(filter.strip(), "%Y-%m-%d")
                    if filter_type == "Before Date":
                        quotes = [q for q in quotes if datetime.strptime(q["created_at"][:10], "%Y-%m-%d") < cutoff]
                    else:
                        quotes = [q for q in quotes if datetime.strptime(q["created_at"][:10], "%Y-%m-%d") > cutoff]
                elif filter_type == "From User":
                    uid = int(re.sub(r"\D", "", filter))
                    quotes = [q for q in quotes if q["author_id"] == uid]
                elif filter_type == "From Server":
                    gid = int(re.sub(r"\D", "", filter))
                    quotes = [q for q in quotes if q["guild_id"] == gid]
            except (ValueError, TypeError):
                await ctx.response.send_message("Invalid filter value for the selected filter type.", ephemeral=True)
                return

            if not quotes:
                await ctx.response.send_message("No quotes match that filter.", ephemeral=True)
                return

        if sort == "Date Added":
            quotes.sort(key=lambda q: q["added_at"])
        elif sort == "Account ID":
            quotes.sort(key=lambda q: q["author_id"])
        elif sort in ("Display Name (Alphabetical)", "Username (Alphabetical)"):
            keys = []
            for q in quotes:
                try:
                    user = self.bot.get_user(q["author_id"]) or await self.bot.fetch_user(q["author_id"])
                    keys.append((user.name if sort.startswith("Username") else user.display_name).lower())
                except Exception:
                    keys.append("")
            quotes = [q for _, q in sorted(zip(keys, quotes), key=lambda pair: pair[0])]

        if index < 1 or index > len(quotes):
            await ctx.response.send_message(f"cannot use indices outside 1–{len(quotes)}", ephemeral=True)
            return

        if order == "Descending":
            quotes.reverse()
            index = len(quotes) - index + 1

        view = QuotePageMessage(self, quotes, ctx.user.id, index - 1)
        await ctx.response.defer(ephemeral=not public)
        await ctx.followup.send(file=await view.image(), view=view, ephemeral=not public)

    @commands.Cog.listener()
    async def on_message(self, message: Message) -> None:
        me = self.bot.user
        if me is None or message.author.bot or message.reference is None or not message.content:
            return
        if f"<@{me.id}>" not in message.content and f"<@!{me.id}>" not in message.content:
            return
        rest = re.sub(rf"<@!?{me.id}>", " ", message.content).split()
        style = await self.load_prefs(message.author.id)
        style = parse_options(rest, style)
        if style is None:
            return
        if message.guild is not None:
            perms = message.channel.permissions_for(message.guild.me)
            if not (perms.send_messages and perms.attach_files):
                return
        now = time.monotonic()
        if now - self._last.get(message.author.id, 0) < COOLDOWN:
            return
        self._last[message.author.id] = now

        ref = message.reference.resolved
        if not isinstance(ref, Message):
            try:
                ref = await message.channel.fetch_message(message.reference.message_id)
            except discord.HTTPException:
                return
        async with message.channel.typing():
            built = await self.build(message.author.id, ref, style)
        if isinstance(built, str):
            await message.reply(built, mention_author=False)
            return
        panel, png = built
        sent = await message.reply(file=File(BytesIO(png), "quote.png"), view=panel, mention_author=False)
        panel.message = sent

    async def make_quote_menu(self, ctx: Interaction, msg: Message) -> None:
        await ctx.response.defer()
        built = await self.build(ctx.user.id, msg, await self.load_prefs(ctx.user.id))
        if isinstance(built, str):
            await ctx.followup.send(built, ephemeral=True)
            return
        panel, png = built
        panel.message = await ctx.followup.send(file=File(BytesIO(png), "quote.png"), view=panel, wait=True)

    @app_commands.command(name="quote", description="Turn a message into a quote image")
    @describe(
        message="A message link or ID to quote",
        text="Or: custom text to put in a quote",
        user="Who said the custom text (defaults to you)",
        private="Only show the quote to you"
    )
    @allowed_contexts(guilds=True, dms=True, private_channels=True)
    @allowed_installs(guilds=True, users=True)
    async def quote_command(self, ctx: Interaction, message: str | None = None, text: str | None = None, user: discord.User | None = None, private: bool = False) -> None:
        if not message and not text:
            await ctx.response.send_message(await i18n.t(ctx.user.id, "quote.usage"), ephemeral=True)
            return
        await ctx.response.defer(ephemeral=private)
        style = await self.load_prefs(ctx.user.id)
        if message:
            msg = await self._resolve_message(ctx, message)
            if msg is None:
                await ctx.followup.send(await i18n.t(ctx.user.id, "quote.not_found"), ephemeral=True)
                return
            built = await self.build(ctx.user.id, msg, style)
        else:
            who = user or ctx.user
            data = QuoteData(text=clean_text(text or ""), author=who.display_name, handle=who.name, timestamp=discord.utils.utcnow())
            if not data.text:
                await ctx.followup.send(await i18n.t(ctx.user.id, "quote.no_custom_text"), ephemeral=True)
                return
            avatar = await self.avatar_bytes(who)
            built = (QuotePanel(self, ctx.user.id, data, avatar, style, await i18n.get_user_language(ctx.user.id)),
                     await self.render(data, style, avatar))
        if isinstance(built, str):
            await ctx.followup.send(built, ephemeral=True)
            return
        panel, png = built
        panel.message = await ctx.followup.send(file=File(BytesIO(png), "quote.png"), view=panel, wait=True, ephemeral=private)

    async def _resolve_message(self, ctx: Interaction, ref: str) -> Message | None:
        m = LINK_RE.search(ref)
        try:
            if m:
                channel_id, message_id = int(m.group(2)), int(m.group(3))
            elif ref.strip().isdigit():
                channel_id, message_id = ctx.channel_id, int(ref.strip())
            else:
                return None
            channel = self.bot.get_channel(channel_id) or await self.bot.fetch_channel(channel_id)
            return await channel.fetch_message(message_id)
        except (discord.HTTPException, AttributeError, TypeError):
            return None


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(QuotesCog(bot))