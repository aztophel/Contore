from __future__ import annotations

import re
from difflib import get_close_matches

from discord import Interaction
from discord.app_commands import Choice

from pokemon.dex.species import Species
from pokemon.dex.species import get_default_repository as get_species_repo

_FUZZY_CUTOFF = 0.6

# Autocomplete labels look like "#700 Sylveon", but people also type "#700", "700" or "700 sylveon".
_DEX_LABEL = re.compile(r"^#?\s*(\d+)(?!\w)\s*(.*)$")


def parse_dex_query(query: str) -> tuple[str | None, str]:
    """Split a species query into (dex-number digits or None, remaining name text)."""
    text = query.strip()
    m = _DEX_LABEL.match(text)
    if m is None:
        return None, text
    return m.group(1), m.group(2).strip()


def _squash(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def resolve_species(query: str, *, fuzzy: bool = False) -> Species | None:
    """Find a species from a dex number, an autocomplete label, or a name.

    Order: dex number (an id wins over any name that follows it, so "#700 Sylveon" is #700), exact name, name
    containing the text, then ignoring punctuation. With ``fuzzy=True`` it finally falls back to the closest name,
    which is only for lookups where a wrong guess is harmless (it is off for things that create or change data).
    """
    repo = get_species_repo()
    digits, name = parse_dex_query(query)
    if digits is not None:
        sp = repo.get(int(digits))
        if sp is not None or not name:
            return sp
    q_lower = name.lower().replace("-", " ")
    if not q_lower:
        return None

    all_species = repo.all()
    found = (
        next((s for s in all_species if s.name.lower() == q_lower), None)
        or next((s for s in all_species if q_lower in s.name.lower()), None)
    )
    if found is not None:
        return found
    squashed = _squash(q_lower)
    if squashed:
        found = next((s for s in all_species if _squash(s.name) == squashed), None)
        if found is not None:
            return found
    if not fuzzy:
        return None
    by_name = {s.name.lower(): s for s in all_species}
    close = get_close_matches(q_lower, by_name.keys(), n=1, cutoff=_FUZZY_CUTOFF)
    return by_name[close[0]] if close else None


async def species_autocomplete(ctx: Interaction, current: str) -> list[Choice[str]]:
    all_species = get_species_repo().all()
    digits, name = parse_dex_query(current)
    q = name.lower().replace("-", " ")
    squashed = _squash(q)
    results: list[Species] = []
    seen: set[int] = set()

    def add(sp: Species) -> None:
        if sp.id not in seen and len(results) < 25:
            seen.add(sp.id)
            results.append(sp)

    def add_by_name() -> None:
        for sp in all_species:
            if sp.name.lower() == q:
                add(sp)
        for sp in all_species:
            lowered = sp.name.lower()
            if q in lowered or (squashed and squashed in _squash(lowered)):
                add(sp)

    def add_by_number() -> None:
        prefix = str(int(digits))
        for sp in all_species:
            if str(sp.id).startswith(prefix):
                add(sp)

    if digits is None:
        add_by_name()
    elif q:
        add_by_name()
        add_by_number()
    else:
        add_by_number()
    if not results and q:
        by_name = {s.name.lower(): s for s in all_species}
        for close in get_close_matches(q, by_name.keys(), n=10, cutoff=_FUZZY_CUTOFF):
            add(by_name[close])
    return [Choice(name=f"#{sp.id:03d} {sp.name}", value=str(sp.id)) for sp in results]
