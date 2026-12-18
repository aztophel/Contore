from __future__ import annotations

from typing import TYPE_CHECKING

from pokemon.commands.display import species_emoji

from ..dex.items_repo import MEGA_STONES, mega_stone_matches_form
from ..dex.species import SpeciesForm
from ..dex.species import get_default_repository as _species_repo
from .ability_util import set_ability
from .text import bt

if TYPE_CHECKING:
    from .battler import Battler
    from .engine import BattleEngine

RAYQUAZA_ID = 384


def mega_form_for(battler: Battler) -> SpeciesForm | None:
    ident = battler.identity
    if battler.mega_evolved or battler.transformed_into is not None:
        return None
    species = _species_repo().for_generation(ident.species_id, battler.generation)
    if species is None or not species.mega_forms:
        return None
    stone = MEGA_STONES.get(ident.held_item or "")
    if stone is not None:
        if stone["species_id"] != species.id:
            return None
        candidates = [f for f in species.mega_forms if mega_stone_matches_form(stone, f.slug)]
        current = ident.form_slug
        return next((f for f in candidates if current and f.slug == f"{current}-mega"), candidates[0] if candidates else None)
    if species.id == RAYQUAZA_ID and any(s.move_slug == "dragon-ascent" for s in battler.moves.slots):
        return species.mega_forms[0]
    return None


def mega_owner(battler: Battler):
    side = battler.side
    return battler.owner_id if battler.owner_id is not None else getattr(side, "trainer_id", None)


def mega_status(engine: BattleEngine, battler: Battler) -> tuple[str, SpeciesForm] | None:
    if not engine.ruleset.mechanics.has_mega_evolution or battler.fainted or battler.side is None:
        return None
    form = mega_form_for(battler)
    if form is None:
        return None
    owner, side = mega_owner(battler), battler.side
    if owner not in side.mega_rings:
        return None
    return ("spent" if owner in side.mega_used else "ready", form)


def mega_display_name(battler: Battler, form: SpeciesForm) -> str:
    base = battler.identity.species_name
    rest = form.name.replace(base, "", 1).replace("Mega", "", 1).strip()
    return bt("mega.mega_base", base=base) + (f" {rest}" if rest else "")


async def perform_mega_evolution(engine: BattleEngine, battle_ctx, user: Battler) -> None:
    form = mega_form_for(user)
    if form is None:
        return
    side, owner = user.side, mega_owner(user)
    side.mega_used.add(owner)

    item = user.identity.held_item
    if item in MEGA_STONES:
        engine.log.append(bt("mega.user_item_reacting_mega", user=user.name, item=item))
    user.mega_evolved = True
    user.current_species = {"types": list(form.types), "base_stats": dict(form.base_stats)}
    user.render_form = form.slug
    user.identity.emoji = str(species_emoji(user.identity.species_id, user.identity.shiny, form.slug))
    engine.log.append(bt("mega.user_has_mega_evolved", user=user.name, mega_display_name=mega_display_name(user, form)))

    if form.abilities:
        set_ability(battle_ctx, user, form.abilities[0].name)
        start = getattr(engine.abilities.get(user.identity.ability_slug), "on_switch_in", None)
        if start is not None:
            await start(battle_ctx, user)
