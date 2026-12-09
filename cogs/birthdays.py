from __future__ import annotations

import re
from datetime import datetime
from typing import Union

from discord import AllowedMentions, Embed, Interaction, Role, Thread, User, app_commands
from discord.abc import GuildChannel, Messageable
from discord.app_commands import describe, guild_only
from discord.ext import commands, tasks

import core.db as db
from core.discord_utils import ALL
from core.permissions import is_owner
from core.scheduling import sleep_until_next_hour


_MONTHS = {name: i for i, names in enumerate((
    ("january", "jan"), ("february", "feb"), ("march", "mar"), ("april", "apr"), ("may",), ("june", "jun"),
    ("july", "jul"), ("august", "aug"), ("september", "sep", "sept"), ("october", "oct"),
    ("november", "nov"), ("december", "dec")), start=1) for name in names}
_ORDINAL_SUFFIX = re.compile(r"(?<=\d)(st|nd|rd|th)\b", re.IGNORECASE)
_NOISE_WORDS = re.compile(r"\b(of|the|on|born|my|birthday|is)\b", re.IGNORECASE)
_BIRTHDAY_FORMATS_HELP = "e.g. `2001-03-14`, `03/14`, `14/03/2001`, `March 14`, `14th of March 2001`, `Mar 14, 01`"


def _expand_year(raw: str) -> int:
    year = int(raw)
    if len(raw) <= 2:     # two-digit years: 00-(current YY) -> 20xx, everything else -> 19xx
        return 2000 + year if year <= datetime.now().year % 100 else 1900 + year
    return year


def _build_birthday(year: int | None, month: int, day: int) -> tuple[str, str]:
    if not 1 <= month <= 12:
        raise ValueError("date")
    try:
        datetime(year if year is not None else 2000, month, day)   # 2000 is a leap year, so Feb 29 is fine without a year
    except ValueError:
        raise ValueError("date") from None
    if year is None:
        return f"0000-{month:02d}-{day:02d}", "%m-%d"
    if not 1 <= year <= 9999:
        raise ValueError("date")
    return f"{year:04d}-{month:02d}-{day:02d}", "%Y-%m-%d"


def _parse_birthday_input(date: str) -> tuple[str, str]:
    """Accepts ISO dates, M/D(/Y) or D/M(/Y) (day-first only when the first number can't be a month),
    month names in either order ("March 14th", "14 Mar 2001"), and 8-digit YYYYMMDD."""
    text = _NOISE_WORDS.sub(" ", _ORDINAL_SUFFIX.sub("", date.strip().lower())).replace(",", " ")
    text = text.strip()
    if not text:
        raise ValueError("format")

    named = re.fullmatch(r"(?:(\d{1,4})[\s./-]+)?([a-z]+)\.?(?:[\s./-]+(\d{1,4}))?(?:[\s./-]+(\d{1,4}))?", text)
    if named and named.group(2) in _MONTHS:
        month, before, after, extra = _MONTHS[named.group(2)], named.group(1), named.group(3), named.group(4)
        nums = [n for n in (before, after, extra) if n is not None]
        if before is not None and (after is not None or extra is not None):
            # "2001 March 14" / "14 March 2001": whichever of the outer numbers is 4 digits is the year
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
        if len(a) == 4:                                    # Y-M-D
            return _build_birthday(int(a), int(b), int(c))
        if len(c) not in (2, 4):
            raise ValueError("format")
        first, second = int(a), int(b)
        if first > 12 and second <= 12:                    # D/M/Y — only possible reading
            return _build_birthday(_expand_year(c), second, first)
        return _build_birthday(_expand_year(c), first, second)   # M/D/Y (also the default when both fit)
    if len(parts) == 2:
        first, second = int(parts[0]), int(parts[1])
        if first > 12 and second <= 12:
            return _build_birthday(None, second, first)
        return _build_birthday(None, first, second)
    raise ValueError("format")


def _bad_format():
    raise ValueError("format")


def _stored_to_date(stored: str) -> datetime:
    """Stored birthdays are YYYY-MM-DD, or 0000-MM-DD when the year is unknown (2000 stands in so Feb 29 parses)."""
    if stored.startswith("0000-"):
        return datetime.strptime("2000-" + stored[5:], "%Y-%m-%d")
    return datetime.strptime(stored, "%Y-%m-%d")


def _display_birthday(stored: str) -> str:
    bd = _stored_to_date(stored)
    return bd.strftime("%B %d") if stored.startswith("0000-") else bd.strftime("%B %d, %Y")


def _this_year(bd: datetime, year: int) -> datetime:
    try:
        return bd.replace(year=year)
    except ValueError:      # Feb 29 in a non-leap year
        return bd.replace(year=year, month=3, day=1)


class BirthdaysCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.birthdays_sent: list[tuple[int, int]] = []
        self._birthday_task.start()

    def cog_unload(self):
        self._birthday_task.cancel()

    birthday_group = app_commands.Group(name="birthday", description="Birthday commands", allowed_contexts=ALL, allowed_installs=app_commands.AppInstallationType(guild=True, user=True))

    @birthday_group.command(name="set", description="Set your birthday!")
    @describe(date="e.g. 2001-03-14, 3/14, 14 March, Mar 14th 2001")
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def birthday_set(self, ctx: Interaction, date: str):
        try:
            stored, _ = _parse_birthday_input(date)
        except ValueError:
            await ctx.response.send_message(f"I couldn't read that as a date. Try something like {_BIRTHDAY_FORMATS_HELP}.", ephemeral=True)
            return
        await db.db_set_birthday(ctx.user.id, stored)
        await ctx.response.send_message(f"Your birthday has been set to **{_display_birthday(stored)}**.")

    @birthday_group.command(name="forget", description="Remove your birthday from Contore")
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def birthday_forget(self, ctx: Interaction):
        if await db.db_delete_birthday(ctx.user.id):
            await ctx.response.send_message("Your birthday has been forgotten.")
        else:
            await ctx.response.send_message("You don't have a birthday set!")

    @birthday_group.command(name="view", description="View someone's (or your own) birthday")
    @describe(user="The user whose birthday you want to view")
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def birthday_view(self, ctx: Interaction, user: User = None):
        user = user or ctx.user
        birthday = await db.db_get_birthday(user.id)
        if birthday is not None:
            bd = _stored_to_date(birthday)
            await ctx.response.send_message(f"**{user.display_name}**'s birthday is {bd.strftime('%B %d')} 🎉")
        else:
            await ctx.response.send_message(f"**{user.display_name}** hasn't set a birthday :c")

    @birthday_group.command(name="remove", description="Remove a user's birthday (owner only)")
    @describe(user="The user whose birthday you want to remove")
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @is_owner()
    async def birthday_remove(self, ctx: Interaction, user: User):
        if await db.db_delete_birthday(user.id):
            await ctx.response.send_message(f"Removed birthday for {user.mention}.", allowed_mentions=AllowedMentions.none())
        else:
            await ctx.response.send_message(f"{user.mention} has no birthday set.", allowed_mentions=AllowedMentions.none())

    @birthday_group.command(name="forceset", description="Set a user's birthday (owner only)")
    @describe(user="The user whose birthday you want to set", date="e.g. 2001-03-14, 3/14, 14 March")
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @is_owner()
    async def birthday_forceset(self, ctx: Interaction, user: User, date: str):
        try:
            stored, _ = _parse_birthday_input(date)
        except ValueError:
            await ctx.response.send_message("Invalid date.")
            return
        await db.db_set_birthday(user.id, stored)
        await ctx.response.send_message(f"{user.mention}'s birthday has been set to **{_display_birthday(stored)}**.")

    @birthday_group.command(name="role", description="Sets the birthday role to give to birthday people on their birthdays")
    @app_commands.checks.has_permissions(manage_roles=True, manage_guild=True)
    @guild_only()
    @describe(role="The role to assign")
    @app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
    async def birthday_role(self, ctx: Interaction, role: Role = None):
        if not ctx.permissions.manage_guild:
            return
        if not ctx.guild_id:
            await ctx.response.send_message("you cannot use this command in dms or gcs", ephemeral=True)
            return
        if not ctx.permissions.manage_roles or not ctx.permissions.manage_guild:
            await ctx.response.send_message("get out.")
            return
        data = await db.db_get_birthday_data(ctx.guild_id) or [-1, -1]
        await db.db_set_birthday_data(ctx.guild_id, role.id if role else -1, data[1])
        await ctx.response.send_message(f"The birthday role has been set to {role.mention}.", ephemeral=True)

    @birthday_group.command(name="channel", description="Set birthday announcement channel")
    @app_commands.checks.has_permissions(manage_roles=True, manage_guild=True, manage_channels=True)
    @guild_only()
    @describe(channel="Channel for birthday messages")
    @app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
    async def birthday_channel(self, ctx: Interaction, channel: Union[GuildChannel, Thread] = None):
        if not ctx.permissions.manage_guild:
            return
        if not ctx.guild_id:
            await ctx.response.send_message("you cannot use this command in dms or gcs", ephemeral=True)
            return
        if not ctx.permissions.manage_roles or not ctx.permissions.manage_guild or not ctx.permissions.manage_channels:
            await ctx.response.send_message("get out.")
            return
        if channel and not isinstance(channel, Messageable):
            await ctx.response.send_message("Please provide a valid text channel.")
            return
        data = await db.db_get_birthday_data(ctx.guild_id) or [-1, -1]
        await db.db_set_birthday_data(ctx.guild_id, data[0], channel.id if channel else -1)
        await ctx.response.send_message(f"Birthday announcements will be sent to {channel.mention}.", ephemeral=True)

    @app_commands.command(name="birthdays", description="Displays upcoming birthdays")
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def birthdays(self, ctx: Interaction):
        now = datetime.now()
        upcoming = []
        for uid, info in (await db.db_get_all_birthdays()).items():
            member = ctx.guild.get_member(uid) if ctx.guild else None
            if not member:
                continue
            bd = _stored_to_date(info)
            this_year = _this_year(bd, now.year)
            if this_year < now:
                this_year = _this_year(bd, now.year + 1)
            upcoming.append((member.display_name, this_year, (this_year - now).days))
        upcoming.sort(key=lambda x: x[2])
        embed = Embed(title="🎉 Upcoming Birthdays 🎉", color=0xEB459F)
        for name, bd, days in upcoming:
            embed.add_field(name=name, value=f"{bd.strftime('%B %d')} (in {days} days)", inline=False)
        if not upcoming:
            embed.description = "No upcoming birthdays found."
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
                is_today = bd.day == now.day and bd.month == now.month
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
                            await birthday_channel.send(f"Happy birthday, {member.mention}! 🎂🎉")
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
