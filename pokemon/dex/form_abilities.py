# TODO: this does not need to be its own file
from __future__ import annotations

from .species import AbilitySlot, Species


def _same(a: str | None, b: str | None) -> bool:
    norm = lambda x: (x or "").lower().replace(" ", "-")      # noqa: E731
    return bool(a) and norm(a) == norm(b)


def _slot_of(ability: str | None, slots: tuple[AbilitySlot, ...]) -> tuple[bool, int] | None:
    hidden_seen = regular_seen = 0
    for slot in slots:
        if _same(ability, slot.name):
            return slot.is_hidden, (hidden_seen if slot.is_hidden else regular_seen)
        if slot.is_hidden:
            hidden_seen += 1
        else:
            regular_seen += 1
    return None


def ability_for_form(species: Species, form_slug: str | None, base_ability: str | None) -> str | None:
    if form_slug is None:
        return base_ability
    form = species.form(form_slug)
    if form is None or not form.abilities:
        return base_ability
    if any(_same(base_ability, s.name) for s in form.abilities):
        return base_ability
    wanted = _slot_of(base_ability, species.abilities)
    regular = [s for s in form.abilities if not s.is_hidden]
    hidden = [s for s in form.abilities if s.is_hidden]
    if wanted is not None:
        is_hidden, index = wanted
        pool = hidden if is_hidden else regular
        if pool:
            return pool[min(index, len(pool) - 1)].name
    return (regular or hidden)[0].name


def resolve_form_change(
    species: Species, old_form: str | None, new_form: str | None, current_ability: str | None, saved_base_ability: str | None
) -> tuple[str | None, str | None]:
    if new_form is None:
        return (saved_base_ability or current_ability), None
    base = saved_base_ability if old_form is not None and saved_base_ability else current_ability
    return ability_for_form(species, new_form, base), base
