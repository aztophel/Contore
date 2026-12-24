from __future__ import annotations

import re
from datetime import datetime
from typing import Union

from discord import AllowedMentions, Embed, Interaction, Role, Thread, User
from discord.abc import GuildChannel, Messageable
from discord.app_commands import AppInstallationType, Group, checks, allowed_contexts, command, describe, guild_only
from discord.ext import commands, tasks

import core.db as db
from core import i18n
from core.discord_utils import ALL
from core.permissions import is_owner
from core.scheduling import sleep_until_next_hour


_MONTHS = { name: i for i, names in enumerate((
    ("january", "jan"), ("february", "feb"), ("march", "mar"), ("april", "apr"), ("may",), ("june", "jun"),
    ("july", "jul"), ("august", "aug"), ("september", "sep", "sept"), ("october", "oct"),
    ("november", "nov"), ("december", "dec")), start=1
) for name in names }
_ORDINAL_SUFFIX = re.compile(r"(?<=\d)(st|nd|rd|th)\b", re.IGNORECASE)
_NOISE_WORDS = re.compile(r"\b(of|the|on|born|my|birthday|is)\b", re.IGNORECASE)


def _expand_year(raw: str) -> int:
    year = int(raw)
    if len(raw) <= 2: # two-digit years: 00-(current YY) -> 20xx, everything else -> 19xx
        return 2000 + year if year <= datetime.now().year % 100 else 1900 + year
    return year


def _build_birthday(year: int | None, month: int, day: int) -> tuple[str, str]:
    if not 1 <= month <= 12:
        raise ValueError("date")
    try:
        datetime(year if year is not None else 2000, month, day)
    except ValueError:
        raise ValueError("date") from None
    if year is None:
        return f"0000-{month:02d}-{day:02d}", "%m-%d"
    if not 1 <= year <= 9999:
        raise ValueError("date")
    return f"{year:04d}-{month:02d}-{day:02d}", "%Y-%m-%d"


def _parse_birthday_input(date: str) -> tuple[str, str]:
    text = _NOISE_WORDS.sub(" ", _ORDINAL_SUFFIX.sub("", date.strip().lower())).replace(",", " ")
    text = text.strip()
    if not text:
        raise ValueError("format")

    named = re.fullmatch(r"(?:(\d{1,4})[\s./-]+)?([a-z]+)\.?(?:[\s./-]+(\d{1,4}))?(?:[\s./-]+(\d{1,4}))?", text)
    if named and named.group(2) in _MONTHS:
        month, before, after, extra = _MONTHS[named.group(2)], named.group(1), named.group(3), named.group(4)
        nums = [n for n in (before, after, extra) if n is not None]
        if before is not None and (after is not None or extra is not None):
            outer = [n for n in (before, after, extra) if n is not None]
            year_raw = next((n for n in outer if len(n) == 4), None)
            rest = [n for n in outer if n is not year_raw]
            if year_raw is None:
                year_raw = rest.pop() if len(rest) > 1 else None
            if len(rest) != 1:
                raise ValueError("format")
            return _build_birthday(_expand_year(year_raw) if year_raw else None, month, int(rest[0]))
        if len(nums) == 1:
            return _build_birthday(None, month, int(nums[0])) if len(nums[0]) <= 2 else _bad_format()
        if len(nums) == 2:
            day_raw, year_raw = (nums[0], nums[1]) if len(nums[0]) <= 2 else (nums[1], nums[0])
            return _build_birthday(_expand_year(year_raw), month, int(day_raw))
        raise ValueError("format")

    compact = re.fullmatch(r"(\d{4})(\d{2})(\d{2})", text)
    parts = list(compact.groups()) if compact else re.split(r"[\s./-]+", text)
    if not all(p.isdigit() for p in parts):
        raise ValueError("format")
    if len(parts) == 3:
        a, b, c = parts
        if len(a) == 4:
            return _build_birthday(int(a), int(b), int(c))
        if len(c) not in (2, 4):
            raise ValueError("format")
        first, second = int(a), int(b)
        if first > 12 and second <= 12:
            return _build_birthday(_expand_year(c), second, first)
        return _build_birthday(_expand_year(c), first, second)
    if len(parts) == 2:
        first, second = int(parts[0]), int(parts[1])
        if first > 12 and second <= 12:
            return _build_birthday(None, second, first)
        return _build_birthday(None, first, second)
    raise ValueError("format")


def _bad_format():
    raise ValueError("format")


def _stored_to_date(stored: str) -> datetime:
    if stored.startswith("0000-"):
        return datetime.strptime("2000-" + stored[5:], "%Y-%m-%d")
    return datetime.strptime(stored, "%Y-%m-%d")


def _format_date(lang: str, bd: datetime, with_year: bool = False) -> str:
    month = i18n.tr(lang, f"birthdays.month.{bd.month}")
    if with_year:
        return i18n.tr(lang, "birthdays.date_year", month=month, day=bd.day, year=bd.year)
    return i18n.tr(lang, "birthdays.date", month=month, day=bd.day)


def _display_birthday(lang: str, stored: str) -> str:
    return _format_date(lang, _stored_to_date(stored), with_year=not stored.startswith("0000-"))


def _this_year(bd: datetime, year: int) -> datetime:
    try:
        return bd.replace(year=year)
    except ValueError:
        return bd.replace(year=year, month=3, day=1)


class BirthdaysCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.birthdays_sent: list[tuple[int, int]] = []
        self._birthday_task.start()

    def cog_unload(self):
        self._birthday_task.cancel()

    birthday_group = Group(name="birthday", description=".", allowed_contexts=ALL, allowed_installs=AppInstallationType(guild=True, user=True))

    @birthday_group.command(name="set", description="Set your birthday!")
    @describe(date="e.g. 2001-03-14, 3/14, 14 March, Mar 14th 2001")
    @allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def birthday_set(self, ctx: Interaction, date: str):
        lang = await i18n.get_user_language(ctx.user.id)
        try:
            stored, _ = _parse_birthday_input(date)
        except ValueError:
            await ctx.response.send_message(i18n.tr(lang, "birthdays.bad_date", formats=i18n.tr(lang, "birthdays.formats_help")), ephemeral=True)
            return
        await db.db_set_birthday(ctx.user.id, stored)
        await ctx.response.send_message(i18n.tr(lang, "birthdays.set", date=_display_birthday(lang, stored)))

    @birthday_group.command(name="forget", description="Remove your birthday from Contore")
    @allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def birthday_forget(self, ctx: Interaction):
        if await db.db_delete_birthday(ctx.user.id):
            await ctx.response.send_message(await i18n.t(ctx.user.id, "birthdays.forgotten"))
        else:
            await ctx.response.send_message(await i18n.t(ctx.user.id, "birthdays.none_self"))

    @birthday_group.command(name="view", description="View someone's (or your own) birthday")
    @describe(user="The user whose birthday you want to view")
    @allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def birthday_view(self, ctx: Interaction, user: User = None):
        user = user or ctx.user
        lang = await i18n.get_user_language(ctx.user.id)
        birthday = await db.db_get_birthday(user.id)
        if birthday is not None:
            date = _format_date(lang, _stored_to_date(birthday))
            await ctx.response.send_message(i18n.tr(lang, "birthdays.view", name=user.display_name, date=date), allowed_mentions=AllowedMentions.none())
        else:
            await ctx.response.send_message(i18n.tr(lang, "birthdays.view_none", name=user.display_name), allowed_mentions=AllowedMentions.none())

    @birthday_group.command(name="remove", description="Remove a user's birthday (owner only)")
    @describe(user="The user whose birthday you want to remove")
    @allowed_contexts(guilds=True, dms=True, private_channels=True)
    @is_owner()
    async def birthday_remove(self, ctx: Interaction, user: User):
        if await db.db_delete_birthday(user.id):
            await ctx.response.send_message(await i18n.t(ctx.user.id, "birthdays.removed", user=user.mention), allowed_mentions=AllowedMentions.none())
        else:
            await ctx.response.send_message(await i18n.t(ctx.user.id, "birthdays.none_other", user=user.mention), allowed_mentions=AllowedMentions.none())

    @birthday_group.command(name="forceset", description="Set a user's birthday (owner only)")
    @describe(user="The user whose birthday you want to set", date="e.g. 2001-03-14, 3/14, 14 March")
    @allowed_contexts(guilds=True, dms=True, private_channels=True)
    @is_owner()
    async def birthday_forceset(self, ctx: Interaction, user: User, date: str):
        lang = await i18n.get_user_language(ctx.user.id)
        try:
            stored, _ = _parse_birthday_input(date)
        except ValueError:
            await ctx.response.send_message(i18n.tr(lang, "birthdays.invalid_date"))
            return
        await db.db_set_birthday(user.id, stored)
        await ctx.response.send_message(i18n.tr(lang, "birthdays.forceset", user=user.mention, date=_display_birthday(lang, stored)))

    @birthday_group.command(name="role", description="Sets the birthday role to give to birthday people on their birthdays")
    @checks.has_permissions(manage_roles=True, manage_guild=True)
    @guild_only()
    @describe(role="The role to assign")
    @allowed_contexts(guilds=True, dms=False, private_channels=False)
    async def birthday_role(self, ctx: Interaction, role: Role = None):
        if not ctx.permissions.manage_guild:
            return
        if not ctx.guild_id:
            await ctx.response.send_message(await i18n.t(ctx.user.id, "birthdays.guild_only"), ephemeral=True)
            return
        if not ctx.permissions.manage_roles or not ctx.permissions.manage_guild:
            await ctx.response.send_message(await i18n.t(ctx.user.id, "birthdays.no_permission"))
            return
        data = await db.db_get_birthday_data(ctx.guild_id) or [-1, -1]
        await db.db_set_birthday_data(ctx.guild_id, role.id if role else -1, data[1])
        await ctx.response.send_message(await i18n.t(ctx.user.id, "birthdays.role_set", role=role.mention) if role else
            await i18n.t(ctx.user.id, "birthdays.role_cleared"), ephemeral=True)

    @birthday_group.command(name="channel", description="Set birthday announcement channel")
    @checks.has_permissions(manage_roles=True, manage_guild=True, manage_channels=True)
    @guild_only()
    @describe(channel="Channel for birthday messages")
    @allowed_contexts(guilds=True, dms=False, private_channels=False)
    async def birthday_channel(self, ctx: Interaction, channel: Union[GuildChannel, Thread] = None):
        if not ctx.permissions.manage_guild:
            return
        if not ctx.guild_id:
            await ctx.response.send_message(await i18n.t(ctx.user.id, "birthdays.guild_only"), ephemeral=True)
            return
        if not ctx.permissions.manage_roles or not ctx.permissions.manage_guild or not ctx.permissions.manage_channels:
            await ctx.response.send_message(await i18n.t(ctx.user.id, "birthdays.no_permission"))
            return
        if channel and not isinstance(channel, Messageable):
            await ctx.response.send_message(await i18n.t(ctx.user.id, "birthdays.bad_channel"))
            return
        data = await db.db_get_birthday_data(ctx.guild_id) or [-1, -1]
        await db.db_set_birthday_data(ctx.guild_id, data[0], channel.id if channel else -1)
        await ctx.response.send_message(await i18n.t(ctx.user.id, "birthdays.channel_set", channel=channel.mention) if channel else
            await i18n.t(ctx.user.id, "birthdays.channel_cleared"), ephemeral=True)

    @command(name="birthdays", description="Displays upcoming birthdays")
    @allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def birthdays(self, ctx: Interaction):
        lang = await i18n.get_user_language(ctx.user.id)
        today = datetime.now().date()
        upcoming = []
        for uid, info in (await db.db_get_all_birthdays()).items():
            member = ctx.guild.get_member(uid) if ctx.guild else None
            if not member:
                continue
            bd = _stored_to_date(info)
            this_year = _this_year(bd, today.year)
            if this_year.date() < today:
                this_year = _this_year(bd, today.year + 1)
            upcoming.append((member.display_name, this_year, (this_year.date() - today).days))
        upcoming.sort(key=lambda x: x[2])
        embed = Embed(title=i18n.tr(lang, "birthdays.upcoming_title"), color=0xEB459F)
        for name, bd, days in upcoming:
            embed.add_field(name=name, value=i18n.tr(lang, "birthdays.upcoming_entry", date=_format_date(lang, bd), days=days), inline=False)
        if not upcoming:
            embed.description = i18n.tr(lang, "birthdays.upcoming_none")
        await ctx.response.send_message(embed=embed)

    @tasks.loop(hours=1)
    async def _birthday_task(self):
        now = datetime.now()
        for guild in self.bot.guilds:
            birthday_role_id, birthday_channel_id = await db.db_get_birthday_data(guild.id)
            if birthday_role_id == -1 and birthday_channel_id == -1:
                continue
            try:
                birthday_role = guild.get_role(birthday_role_id) if birthday_role_id != -1 else None
                birthday_channel = guild.get_channel_or_thread(birthday_channel_id) if birthday_channel_id != -1 else None
            except Exception:
                continue

            all_birthdays = await db.db_get_all_birthdays()
            for user_id, birthday_info in all_birthdays.items():
                member = guild.get_member(user_id)
                if member is None:
                    try:
                        member = await guild.fetch_member(user_id)
                    except Exception:
                        member = None
                if not member:
                    continue

                bd = _stored_to_date(birthday_info)
                is_today = _this_year(bd, now.year).date() == now.date()
                if birthday_role:
                    try:
                        if is_today and birthday_role not in member.roles:
                            await member.add_roles(birthday_role)
                        elif not is_today and birthday_role in member.roles:
                            await member.remove_roles(birthday_role)
                    except Exception:
                        pass
                if birthday_channel:
                    if is_today and (user_id, birthday_channel_id) not in self.birthdays_sent:
                        try:
                            await birthday_channel.send(await i18n.t_guild(guild.id, "birthdays.announce", user=member.mention))
                        except Exception:
                            pass
                        self.birthdays_sent.append((user_id, birthday_channel_id))
                    elif not is_today and (user_id, birthday_channel_id) in self.birthdays_sent:
                        self.birthdays_sent.remove((user_id, birthday_channel_id))

    @_birthday_task.before_loop
    async def _align_birthday_task(self):
        await self.bot.wait_until_ready()
        await sleep_until_next_hour()


async def setup(bot: commands.Bot):
    await bot.add_cog(BirthdaysCog(bot))
