"""Server-to-server data migration -- the engine behind `/migrate`.

Contore keys all of its per-server state by Discord guild ID, so moving to a
new server means copying every row stamped with the old guild's ID over to
the new one. Two things make that more than a find-and-replace:

1. **IDs inside the data.** Roles and channels have per-server IDs, and they
   show up in plain columns (`auto_roles.role_id`), inside JSON blobs (level
   rewards, XP multipliers, achievement conditions) and inside message text
   (a `<@&123>` in a tag). None of those IDs mean anything in the new server,
   so `Remapper` matches roles and channels across the two servers *by name*
   and rewrites every reference. Anything with no counterpart is dropped or
   cleared -- and recorded, so the caller can warn the user about it before a
   single row is written.
2. **Data the new server already has.** Keyed data (tags, XP, achievements...)
   is merged, with the migrated copy winning on a collision; data with no
   natural key (message-role rules, scheduled roles) is replaced wholesale.
   Either way the plan counts what would be overwritten so it can be flagged.

The work is split in two so the user can be asked before anything changes:
`build_plan()` only reads, and `apply_plan()` performs every write inside one
transaction (all-or-nothing). Nothing here ever modifies or deletes the
*source* server's rows.

Deliberately not migrated: data that isn't tied to a server (birthdays,
family, proxies, profiles, quotes, the Pokémon economy -- all keyed by user),
and polls, which are bound to messages in the old server. Active polls are
reported as a warning rather than silently dropped.
"""
from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping

from discord import ChannelType, Guild, Thread

import core.db as db
# The defaults are how we tell "this server's levelling config was never touched"
# apart from "this server has a real config we'd be overwriting".
from core.db import _LVL_LEVELUP_DEFAULT, _LVL_ROLES_DEFAULT, _LVL_XP_CFG_DEFAULT

# core.db's pool gives every command 30s, which a bulk copy of a big
# leaderboard can exceed.
_DB_TIMEOUT = 300

_ROLE_MENTION = re.compile(r"<@&(\d+)>")
_CHANNEL_MENTION = re.compile(r"<#(\d+)>")

# Channels only ever map onto a channel of the same *kind* -- a voice channel
# called "general" is not a stand-in for the text channel called "general".
_CHANNEL_KIND = {
    ChannelType.text: "text", ChannelType.news: "text",
    ChannelType.voice: "voice", ChannelType.stage_voice: "voice",
    ChannelType.forum: "forum", ChannelType.media: "forum",
    ChannelType.category: "category",
}


# region Role / channel remapping
@dataclass
class _Lookup:
    name: str
    new_id: int | None
    candidates: int = 0       # >1 means several destination roles/channels shared the name
    deleted: bool = False     # the old ID no longer exists in the source server either
    is_thread: bool = False
    where: dict[str, None] = field(default_factory=dict)   # insertion-ordered set of usages


class Remapper:
    """Translates source-server role/channel IDs into destination-server ones.

    Every lookup takes a `where` label describing what the ID was used for
    *and what happens if it can't be mapped* (e.g. `"auto-roles (skipped)"`);
    after the plan is built, `warnings()` turns the unmatched lookups into
    one readable line per role/channel."""

    def __init__(self, source: Guild, dest: Guild):
        self.source, self.dest = source, dest
        self._roles: dict[int, _Lookup] = {}
        self._channels: dict[int, _Lookup] = {}
        # Highest-position first, so that when several roles share a name the
        # most senior one is the one picked.
        self._dest_roles = sorted((r for r in dest.roles if not r.is_default()), key=lambda r: -r.position)
        self._dest_channels = sorted(dest.channels, key=lambda c: c.position)

    # -- lookups ------------------------------------------------------------
    def role(self, old_id: int | None, where: str) -> int | None:
        if old_id is None:
            return None
        lk = self._roles.get(old_id)
        if lk is None:
            lk = self._roles[old_id] = self._resolve_role(old_id)
        lk.where[where] = None
        return lk.new_id

    def channel(self, old_id: int | None, where: str) -> int | None:
        if old_id is None:
            return None
        lk = self._channels.get(old_id)
        if lk is None:
            lk = self._channels[old_id] = self._resolve_channel(old_id)
        lk.where[where] = None
        return lk.new_id

    def _resolve_role(self, old_id: int) -> _Lookup:
        if old_id == self.source.id:                       # the @everyone role
            return _Lookup("@everyone", self.dest.id)
        old = self.source.get_role(old_id)
        if old is None:
            return _Lookup("deleted-role", None, deleted=True)
        cands = [r for r in self._dest_roles if r.name == old.name] \
            or [r for r in self._dest_roles if r.name.casefold() == old.name.casefold()]
        return _Lookup(old.name, cands[0].id if cands else None, len(cands))

    def _resolve_channel(self, old_id: int) -> _Lookup:
        old = self.source.get_channel_or_thread(old_id)
        if old is None:
            return _Lookup("deleted-channel", None, deleted=True)
        if isinstance(old, Thread):                        # threads can't be recreated by name
            return _Lookup(old.name, None, is_thread=True)
        kind = _CHANNEL_KIND.get(old.type)
        pool = [c for c in self._dest_channels if _CHANNEL_KIND.get(c.type) == kind]
        cands = [c for c in pool if c.name == old.name] \
            or [c for c in pool if c.name.casefold() == old.name.casefold()]
        return _Lookup(old.name, cands[0].id if cands else None, len(cands))

    # -- text / JSON ----------------------------------------------------------
    def text(self, s: str | None, where: str) -> str | None:
        """Rewrites `<@&role>` / `<#channel>` mentions inside free text. A
        mention with no counterpart becomes plain `@name` / `#name` text, so
        the sentence still reads sensibly instead of pointing at a role or
        channel from another server."""
        if not s:
            return s

        def role_sub(m: re.Match) -> str:
            old = int(m.group(1))
            new = self.role(old, where)
            return f"<@&{new}>" if new is not None else f"@{self._roles[old].name}"

        def channel_sub(m: re.Match) -> str:
            old = int(m.group(1))
            new = self.channel(old, where)
            return f"<#{new}>" if new is not None else f"#{self._channels[old].name}"

        return _CHANNEL_MENTION.sub(channel_sub, _ROLE_MENTION.sub(role_sub, s))

    def json_text(self, raw: str | None, where: str) -> str | None:
        """`text()` applied to every string inside a JSON document (embed
        definitions). Unparseable input is passed through untouched."""
        if not raw:
            return raw
        try:
            return json.dumps(self._walk(json.loads(raw), where))
        except ValueError:
            return raw

    def _walk(self, node: Any, where: str) -> Any:
        if isinstance(node, str):
            return self.text(node, where)
        if isinstance(node, list):
            return [self._walk(x, where) for x in node]
        if isinstance(node, dict):
            return {k: self._walk(v, where) for k, v in node.items()}
        return node

    # -- reporting ------------------------------------------------------------
    def warnings(self) -> list[str]:
        missing: list[str] = []
        ambiguous: list[str] = []
        for noun, lookups in (("Role", self._roles), ("Channel", self._channels)):
            for old_id, lk in lookups.items():
                uses = ", ".join(lk.where)
                if lk.new_id is None:
                    if lk.deleted:
                        who = f"A deleted {noun.lower()} (`{old_id}`)"
                        why = "no longer exists in the old server"
                    else:
                        who = f"{noun} **{lk.name}**"
                        why = f"has no {noun.lower()} with the same name in this server"
                        if lk.is_thread:
                            why = "is a thread, and threads can't be recreated in another server"
                    missing.append(f"{who} {why}. Affects: {uses}.")
                elif lk.candidates > 1:
                    ambiguous.append(
                        f"{noun} **{lk.name}**: {lk.candidates} {noun.lower()}s here share that name, so the "
                        f"{'highest' if noun == 'Role' else 'first'} one was used. Affects: {uses}.")
        return missing + ambiguous
# endregion


# region Table specs
@dataclass(frozen=True)
class TableSpec:
    table: str
    label: str                              # what the user sees in the report
    columns: tuple[str, ...]                # every copied column except guild_id
    key: tuple[str, ...] = ("guild_id",)    # ON CONFLICT target; () for tables with no natural key
    replace: bool = False                   # delete the destination's rows first (no natural key to merge on)
    on_conflict: str = "update"             # "update" (source wins) or "nothing" (keep the destination's row)
    warn_overwrite: bool = True             # whether clobbering destination rows deserves a warning
    where: str = ""                         # extra filter on the SOURCE select
    order: str = ""
    optional: bool = False                  # table may not exist (created lazily by another subsystem)
    transform: str = ""                     # name of the `_Planner` method that remaps a row
    post: str = ""                          # name of a `_Planner` method run on the finished row list
    is_default: Callable[[Mapping], bool] | None = None   # "an untouched destination row, safe to overwrite"


def _levelling_row_is_default(row: Mapping) -> bool:
    try:
        return (not row["enabled"]
                and json.loads(row["xp_config"]) == _LVL_XP_CFG_DEFAULT
                and json.loads(row["levelup"]) == _LVL_LEVELUP_DEFAULT
                and json.loads(row["roles"]) == _LVL_ROLES_DEFAULT)
    except (TypeError, ValueError):
        return False


SPECS: tuple[TableSpec, ...] = (
    TableSpec("auto_roles", "Auto-roles", ("target", "role_id"),
              key=("guild_id", "target", "role_id"), on_conflict="nothing", warn_overwrite=False,
              transform="_t_auto_roles"),
    TableSpec("roles_on_messages", "Message-triggered role rules",
              ("role_id", "content", "auth_type", "auth_id", "target_type", "target_user",
               "time_limit", "take_role", "sub_match"),
              key=(), replace=True, order="ORDER BY id", transform="_t_roles_on_messages"),
    TableSpec("scheduled_roles", "Scheduled roles",
              ("role_id", "user_id", "date_pattern", "type", "duration", "extra", "assigned_at"),
              key=(), replace=True, order="ORDER BY id", transform="_t_scheduled_roles"),
    TableSpec("birthday_data", "Birthday settings", ("role_id", "channel_id"),
              transform="_t_birthday_data"),
    TableSpec("leave_msgs", "Leave message", ("msg", "chan", "embed_data", "msg_image_url"),
              transform="_t_leave_msgs"),
    TableSpec("achievement_channels", "Achievement announcement channel", ("channel_id",),
              transform="_t_achievement_channels"),
    TableSpec("achievement_defs", "Achievements",
              ("achievement_id", "name", "description", "icon", "points", "rarity", "type", "secret",
               "trigger_data", "created_at", "xp_reward", "role_rewards", "sort_order"),
              key=("guild_id", "achievement_id"), transform="_t_achievement_defs"),
    TableSpec("achievements_earned", "Earned achievements", ("user_id", "achievement_id", "timestamp"),
              key=("guild_id", "user_id", "achievement_id"), on_conflict="nothing", warn_overwrite=False),
    TableSpec("achievement_progress", "Achievement progress counters", ("user_id", "metric", "value"),
              key=("guild_id", "user_id", "metric")),
    TableSpec("levelling_config", "Levelling configuration", ("enabled", "xp_config", "levelup", "roles"),
              transform="_t_levelling_config", is_default=_levelling_row_is_default),
    TableSpec("levelling_users", "XP / level records",
              ("user_id", "xp", "level", "total_xp", "last_message_ts"),
              key=("guild_id", "user_id")),
    TableSpec("haiku_config", "Haiku detection setting", ("enabled",)),
    TableSpec("nitro_config", "Fake Nitro setting", ("enabled",)),
    TableSpec("tag_config", "Tag settings", ("restrict_creation",)),
    TableSpec("tags", "Tags",
              ("name", "content", "creator_id", "created_at", "uses", "image_url", "embed_data", "trigger_phrase"),
              key=("guild_id", "name"), transform="_t_tags", post="_post_tags"),
    TableSpec("uwu", "UwU filter settings", ("user_id", "type"),
              key=("guild_id", "user_id"), warn_overwrite=False),
    TableSpec("pokemon_config", "Pokémon spawn settings",
              ("enabled", "spawn_channel", "spawn_min", "spawn_chance", "catch_xp",
               "generation", "dex_cap_generation", "restrict_mode"),
              optional=True, transform="_t_pokemon_config"),
    # Server-specific Truth/Dare/WYR questions. Pending ones belong to the bot
    # owner's review queue (a review message + buttons), so only approved ones move.
    TableSpec("submissions", "Server-specific Truth/Dare/WYR questions",
              ("sub_id", "type", "question", "submitter_id", "submitter_name", "message_id",
               "origin_guild_id", "status"),
              key=("sub_id",), on_conflict="nothing", warn_overwrite=False,
              where="AND status = 'approved'", transform="_t_submissions"),
)

# Tables whose `user_id`s tell us how many migrated members haven't joined yet.
_MEMBER_TABLES = {"levelling_users", "achievements_earned", "achievement_progress"}


def _insert_sql(spec: TableSpec) -> str:
    cols = ("guild_id",) + spec.columns
    sql = f"INSERT INTO {spec.table} ({', '.join(cols)}) VALUES ({', '.join(f'${i}' for i in range(1, len(cols) + 1))})"
    if spec.key:
        updatable = [c for c in spec.columns if c not in spec.key]
        if spec.on_conflict == "update" and updatable:
            sql += (f" ON CONFLICT ({', '.join(spec.key)}) DO UPDATE SET "
                    + ", ".join(f"{c} = excluded.{c}" for c in updatable))
        else:
            sql += f" ON CONFLICT ({', '.join(spec.key)}) DO NOTHING"
    return sql
# endregion


# region Plan
@dataclass
class TablePlan:
    spec: TableSpec
    rows: list[tuple]            # ready to insert, in `(guild_id, *spec.columns)` order
    skipped: int = 0             # source rows dropped because a role/channel had no counterpart
    overwritten: int = 0         # existing destination rows this will replace


@dataclass
class MigrationPlan:
    source_id: int
    source_name: str
    dest_id: int
    dest_name: str
    tables: list[TablePlan]
    warnings: list[str]          # things that won't transfer exactly -- the user must OK these
    notes: list[str]             # purely informational

    @property
    def row_count(self) -> int:
        return sum(len(t.rows) for t in self.tables)

    def has(self, table: str) -> bool:
        return any(t.spec.table == table and t.rows for t in self.tables)

    def summary_lines(self) -> list[str]:
        lines = []
        for t in self.tables:
            if not t.rows and not t.skipped:
                continue
            line = f"**{t.spec.label}**: {len(t.rows):,}"
            if t.skipped:
                line += f" ({t.skipped:,} skipped)"
            lines.append(line)
        return lines
# endregion


class _Planner:
    def __init__(self, source: Guild, dest: Guild):
        self.source, self.dest = source, dest
        self.rm = Remapper(source, dest)
        self.tables: list[TablePlan] = []
        self.extra_warnings: list[str] = []
        self.overwrite_warnings: list[str] = []
        self.notes: list[str] = []
        self._member_ids: set[int] = set()
        self._unearnable: list[str] = []     # achievements whose role condition has no counterpart

    async def build(self) -> MigrationPlan:
        pool = db.get_pool()
        for spec in SPECS:
            if spec.optional and not await pool.fetchval("SELECT to_regclass($1) IS NOT NULL", spec.table):
                continue
            tp = await self._build_table(spec)
            if tp is not None:
                self.tables.append(tp)

        warnings = self.rm.warnings() + self.extra_warnings + self.overwrite_warnings
        if self._unearnable:
            names = ", ".join(f"**{n}**" for n in self._unearnable)
            warnings.append(
                f"These achievements have a role condition with no match here, so they can't be earned until "
                f"you edit them: {names}.")

        active_polls = await pool.fetchval(
            "SELECT COUNT(*) FROM polls WHERE guild_id=$1 AND ended=0", self.source.id, timeout=_DB_TIMEOUT)
        if active_polls:
            warnings.append(
                f"**{active_polls:,}** active poll(s) can't be moved, because a poll is tied to a message in the "
                f"old server. They'll keep running there but won't exist here.")

        if self.dest.chunked and self._member_ids:
            absent = sum(1 for uid in self._member_ids if self.dest.get_member(uid) is None)
            if absent:
                self.notes.append(
                    f"**{absent:,}** of the {len(self._member_ids):,} members with XP or achievement data aren't in "
                    f"this server (yet). Their data is kept and applies as soon as they join.")

        return MigrationPlan(self.source.id, self.source.name, self.dest.id, self.dest.name,
                             self.tables, warnings, self.notes)

    # -- generic per-table machinery -----------------------------------------
    async def _build_table(self, spec: TableSpec) -> TablePlan | None:
        pool = db.get_pool()
        cols = ", ".join(spec.columns)
        src_rows = await pool.fetch(
            f"SELECT {cols} FROM {spec.table} WHERE guild_id = $1 {spec.where} {spec.order}",
            self.source.id, timeout=_DB_TIMEOUT)
        if not src_rows:
            return None

        transform = getattr(self, spec.transform) if spec.transform else None
        incoming: list[dict] = []
        skipped = 0
        for rec in src_rows:
            row = dict(rec)
            out = transform(row) if transform else row
            if out is None:
                skipped += 1
                continue
            out["guild_id"] = self.dest.id
            incoming.append(out)

        overwritten = 0
        if incoming:
            existing = await pool.fetch(
                f"SELECT guild_id, {cols} FROM {spec.table} WHERE guild_id = $1",
                self.dest.id, timeout=_DB_TIMEOUT)
            if spec.post:
                getattr(self, spec.post)(incoming, existing)
            overwritten = self._count_overwrites(spec, incoming, existing)
            if overwritten and spec.warn_overwrite:
                n = f"{overwritten:,} entr{'y' if overwritten == 1 else 'ies'}"
                if spec.replace:
                    self.overwrite_warnings.append(
                        f"This server already has **{spec.label}** ({n}); they'll be **deleted and replaced** "
                        f"by the ones from {self.source.name}.")
                else:
                    self.overwrite_warnings.append(
                        f"Existing **{spec.label}** here will be **overwritten** by the matching ones from "
                        f"{self.source.name} ({n}).")

        if spec.table in _MEMBER_TABLES:
            self._member_ids.update(r["user_id"] for r in incoming)

        rows = [(r["guild_id"], *(r[c] for c in spec.columns)) for r in incoming]
        return TablePlan(spec, rows, skipped, overwritten)

    @staticmethod
    def _count_overwrites(spec: TableSpec, incoming: list[dict], existing: list) -> int:
        if not existing:
            return 0
        if spec.replace:
            return len(existing)
        if spec.on_conflict == "nothing":
            return 0                                        # existing rows are kept, not overwritten
        by_key = {tuple(e[k] for k in spec.key): e for e in existing}
        changed = 0
        for row in incoming:
            e = by_key.get(tuple(row[k] for k in spec.key))
            if e is None or (spec.is_default and spec.is_default(e)):
                continue
            if any(e[c] != row[c] for c in spec.columns if c not in spec.key):
                changed += 1
        return changed

    # -- per-table row transforms ----------------------------------------------
    # Each takes a source row (dict) and returns the row to write for the new
    # server, or None to skip it because something it depends on has no
    # counterpart there.

    def _t_auto_roles(self, r: dict) -> dict | None:
        role = self.rm.role(r["role_id"], "auto-roles (skipped)")
        return None if role is None else {**r, "role_id": role}

    def _t_roles_on_messages(self, r: dict) -> dict | None:
        where = "message-triggered role rules (skipped)"
        role = self.rm.role(r["role_id"], where)
        auth_id, auth_ok = r["auth_id"], True
        if r["auth_type"] == "Specific Role":       # `auth_id` is a role only for this auth type
            auth_id = self.rm.role(auth_id, where)
            auth_ok = auth_id is not None
        if role is None or not auth_ok:
            return None
        return {**r, "role_id": role, "auth_id": auth_id}

    def _t_scheduled_roles(self, r: dict) -> dict | None:
        role = self.rm.role(r["role_id"], "scheduled roles (skipped)")
        if role is None:
            return None
        # `assigned_at` is "I already gave them this role"; nothing has been
        # given out in the new server yet.
        return {**r, "role_id": role, "assigned_at": None}

    def _t_birthday_data(self, r: dict) -> dict | None:
        role = self.rm.role(r["role_id"], "birthday role (cleared)") if r["role_id"] not in (None, -1) else None
        chan = self.rm.channel(r["channel_id"], "birthday announcement channel (cleared)") \
            if r["channel_id"] not in (None, -1) else None
        role, chan = (-1 if role is None else role), (-1 if chan is None else chan)
        if role == -1 and chan == -1:               # nothing left worth writing over the destination's settings
            return None
        return {**r, "role_id": role, "channel_id": chan}

    def _t_leave_msgs(self, r: dict) -> dict | None:
        where = "mentions in the leave message (shown as plain text)"
        return {**r,
                "chan": self.rm.channel(r["chan"], "leave-message channel (cleared)") if r["chan"] else None,
                "msg": self.rm.text(r["msg"], where),
                "embed_data": self.rm.json_text(r["embed_data"], where)}

    def _t_achievement_channels(self, r: dict) -> dict | None:
        chan = self.rm.channel(r["channel_id"], "achievement announcement channel (skipped)")
        return None if chan is None else {**r, "channel_id": chan}

    def _t_achievement_defs(self, r: dict) -> dict | None:
        rm = self.rm
        out = dict(r)

        if r["role_rewards"]:
            try:
                rewards = json.loads(r["role_rewards"])
            except ValueError:
                rewards = None
            if isinstance(rewards, list):
                kept = [n for old in rewards if (n := rm.role(old, "achievement role rewards (removed)")) is not None]
                out["role_rewards"] = json.dumps(kept) if kept else None

        if r["trigger_data"]:
            try:
                trigger = json.loads(r["trigger_data"])
            except ValueError:
                trigger = None
            if trigger is not None:
                if self._remap_role_conditions(trigger):
                    self._unearnable.append(r["name"])
                out["trigger_data"] = json.dumps(trigger)
        return out

    def _remap_role_conditions(self, node: Any) -> bool:
        """Rewrites `role` leaves of an achievement condition tree in place.
        Returns True if any role had no counterpart. Such a leaf is left
        pointing at the old ID (rather than deleted) so the tree's shape and
        the author's intent survive for them to fix up."""
        if not isinstance(node, dict):
            return False
        bad = False
        if node.get("type") == "role" and node.get("role_id") is not None:
            new = self.rm.role(node["role_id"], "achievement role conditions (won't match)")
            if new is None:
                bad = True
            else:
                node["role_id"] = new
                role = self.dest.get_role(new)
                if "role_name" in node and role is not None:
                    node["role_name"] = role.name
        for child in node.get("conditions") or []:
            bad = self._remap_role_conditions(child) or bad
        return bad

    def _t_levelling_config(self, r: dict) -> dict | None:
        rm = self.rm
        try:
            xp, levelup, roles = json.loads(r["xp_config"]), json.loads(r["levelup"]), json.loads(r["roles"])
        except (TypeError, ValueError):
            return r

        def channels(ids, where):
            return [n for old in ids or [] if (n := rm.channel(old, where)) is not None]

        msg = xp.setdefault("message", {})
        msg["blacklisted_channels"] = channels(msg.get("blacklisted_channels"), "XP channel blacklist (entries removed)")

        old_whitelist = list(msg.get("whitelisted_channels") or [])
        msg["whitelisted_channels"] = channels(old_whitelist, "XP channel whitelist (entries removed)")
        if old_whitelist and len(msg["whitelisted_channels"]) < len(old_whitelist):
            if msg["whitelisted_channels"]:
                self.extra_warnings.append(
                    f"Only {len(msg['whitelisted_channels'])} of {len(old_whitelist)} channels in the **XP "
                    f"whitelist** have a match here, so XP will only be earned in those.")
            else:
                self.extra_warnings.append(
                    "None of the channels in the **XP whitelist** have a match here, so the whitelist ends up "
                    "empty and XP will be earned in **every** channel.")

        msg["blacklisted_roles"] = [
            n for old in msg.get("blacklisted_roles") or []
            if (n := rm.role(old, "XP role blacklist (entries removed)")) is not None]

        mults = []
        for m in msg.get("multipliers") or []:
            if m.get("type") == "channel":
                new = rm.channel(m.get("id"), "XP multipliers (removed)")
            elif m.get("type") == "role":
                new = rm.role(m.get("id"), "XP multipliers (removed)")
            else:                                   # "global" / "time" multipliers carry no IDs
                mults.append(m)
                continue
            if new is not None:
                mults.append({**m, "id": new})
        msg["multipliers"] = mults

        if isinstance(xp.get("voice"), dict):
            xp["voice"]["blacklisted_channels"] = channels(
                xp["voice"].get("blacklisted_channels"), "voice XP channel blacklist (entries removed)")

        if levelup.get("channel"):
            levelup["channel"] = rm.channel(levelup["channel"], "level-up announcement channel (cleared)")
        levelup["message"] = rm.text(levelup.get("message"), "mentions in the level-up message (shown as plain text)")

        if roles.get("first_place"):
            roles["first_place"] = rm.role(roles["first_place"], "first-place role (cleared)")
        roles["rewards"] = [
            {**rw, "role_id": n} for rw in roles.get("rewards") or []
            if (n := rm.role(rw.get("role_id"), "level reward roles (removed)")) is not None]

        return {**r, "xp_config": json.dumps(xp), "levelup": json.dumps(levelup), "roles": json.dumps(roles)}

    def _t_tags(self, r: dict) -> dict | None:
        where = "mentions in tags (shown as plain text)"
        return {**r, "content": self.rm.text(r["content"], where), "embed_data": self.rm.json_text(r["embed_data"], where)}

    def _post_tags(self, incoming: list[dict], existing: list) -> None:
        """A trigger phrase must stay unique within a server. If an incoming
        tag's phrase is already used by a tag here that this migration isn't
        overwriting, the incoming tag arrives without its trigger."""
        names = {r["name"] for r in incoming}
        taken = {e["trigger_phrase"]: e["name"] for e in existing if e["trigger_phrase"] and e["name"] not in names}
        for r in incoming:
            if r["trigger_phrase"] and r["trigger_phrase"] in taken:
                self.extra_warnings.append(
                    f"Tag **{r['name']}** was copied without its trigger phrase, because the tag "
                    f"**{taken[r['trigger_phrase']]}** here already uses it.")
                r["trigger_phrase"] = None

    def _t_pokemon_config(self, r: dict) -> dict | None:
        chan = self.rm.channel(r["spawn_channel"], "Pokémon spawn channel (cleared; spawns will appear where people chat)") \
            if r["spawn_channel"] else None
        return {**r, "spawn_channel": chan}

    def _t_submissions(self, r: dict) -> dict | None:
        # Deterministic, so running the migration twice doesn't duplicate questions.
        new_id = uuid.uuid5(uuid.NAMESPACE_OID, f"contore-migrate:{self.dest.id}:{r['sub_id']}").hex[:12]
        origin = self.dest.id if r["origin_guild_id"] == self.source.id else r["origin_guild_id"]
        # message_id is the owner's review message; two rows must not share one.
        return {**r, "sub_id": new_id, "message_id": None, "origin_guild_id": origin}


async def build_plan(source: Guild, dest: Guild) -> MigrationPlan:
    """Reads everything that would move from `source` to `dest` and works out
    what can't be carried over exactly. Writes nothing."""
    return await _Planner(source, dest).build()


async def apply_plan(plan: MigrationPlan) -> None:
    """Writes the whole plan in one transaction: either everything lands or,
    if anything fails, nothing does."""
    async with db.get_pool().acquire() as conn:
        async with conn.transaction():
            for tp in plan.tables:
                if not tp.rows:
                    continue
                if tp.spec.replace:
                    await conn.execute(f"DELETE FROM {tp.spec.table} WHERE guild_id = $1", plan.dest_id,
                                       timeout=_DB_TIMEOUT)
                await conn.executemany(_insert_sql(tp.spec), tp.rows, timeout=_DB_TIMEOUT)
