"""Mega Evolution, following Pokémon Showdown's rules:

* a Pokémon can Mega Evolve if it holds the stone for its species (Rayquaza: if it knows Dragon Ascent);
* each trainer gets one Mega Evolution per battle, and it's permanent until the battle ends (it is not saved to the Pokémon);
* it happens after switches and before moves; in Gen 7+ the Pokémon's new Speed decides its move order, in Gen 6 the old one does;
* the Mega's new ability replaces the old one and activates immediately (Mega Charizard Y brings out the sun).

Here a trainer additionally needs a Mega Ring in their bag (the bot's own rule)."""
from __future__ import annotations

from typing import TYPE_CHECKING

from ..dex.items_repo import MEGA_STONES
from ..dex.species import SpeciesForm
from ..dex.species import get_default_repository as _species_repo
from .ability_util import set_ability

if TYPE_CHECKING:
    from .battler import Battler
    from .engine import BattleEngine

RAYQUAZA_ID = 384


def mega_form_for(battler: Battler) -> SpeciesForm | None:
    """The Mega forme this Pokémon could take, ignoring whose turn it is or whether the trainer already used theirs."""
    ident = battler.identity
    if battler.mega_evolved or battler.transformed_into is not None:
        return None
    species = _species_repo().get(ident.species_id)
    if species is None or not species.mega_forms:
        return None
    stone = MEGA_STONES.get(ident.held_item or "")
    if stone is not None:
        if stone["species_id"] != species.id:
            return None
        suffix = stone.get("form_suffix")
        if suffix is None:
            return species.mega_forms[0]
        return next((f for f in species.mega_forms if f.slug.endswith(f"-{suffix}")), None)
    if species.id == RAYQUAZA_ID and any(s.move_slug == "dragon-ascent" for s in battler.moves.slots):
        return species.mega_forms[0]
    return None


def mega_owner(battler: Battler):
    """Who the Mega Evolution allowance belongs to: the Pokémon's trainer (sides can hold several in team battles)."""
    side = battler.side
    return battler.owner_id if battler.owner_id is not None else getattr(side, "trainer_id", None)


def mega_status(engine: BattleEngine, battler: Battler) -> tuple[str, SpeciesForm] | None:
    """None when Mega Evolution isn't on the table for this Pokémon at all (hide the button);
    ("ready", form) when it can Mega Evolve now; ("spent", form) when it could, but the trainer already used theirs."""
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
    rest = form.name.replace(base, "", 1).replace("Mega", "", 1).strip()      # "Charizard Mega X" -> "X"
    return f"Mega {base}" + (f" {rest}" if rest else "")


async def perform_mega_evolution(engine: BattleEngine, battle_ctx, user: Battler) -> None:
    form = mega_form_for(user)
    if form is None:
        return
    side, owner = user.side, mega_owner(user)
    side.mega_used.add(owner)

    item = user.identity.held_item
    if item in MEGA_STONES:
        engine.log.append(f"**{user.name}**'s **{item}** is reacting to the Mega Ring!")
    user.mega_evolved = True
    user.current_species = {"types": list(form.types), "base_stats": dict(form.base_stats)}
    user.render_form = form.slug
    try:        # lazily: the battle package shouldn't need the Discord-side display code just to run
        from pokemon.commands.display import species_emoji
        user.identity.emoji = str(species_emoji(user.identity.species_id, user.identity.shiny, form.slug))
    except Exception:
        pass
    engine.log.append(f"**{user.name}** has Mega Evolved into **{mega_display_name(user, form)}**!")

    if form.abilities:
        set_ability(battle_ctx, user, form.abilities[0].name)
        start = getattr(engine.abilities.get(user.identity.ability_slug), "on_switch_in", None)
        if start is not None:
            await start(battle_ctx, user)
