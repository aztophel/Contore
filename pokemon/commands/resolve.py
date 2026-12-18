from __future__ import annotations

import logging
import re
from difflib import get_close_matches

from discord import Interaction, SelectOption
from discord.ui import Select, View
from discord.utils import MISSING

from core import i18n

from pokemon.commands import repository
from pokemon.commands.display import pokemoji, pokemon_display_name
from pokemon.dex.species import get_default_repository as get_species_repo


log = logging.getLogger(__name__)

_QTY_SUFFIX = re.compile(r"\s*\(\s*[×xX]?\s*\d+\s*\)\s*$")


def strip_item_label(text: str) -> str:
    return _QTY_SUFFIX.sub("", text).strip()


async def find_pokemon_by_query(
    user_id: int, query: str, candidates: list[dict] | None = None
) -> list[dict]:
    query = query.strip()
    species_repo = get_species_repo()

    if query.isdigit():
        if candidates is not None:
            p = next((c for c in candidates if c["id"] == int(query)), None)
        else:
            p = await repository.get_pokemon(int(query))
            if p and await repository.pokemon_is_gts_listed(p["id"]):
                p = None
        return [p] if p and p["owner_id"] == user_id else []

    owned = candidates if candidates is not None else await repository.get_user_pokemon(user_id)
    q_lower = query.lower()

    def species_name(p: dict) -> str:
        sp = species_repo.get(p["species_id"])
        return sp.name if sp else ""

    exact = [p for p in owned if p.get("nickname") and p["nickname"].lower() == q_lower]
    if exact:
        return exact
    exact = [p for p in owned if species_name(p).lower() == q_lower]
    if exact:
        return exact

    labels: dict[str, dict] = {}
    for p in owned:
        sp_name = species_name(p)
        if p.get("nickname"):
            labels[p["nickname"]] = p
        if sp_name:
            labels.setdefault(sp_name, p)
        if sp_name and p.get("nickname"):
            labels.setdefault(f"{p['nickname']} ({sp_name})", p)

    close = get_close_matches(query, list(labels.keys()), n=15, cutoff=0.5)
    if not close:
        close = [k for k in labels if q_lower in k.lower()]

    seen: set[int] = set()
    results: list[dict] = []
    for k in close:
        p = labels[k]
        if p["id"] not in seen:
            seen.add(p["id"])
            results.append(p)
    return results


class PokemonPickView(View):
    def __init__(self, user_id: int, matches: list[dict], lang: str = i18n.DEFAULT_LANGUAGE):
        super().__init__(timeout=60)
        self.user_id = user_id
        self.chosen: dict | None = None
        species_repo = get_species_repo()

        def _species_name(pid: int) -> str:
            sp = species_repo.get(pid)
            return sp.name if sp else "?"

        options = [
            SelectOption(
                label=pokemon_display_name(p)[:25], value=str(p["id"]), emoji=pokemoji(p),
                description=(
                    f"{_species_name(p['species_id'])} \u200b · \u200b "
                    f"Lv.{p['level']} \u200b · \u200b #{p['id']}")[:100]
            )
            for p in matches[:25]
        ]
        sel = Select(placeholder=i18n.tr(lang, "pokemon.resolve.choose"), options=options)
        sel.callback = self._on_pick
        self.add_item(sel)

    async def interaction_check(self, ctx: Interaction) -> bool:
        lang = await i18n.get_user_language(ctx.user.id)
        if ctx.user.id != self.user_id:
            await ctx.response.send_message(i18n.tr(lang, "pokemon.resolve.not_yours"), ephemeral=True)
            return False
        return True

    async def _on_pick(self, ctx: Interaction):
        self.chosen = await repository.get_pokemon(int(ctx.data["values"][0]))
        await ctx.response.defer()
        self.stop()


async def respond(ctx: Interaction, content: str | None = None, **kwargs):
    if ctx.response.is_done():
        if kwargs.get("ephemeral") is not None:
            ephemeral = kwargs["ephemeral"]
            if ctx.response._parent.message and ctx.response._parent.message.flags.ephemeral != ephemeral:
                await ctx.followup.send(content or MISSING, **kwargs)
                return
        ephemeral = kwargs.get("ephemeral", False)
        attachments = []
        try:
            kwargs.pop("ephemeral", None)
            if kwargs.get("file") is not None:
                attachments.append(kwargs.pop("file"))
            if kwargs.get("files") is not None:
                attachments.extend(kwargs.pop("files"))
            kwargs.setdefault("view", None)
            await ctx.edit_original_response(content=content, attachments=attachments, **kwargs)
        except Exception:
            log.exception("Editing the original response failed; sending a follow-up instead")
            await ctx.followup.send(content or MISSING, ephemeral=ephemeral, files=attachments, **kwargs)
    else:
        await ctx.response.send_message(content, **kwargs)


async def resolve_owned_pokemon(
    ctx: Interaction, query: str, candidates: list[dict] | None = None
) -> dict | None:
    matches = await find_pokemon_by_query(ctx.user.id, query, candidates)
    if not matches:
        return None
    if len(matches) == 1:
        return matches[0]

    lang = await i18n.get_user_language(ctx.user.id)
    view = PokemonPickView(ctx.user.id, matches, lang)
    await respond(
        ctx, i18n.tr(lang, "pokemon.resolve.found", count=len(matches), query=query),
        view=view, ephemeral=True
    )
    await view.wait()
    return view.chosen
