from __future__ import annotations

import random

from pokemon.commands.repository import add_item, add_pokedollars

_PICKUP_TABLE: list[tuple[int, list[str | None]]] = [
    (30, ["Potion", "Super Potion", "Hyper Potion", "Max Potion", "Full Restore",
          "Full Restore", "Max Revive", "Max Revive", "Max Revive", "Max Revive"]),
    (10, ["Antidote", "Antidote", "Full Heal", "Full Heal", "Sitrus Berry",
          "Sitrus Berry", "Sitrus Berry", "Sitrus Berry", "Sitrus Berry", "Sitrus Berry"]),
    (10, ["Super Potion", "Hyper Potion", "Max Potion", "Full Restore", "Full Restore",
          "Max Revive", "Max Revive", "Max Revive", "Max Revive", "Max Revive"]),
    (10, ["Great Ball", "Ultra Ball", "Ultra Ball", "Ultra Ball", "Ultra Ball",
          "Net Ball", "Dusk Ball", "Dusk Ball", "Dusk Ball", "Dusk Ball"]),
    (10, ["Potion", "Super Potion", "Super Potion", "Hyper Potion", "Hyper Potion",
          "Max Potion", "Max Potion", "Max Potion", "Full Restore", "Full Restore"]),
    (10, ["Full Heal", "Full Heal", "Full Heal", "Full Heal", "Full Heal",
          "Full Heal", "Hyper Potion", "Max Potion", "Full Restore", "Full Restore"]),
    (4, ["X Attack", "X Speed", "X Speed", "X Speed", "X Speed",
         "X Sp. Atk", "X Sp. Atk", "X Sp. Atk", "X Sp. Atk", "X Sp. Atk"]),
    (4, ["X Defense", "X Accuracy", "X Defense", "X Defense", "X Defense",
         "X Sp. Def", "X Sp. Def", "X Sp. Def", "X Sp. Def", "X Sp. Def"]),
    (1, [None] * 10),
    (1, ["Ether", "Ether", "Max Ether", "Max Ether", "Elixir",
         "Elixir", "Max Elixir", "Max Elixir", "Max Elixir", "Max Elixir"]),
]
_PICKUP_MONEY_REWARDS = [500, 1_000, 2_000, 3_000, 5_000, 7_500, 10_000, 15_000, 20_000, 30_000]


def pickup_level_band(level: int) -> int:
    return min(9, max(0, (level - 1) // 10))


async def try_pickup(side) -> list[str]:
    messages: list[str] = []
    for b in side.roster:
        if b.fainted or b.identity.held_item:
            continue

        ability = b._orig_ability_slug or b.identity.ability_slug
        if ability != "pickup" or random.randint(1, 10) != 1:
            continue
        owner = b.owner_id if isinstance(b.owner_id, int) else side.trainer_id
        if not isinstance(owner, int):
            continue

        band = pickup_level_band(b.identity.level)
        row = random.choices(_PICKUP_TABLE, weights=[r[0] for r in _PICKUP_TABLE], k=1)[0]
        item = row[1][band]
        if item is None:
            reward = _PICKUP_MONEY_REWARDS[band]
            await add_pokedollars(owner, reward)
            messages.append(f"**{b.name}**'s Pickup found a Nugget worth **₽{reward:,}**!")
        else:
            await add_item(owner, item, 1)
            messages.append(f"**{b.name}**'s Pickup found a **{item}**!")
    return messages
