from __future__ import annotations

from pokemon.commands import repository
from pokemon.ui.battle_registry import ACTIVE_BATTLES


async def apply_transfer_friendship(base_friendship: int, pokemon_id: int, old_owner: int, new_owner: int) -> None:
    p = await repository.get_pokemon(pokemon_id)
    if not p:
        return
    await repository.save_friendship_memory(pokemon_id, old_owner, p.get("friendship") or 70)
    restored = await repository.get_friendship_memory(pokemon_id, new_owner)
    if restored is not None:
        new_friendship = restored
        await repository.clear_friendship_memory(pokemon_id, new_owner)
    else:
        new_friendship = base_friendship
    await repository.set_pokemon_friendship(pokemon_id, new_friendship)


async def auto_add_to_team(user_id: int, pokemon_id: int) -> bool:
    slots = await repository.get_team_slots(user_id)
    if len(slots) < 6 and pokemon_id not in slots:
        slots.append(pokemon_id)
        await repository.save_team_slots(user_id, slots)
        await repository.mark_rejoined_team(pokemon_id)
        return True
    return False


async def auto_add_received_to_team(user_id: int, pokemon_id: int) -> bool:
    """auto_add_to_team for Pokémon that arrive via /pokemon give, /pokemon trade and the GTS.

    Someone mid-fight keeps the team they started with: the newcomer waits in their box instead of
    being slotted into a team that's currently in use."""
    if user_id in ACTIVE_BATTLES:
        return False
    return await auto_add_to_team(user_id, pokemon_id)
