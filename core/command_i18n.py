"""
app: {
    profile: { -- /profile
        _name: perfil
        show: { -- /profile show
            _name: ver
            _description: Ver un perfil
            _params: {
                user: { -- "user" arg
                    _name: usuario
                    _description: ...
                    _choices: { -- choices by value (a short code; `template` shows which is which)
                        asc: Ascendente
                    }
                }
            }
        }
    }
    _menu: { -- ctx menus
        get_avatar: { _name: Obtener avatar }
    }
    _choices: { -- choice fallbacks by the choice's English name (lower case, underscores)
        common: Común
    }
}

`python -m core.command_i18n template es` prints every key with the English text beside it, and
`python -m core.command_i18n audit` reports typos, values discord would reject and size problems
"""
from __future__ import annotations

import difflib
import re
import sys
import unicodedata
from dataclasses import dataclass, field
from typing import Any, Iterable, Iterator
from importlib import import_module

from discord import Intents, Locale, Object, app_commands
from discord.app_commands import TranslationContextLocation as Where
from discord.ext.commands import Bot, when_mentioned

import config

from core import hyl, i18n

from pokemon.commands.groups import register


ROOT = "app"
MENU = "_menu"
CHOICES = "_choices"
PARAMS = "_params"
SIZE_LIMIT = 8000

_RANK = { "name": 0, "param_name": 1, "description": 2, "param_description": 3, "choice": 4 }


def _command_path(cmd: Any) -> tuple[str, ...]:
    if isinstance(cmd, app_commands.ContextMenu):
        return (MENU, "_".join(cmd.name.lower().split()))
    return tuple(cmd.qualified_name.split())


def _param_path(param: Any) -> tuple[str, ...]:
    return (*_command_path(param.command), PARAMS, str(param.display_name))


def _slug(text: str) -> str:
    return "_".join(re.findall(r"\w+", text.casefold()))


def _key(path: Iterable[str], leaf: str) -> str:
    return ".".join((ROOT, *path, leaf))


@dataclass(frozen=True)
class Item:
    path: tuple[str, ...]
    leaf: str
    text: str
    kind: str
    scope: str
    strict: bool = True
    fallback: str | None = None
    obj: Any = field(default=None, compare=False, repr=False)

    @property
    def key(self) -> str:
        return _key(self.path, self.leaf)

    @property
    def keys(self) -> tuple[str, ...]:
        return (self.key, self.fallback) if self.fallback else (self.key,)

    @property
    def is_name(self) -> bool:
        return self.kind in ("name", "param_name")


def items_of(cmd: Any) -> Iterator[Item]:
    path = _command_path(cmd)
    if isinstance(cmd, app_commands.ContextMenu):
        yield Item(path, "_name", cmd.name, "name", f"menu:{cmd.type.name}", strict=False)
        return

    scope = " ".join(path[:-1])
    yield Item(path, "_name", cmd.name, "name", f"cmd:{scope}")
    if isinstance(cmd, app_commands.Group):
        for child in cmd.commands:
            yield from items_of(child)
        return
    yield Item(path, "_description", cmd.description, "description", "")

    for param in cmd.parameters:
        ppath = _param_path(param)
        yield Item(ppath, "_name", str(param.display_name), "param_name", f"param:{' '.join(path)}")
        yield Item(ppath, "_description", str(param.description), "param_description", "")
        for choice in param.choices:
            yield Item((*ppath, CHOICES), str(choice.value), choice.name, "choice", f"choice:{' '.join(ppath)}",
                       strict=False, fallback=_key((CHOICES,), _slug(choice.name)), obj=choice)


def top_level(tree: app_commands.CommandTree, guild_ids: Iterable[int] = ()) -> list[Any]:
    cmds = list(tree.get_commands())
    for gid in guild_ids:
        cmds += tree.get_commands(guild=Object(gid))
    return cmds


def payload_size(d: Any) -> int:
    if isinstance(d, list):
        return sum(payload_size(i) for i in d if isinstance(i, (dict, list)))

    total = 0
    for k, v in d.items():
        if k in ("name", "description", "value") and isinstance(v, str):
            total += len(v)
        elif k.endswith("_localizations") and v:
            total += sum(len(x) for x in v.values())
        elif isinstance(v, (dict, list)):
            total += payload_size(v)
    return total


def _invalid(item: Item, text: str) -> str | None:
    if item.is_name:
        if not 1 <= len(text) <= 32:
            return "names have to be 1 to 32 characters"
        if item.strict:
            if text != text.lower():
                return "command and option names have to be lower case"
            bad = next((c for c in text if c not in "-_" and unicodedata.category(c)[0] not in "LNM"), None)
            if bad is not None:
                return f"{bad!r} isn't allowed in a command or option name (letters, digits, - and _ only)"
    elif not 1 <= len(text) <= 100:
        return "descriptions and choice names have to be 1 to 100 characters"
    return None


@dataclass
class Plan:
    texts: dict[tuple[str, str], str] = field(default_factory=dict)
    choice_keys: dict[int, str] = field(default_factory=dict)
    problems: list[str] = field(default_factory=list)
    known_keys: set[str] = field(default_factory=set)


def _languages() -> list[tuple[str, tuple[str, ...]]]:
    return [(l.code, l.discord_locales) for l in i18n.available_languages() if l.discord_locales]


def build_plan(tree: app_commands.CommandTree, guild_ids: Iterable[int] = ()) -> Plan:
    plan = Plan()
    order = {l.value: n for n, l in enumerate(Locale)}
    langs = _languages()

    regions = [(0, list(tree.get_commands()))] + [(gid, list(tree.get_commands(guild=Object(gid)))) for gid in guild_ids]
    listed = [(region, top, list(items_of(top))) for region, tops in regions for top in tops]

    defaults: dict[tuple[int, str], set[str]] = {}
    for region, _, items in listed:
        for it in items:
            plan.known_keys.update(it.keys)
            if it.kind == "choice":
                plan.choice_keys[id(it.obj)] = it.key
            if it.is_name or it.kind == "choice":
                defaults.setdefault((region, it.scope), set()).add(it.text)

    taken: dict[tuple[int, str, str], set[str]] = {}
    for region, top, items in listed:
        candidates = []
        for n, it in enumerate(items):
            for code, locales in langs:
                text = next((t for k in it.keys if (t := i18n.lookup(code, k)) is not None), None)
                if text is None or text == it.text:
                    continue
                for loc in locales:
                    candidates.append((_RANK[it.kind], order.get(loc, 99), n, it, code, loc, text))
        candidates.sort(key=lambda c: c[:3])

        used = payload_size(top.to_dict(tree))
        over: dict[str, int] = {}
        for _, _, _, it, code, loc, text in candidates:
            why = _invalid(it, text)
            if why is None and (it.is_name or it.kind == "choice"):
                if text in defaults.get((region, it.scope), ()) or text in taken.get((region, it.scope, loc), ()):
                    why = "another command or option next to it already has that name"
            if why is not None:
                plan.problems.append(f"{code}.hyl: `{it.key}` is `{text}` for {loc}, which Discord would reject: {why}")
                continue
            if used + len(text) > SIZE_LIMIT:
                over[code] = over.get(code, 0) + 1
                continue
            used += len(text)
            taken.setdefault((region, it.scope, loc), set()).add(text)
            plan.texts[(it.key, loc)] = text
        if over:
            plan.problems.append(
                f"/{' '.join(_command_path(top))} would go over Discord's {SIZE_LIMIT}-character limit, "
                "so these were left untranslated: " + ", ".join(f"{n} in {code}" for code, n in sorted(over.items()))
            )
    return plan


def audit(tree: app_commands.CommandTree, guild_ids: Iterable[int] = ()) -> list[str]:
    plan = build_plan(tree, guild_ids)
    problems = list(plan.problems)
    for lang in i18n.available_languages():
        for key in i18n.catalog_keys(lang.code):
            if key.startswith(ROOT + ".") and key not in plan.known_keys:
                close = difflib.get_close_matches(key, plan.known_keys, n=1, cutoff=0.8)
                hint = f" (did you mean `{close[0]}`?)" if close else ""
                problems.append(f"{lang.code}.hyl: `{key}` doesn't match any command, option or choice{hint}")
    return problems


class HylTranslator(app_commands.Translator):
    def __init__(self, tree: app_commands.CommandTree, guild_ids: Iterable[int] = ()):
        self.tree = tree
        self.guild_ids = tuple(guild_ids)
        self._plan: Plan | None = None

    def invalidate(self) -> None:
        self._plan = None

    @property
    def plan(self) -> Plan:
        if self._plan is None:
            self._plan = build_plan(self.tree, self.guild_ids)
            for problem in self._plan.problems:
                print(f"[i18n] app commands: {problem}")
        return self._plan

    async def translate(self, string, locale: Locale, context) -> str | None:
        plan = self.plan
        where, data = context.location, context.data
        if where is Where.choice_name:
            key = plan.choice_keys.get(id(data))
        elif where in (Where.command_name, Where.group_name):
            key = _key(_command_path(data), "_name")
        elif where in (Where.command_description, Where.group_description):
            key = _key(_command_path(data), "_description")
        elif where in (Where.parameter_name, Where.parameter_description):
            key = _key(_param_path(data), "_name" if where is Where.parameter_name else "_description")
        else:
            key = None
        return plan.texts.get((key, locale.value)) if key else None


def export_template(tree: app_commands.CommandTree, code: str, guild_ids: Iterable[int] = ()) -> str:
    out = [
        ROOT + ": {"
    ]
    stack: list[str] = []
    for top in top_level(tree, guild_ids):
        for it in items_of(top):
            path = list(it.path)
            common = 0
            while common < min(len(stack), len(path)) and stack[common] == path[common]:
                common += 1
            while len(stack) > common:
                stack.pop()
                out.append("    " * (len(stack) + 1) + "}")
            for part in path[common:]:
                out.append("    " * (len(stack) + 1) + hyl.escape(part, "key") + ": {")
                stack.append(part)
            have = i18n.lookup(code, it.key)
            indent = "    " * (len(stack) + 1)
            if have is not None:
                out.append(indent + hyl.text_entry(it.leaf, have).replace("\n", "\n" + indent))
            else:
                out.append(f"{indent}-- {it.leaf}: {it.text}")

    while stack:
        stack.pop()
        out.append("    " * (len(stack) + 1) + "}")
    out.append("}")
    return "\n".join(out) + "\n"


async def _load_tree():
    bot = Bot(command_prefix=when_mentioned, intents=Intents.none())
    for ext in config.EXTENSIONS:
        await import_module(ext).setup(bot)
    for module in config.POKEMON_COMMAND_MODULES:
        import_module(module)

    register(bot)
    return bot.tree, [config.HOME_GUILD_ID]


def main(argv: list[str]) -> int:
    import asyncio

    if not argv or argv[0] not in ("audit", "template") or (argv[0] == "template" and len(argv) != 2):
        print("usage: python -m core.command_i18n audit\n       python -m core.command_i18n template LANGUAGE_CODE")
        return 2
    tree, guilds = asyncio.run(_load_tree())
    if argv[0] == "template":
        print(export_template(tree, argv[1], guilds), end="")
        return 0
    problems = audit(tree, guilds)
    for p in problems:
        print(p)
    print(f"{len(problems)} problem(s)" if problems else "no problems")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
