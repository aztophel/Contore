from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping

from discord import ChannelType, Guild, Thread

import core.db as db
from core import i18n
from core.db import _LVL_LEVELUP_DEFAULT, _LVL_ROLES_DEFAULT, _LVL_XP_CFG_DEFAULT

_DB_TIMEOUT = 300

_ROLE_MENTION = re.compile(r"<@&(\d+)>")
_CHANNEL_MENTION = re.compile(r"<#(\d+)>")

_CHANNEL_KIND = {
    ChannelType.text: "text", ChannelType.news: "text",
    ChannelType.voice: "voice", ChannelType.stage_voice: "voice",
    ChannelType.forum: "forum", ChannelType.media: "forum",
    ChannelType.category: "category",
}


@dataclass
class _Lookup:
    name: str
    new_id: int | None
    candidates: int = 0
    deleted: bool = False
    is_thread: bool = False
    where: dict[str, None] = field(default_factory=dict)


class Remapper:
    def __init__(self, source: Guild, dest: Guild):
        self.source, self.dest = source, dest
        self._roles: dict[int, _Lookup] = {}
        self._channels: dict[int, _Lookup] = {}
        self._dest_roles = sorted((r for r in dest.roles if not r.is_default()), key=lambda r: -r.position)
        self._dest_channels = sorted(dest.channels, key=lambda c: c.position)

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
        if old_id == self.source.id:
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
        if isinstance(old, Thread):
            return _Lookup(old.name, None, is_thread=True)
        kind = _CHANNEL_KIND.get(old.type)
        pool = [c for c in self._dest_channels if _CHANNEL_KIND.get(c.type) == kind]
        cands = [c for c in pool if c.name == old.name] \
            or [c for c in pool if c.name.casefold() == old.name.casefold()]
        return _Lookup(old.name, cands[0].id if cands else None, len(cands))

    def text(self, s: str | None, where: str) -> str | None:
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

    def warnings(self, lang: str = i18n.DEFAULT_LANGUAGE) -> list[str]:
        missing: list[str] = []
        ambiguous: list[str] = []
        for noun, lookups in (("role", self._roles), ("channel", self._channels)):
            for old_id, lk in lookups.items():
                uses = ", ".join(i18n.tr(lang, w) for w in lk.where)
                if lk.new_id is None:
                    if lk.deleted:
                        key = f"migrate.warn.deleted_{noun}"
                    elif lk.is_thread:
                        key = "migrate.warn.thread"
                    else:
                        key = f"migrate.warn.no_match_{noun}"
                    missing.append(i18n.tr(lang, key, id=old_id, name=lk.name, uses=uses))
                elif lk.candidates > 1:
                    ambiguous.append(i18n.tr(lang, f"migrate.warn.ambiguous_{noun}", name=lk.name, count=lk.candidates, uses=uses))
        return missing + ambiguous


@dataclass(frozen=True)
class TableSpec:
    table: str
    columns: tuple[str, ...]
    key: tuple[str, ...] = ("guild_id",)
    replace: bool = False
    on_conflict: str = "update"
    warn_overwrite: bool = True
    where: str = ""
    order: str = ""
    optional: bool = False
    transform: str = ""
    post: str = ""
    is_default: Callable[[Mapping], bool] | None = None

    @property
    def label_key(self) -> str:
        return f"migrate.label.{self.table}"


def _levelling_row_is_default(row: Mapping) -> bool:
    try:
        return (not row["enabled"]
                and json.loads(row["xp_config"]) == _LVL_XP_CFG_DEFAULT
                and json.loads(row["levelup"]) == _LVL_LEVELUP_DEFAULT
                and json.loads(row["roles"]) == _LVL_ROLES_DEFAULT)
    except (TypeError, ValueError):
        return False


SPECS: tuple[TableSpec, ...] = (
    TableSpec("auto_roles", ("target", "role_id"),
              key=("guild_id", "target", "role_id"), on_conflict="nothing", warn_overwrite=False,
              transform="_t_auto_roles"),
    TableSpec("roles_on_messages",
              ("role_id", "content", "auth_type", "auth_id", "target_type", "target_user",
               "time_limit", "take_role", "sub_match"),
              key=(), replace=True, order="ORDER BY id", transform="_t_roles_on_messages"),
    TableSpec("scheduled_roles",
              ("role_id", "user_id", "date_pattern", "type", "duration", "extra", "assigned_at"),
              key=(), replace=True, order="ORDER BY id", transform="_t_scheduled_roles"),
    TableSpec("birthday_data", ("role_id", "channel_id"),
              transform="_t_birthday_data"),
    TableSpec("leave_msgs", ("msg", "chan", "embed_data", "msg_image_url"),
              transform="_t_leave_msgs"),
    TableSpec("achievement_channels", ("channel_id",),
              transform="_t_achievement_channels"),
    TableSpec("achievement_defs",
              ("achievement_id", "name", "description", "icon", "points", "rarity", "secret",
               "trigger_data", "created_at", "xp_reward", "role_rewards", "sort_order"),
              key=("guild_id", "achievement_id"), transform="_t_achievement_defs"),
    TableSpec("achievements_earned", ("user_id", "achievement_id", "timestamp"),
              key=("guild_id", "user_id", "achievement_id"), on_conflict="nothing", warn_overwrite=False),
    TableSpec("achievement_progress", ("user_id", "metric", "value"),
              key=("guild_id", "user_id", "metric")),
    TableSpec("levelling_config", ("enabled", "xp_config", "levelup", "roles"),
              transform="_t_levelling_config", is_default=_levelling_row_is_default),
    TableSpec("levelling_users",
              ("user_id", "xp", "level", "total_xp", "last_message_ts"),
              key=("guild_id", "user_id")),
    TableSpec("haiku_config", ("enabled",)),
    TableSpec("nitro_config", ("enabled",)),
    TableSpec("tag_config", ("restrict_creation",)),
    TableSpec("tags",
              ("name", "content", "creator_id", "created_at", "uses", "image_url", "embed_data", "trigger_phrase"),
              key=("guild_id", "name"), transform="_t_tags", post="_post_tags"),
    TableSpec("uwu", ("user_id", "type"),
              key=("guild_id", "user_id"), warn_overwrite=False),
    TableSpec("pokemon_config",
              ("enabled", "spawn_channel", "spawn_min", "spawn_chance", "catch_xp",
               "generation", "dex_cap_generation", "restrict_mode"),
              optional=True, transform="_t_pokemon_config"),
    TableSpec("submissions",
              ("sub_id", "type", "question", "submitter_id", "submitter_name", "message_id",
               "origin_guild_id", "status"),
              key=("sub_id",), on_conflict="nothing", warn_overwrite=False,
              where="AND status = 'approved'", transform="_t_submissions"),
)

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


@dataclass
class TablePlan:
    spec: TableSpec
    rows: list[tuple]
    skipped: int = 0
    overwritten: int = 0


@dataclass
class MigrationPlan:
    source_id: int
    source_name: str
    dest_id: int
    dest_name: str
    tables: list[TablePlan]
    warnings: list[str]
    notes: list[str]

    @property
    def row_count(self) -> int:
        return sum(len(t.rows) for t in self.tables)

    def has(self, table: str) -> bool:
        return any(t.spec.table == table and t.rows for t in self.tables)

    def summary_lines(self, lang: str = i18n.DEFAULT_LANGUAGE) -> list[str]:
        lines = []
        for t in self.tables:
            if not t.rows and not t.skipped:
                continue
            key = "migrate.summary.skipped" if t.skipped else "migrate.summary.line"
            lines.append(i18n.tr(lang, key, label=i18n.tr(lang, t.spec.label_key), count=len(t.rows), skipped=t.skipped))
        return lines


class _Planner:
    def __init__(self, source: Guild, dest: Guild, lang: str = i18n.DEFAULT_LANGUAGE):
        self.source, self.dest, self.lang = source, dest, lang
        self.rm = Remapper(source, dest)
        self.tables: list[TablePlan] = []
        self.extra_warnings: list[str] = []
        self.overwrite_warnings: list[str] = []
        self.notes: list[str] = []
        self._member_ids: set[int] = set()
        self._unearnable: list[str] = []

    async def build(self) -> MigrationPlan:
        pool = db.get_pool()
        for spec in SPECS:
            if spec.optional and not await pool.fetchval("SELECT to_regclass($1) IS NOT NULL", spec.table):
                continue
            tp = await self._build_table(spec)
            if tp is not None:
                self.tables.append(tp)

        warnings = self.rm.warnings(self.lang) + self.extra_warnings + self.overwrite_warnings
        if self._unearnable:
            names = ", ".join(f"**{n}**" for n in self._unearnable)
            warnings.append(i18n.tr(self.lang, "migrate.warn.unearnable", names=names))

        active_polls = await pool.fetchval(
            "SELECT COUNT(*) FROM polls WHERE guild_id=$1 AND ended=0", self.source.id, timeout=_DB_TIMEOUT)
        if active_polls:
            warnings.append(i18n.tr(self.lang, "migrate.warn.polls.one" if active_polls == 1 else "migrate.warn.polls.other",
                                    count=active_polls))

        if self.dest.chunked and self._member_ids:
            absent = sum(1 for uid in self._member_ids if self.dest.get_member(uid) is None)
            if absent:
                self.notes.append(i18n.tr(self.lang, "migrate.note.absent_members.one" if absent == 1 else "migrate.note.absent_members.other",
                                          absent=absent, total=len(self._member_ids)))

        return MigrationPlan(self.source.id, self.source.name, self.dest.id, self.dest.name, self.tables, warnings, self.notes)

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
                n = i18n.tr(self.lang, "migrate.entries.one" if overwritten == 1 else "migrate.entries.other", count=overwritten)
                key = "migrate.warn.replaced" if spec.replace else "migrate.warn.overwritten"
                self.overwrite_warnings.append(
                    i18n.tr(self.lang, key, label=i18n.tr(self.lang, spec.label_key), source=self.source.name, n=n))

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
            return 0
        by_key = {tuple(e[k] for k in spec.key): e for e in existing}
        changed = 0
        for row in incoming:
            e = by_key.get(tuple(row[k] for k in spec.key))
            if e is None or (spec.is_default and spec.is_default(e)):
                continue
            if any(e[c] != row[c] for c in spec.columns if c not in spec.key):
                changed += 1
        return changed

    def _t_auto_roles(self, r: dict) -> dict | None:
        role = self.rm.role(r["role_id"], "migrate.where.auto_roles")
        return None if role is None else {**r, "role_id": role}

    def _t_roles_on_messages(self, r: dict) -> dict | None:
        where = "migrate.where.role_rules"
        role = self.rm.role(r["role_id"], where)
        auth_id, auth_ok = r["auth_id"], True
        if r["auth_type"] == "Specific Role":
            auth_id = self.rm.role(auth_id, where)
            auth_ok = auth_id is not None
        if role is None or not auth_ok:
            return None
        return {**r, "role_id": role, "auth_id": auth_id}

    def _t_scheduled_roles(self, r: dict) -> dict | None:
        role = self.rm.role(r["role_id"], "migrate.where.scheduled_roles")
        if role is None:
            return None
        return {**r, "role_id": role, "assigned_at": None}

    def _t_birthday_data(self, r: dict) -> dict | None:
        role = self.rm.role(r["role_id"], "migrate.where.birthday_role") if r["role_id"] not in (None, -1) else None
        chan = self.rm.channel(r["channel_id"], "migrate.where.birthday_channel") \
            if r["channel_id"] not in (None, -1) else None
        role, chan = (-1 if role is None else role), (-1 if chan is None else chan)
        if role == -1 and chan == -1:
            return None
        return {**r, "role_id": role, "channel_id": chan}

    def _t_leave_msgs(self, r: dict) -> dict | None:
        where = "migrate.where.leave_mentions"
        return {**r,
                "chan": self.rm.channel(r["chan"], "migrate.where.leave_channel") if r["chan"] else None,
                "msg": self.rm.text(r["msg"], where),
                "embed_data": self.rm.json_text(r["embed_data"], where)}

    def _t_achievement_channels(self, r: dict) -> dict | None:
        chan = self.rm.channel(r["channel_id"], "migrate.where.achievement_channel")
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
                kept = [n for old in rewards if (n := rm.role(old, "migrate.where.achievement_rewards")) is not None]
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
        if not isinstance(node, dict):
            return False
        bad = False
        if node.get("type") == "role" and node.get("role_id") is not None:
            new = self.rm.role(node["role_id"], "migrate.where.achievement_conditions")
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
        msg["blacklisted_channels"] = channels(msg.get("blacklisted_channels"), "migrate.where.xp_channel_blacklist")

        old_whitelist = list(msg.get("whitelisted_channels") or [])
        msg["whitelisted_channels"] = channels(old_whitelist, "migrate.where.xp_channel_whitelist")
        if old_whitelist and len(msg["whitelisted_channels"]) < len(old_whitelist):
            if msg["whitelisted_channels"]:
                self.extra_warnings.append(i18n.tr(self.lang, "migrate.warn.whitelist_partial",
                                                   kept=len(msg["whitelisted_channels"]), total=len(old_whitelist)))
            else:
                self.extra_warnings.append(i18n.tr(self.lang, "migrate.warn.whitelist_empty"))

        msg["blacklisted_roles"] = [
            n for old in msg.get("blacklisted_roles") or []
            if (n := rm.role(old, "migrate.where.xp_role_blacklist")) is not None]

        mults = []
        for m in msg.get("multipliers") or []:
            if m.get("type") == "channel":
                new = rm.channel(m.get("id"), "migrate.where.xp_multipliers")
            elif m.get("type") == "role":
                new = rm.role(m.get("id"), "migrate.where.xp_multipliers")
            else:
                mults.append(m)
                continue
            if new is not None:
                mults.append({**m, "id": new})
        msg["multipliers"] = mults

        if isinstance(xp.get("voice"), dict):
            xp["voice"]["blacklisted_channels"] = channels(
                xp["voice"].get("blacklisted_channels"), "migrate.where.voice_xp_blacklist")

        if levelup.get("channel"):
            levelup["channel"] = rm.channel(levelup["channel"], "migrate.where.levelup_channel")
        levelup["message"] = rm.text(levelup.get("message"), "migrate.where.levelup_mentions")

        if roles.get("first_place"):
            roles["first_place"] = rm.role(roles["first_place"], "migrate.where.first_place_role")
        roles["rewards"] = [
            {**rw, "role_id": n} for rw in roles.get("rewards") or []
            if (n := rm.role(rw.get("role_id"), "migrate.where.level_rewards")) is not None]

        return {**r, "xp_config": json.dumps(xp), "levelup": json.dumps(levelup), "roles": json.dumps(roles)}

    def _t_tags(self, r: dict) -> dict | None:
        where = "migrate.where.tag_mentions"
        return {**r, "content": self.rm.text(r["content"], where), "embed_data": self.rm.json_text(r["embed_data"], where)}

    def _post_tags(self, incoming: list[dict], existing: list) -> None:
        names = {r["name"] for r in incoming}
        taken = {e["trigger_phrase"]: e["name"] for e in existing if e["trigger_phrase"] and e["name"] not in names}
        for r in incoming:
            if r["trigger_phrase"] and r["trigger_phrase"] in taken:
                self.extra_warnings.append(i18n.tr(self.lang, "migrate.warn.tag_trigger", name=r["name"], other=taken[r["trigger_phrase"]]))
                r["trigger_phrase"] = None

    def _t_pokemon_config(self, r: dict) -> dict | None:
        chan = self.rm.channel(r["spawn_channel"], "migrate.where.pokemon_channel") \
            if r["spawn_channel"] else None
        return {**r, "spawn_channel": chan}

    def _t_submissions(self, r: dict) -> dict | None:
        new_id = uuid.uuid5(uuid.NAMESPACE_OID, f"contore-migrate:{self.dest.id}:{r['sub_id']}").hex[:12]
        origin = self.dest.id if r["origin_guild_id"] == self.source.id else r["origin_guild_id"]
        return {**r, "sub_id": new_id, "message_id": None, "origin_guild_id": origin}


async def build_plan(source: Guild, dest: Guild, lang: str = i18n.DEFAULT_LANGUAGE) -> MigrationPlan:
    return await _Planner(source, dest, lang).build()


async def apply_plan(plan: MigrationPlan) -> None:
    async with db.get_pool().acquire() as conn:
        async with conn.transaction():
            for tp in plan.tables:
                if not tp.rows:
                    continue
                if tp.spec.replace:
                    await conn.execute(f"DELETE FROM {tp.spec.table} WHERE guild_id = $1", plan.dest_id,
                                       timeout=_DB_TIMEOUT)
                await conn.executemany(_insert_sql(tp.spec), tp.rows, timeout=_DB_TIMEOUT)
