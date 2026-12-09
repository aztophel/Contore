from __future__ import annotations

from discord import Embed

from pokemon.commands import repository
from pokemon.commands.display import item_display

POKEDEX_MILESTONES: list[dict] = [
    {"id": 1, "name": "Gen I \u200b · \u200b Kanto", "range": (1, 151), "reward_money": 10000,
     "rewards": [(1, "Exp. Share"), (3, "Cherish Ball")]},
    {"id": 2, "name": "Gen II \u200b · \u200b Johto", "range": (152, 251), "reward_money": 10000,
     "rewards": [(5, "Max Revive"), (3, "Cherish Ball")]},
    {"id": 3, "name": "Gen III \u200b · \u200b Hoenn", "range": (252, 386), "reward_money": 10000,
     "rewards": [(2, "Shiny Stone"), (3, "Cherish Ball")]},
    {"id": 4, "name": "Gen IV \u200b · \u200b Sinnoh", "range": (387, 493), "reward_money": 10000,
     "rewards": [(1, "IV Booster"), (1, "Gracidea"), (3, "Cherish Ball")]},
    {"id": 5, "name": "Gen V \u200b · \u200b Unova", "range": (494, 649), "reward_money": 10000,
     "rewards": [(2, "Dream Ball"), (3, "Cherish Ball")]},
    {"id": 6, "name": "Gen VI \u200b · \u200b Kalos", "range": (650, 721), "reward_money": 10000,
     "rewards": [(20, "HP Up"), (20, "Protein"), (20, "Iron"), (3, "Cherish Ball")]},
    {"id": 0, "name": "National \u200b · \u200b All", "range": (1, 721), "reward_money": 50000,
     "rewards": [(1, "Master Ball"), (5, "Cherish Ball")]},
]


# Balls that can't be bought until a Pokédex milestone is complete. "milestones" lists the POKEDEX_MILESTONES ids that
# unlock it (any one of them is enough); the price is per ball, and replaces the ball's `None` shop price.
DEX_BALL_UNLOCKS: dict[str, dict] = {
    "Cherish Ball": {"price": 3_000, "milestones": (1, 2, 3, 4, 5, 6), "requirement": "completing any regional Pokédex"},
    "Dream Ball":   {"price": 70_000, "milestones": (5,), "requirement": "completing the Unovan Pokédex"},
    "Master Ball":  {"price": 100_000, "milestones": (0,), "requirement": "completing the National Pokédex"},
}
_MILESTONES_BY_ID = {m["id"]: m for m in POKEDEX_MILESTONES}


def dex_ball_prices(seen: set[int]) -> dict[str, int]:
    """Shop prices for the dex-gated balls this trainer has unlocked, judged from the species they've registered."""
    unlocked: dict[str, int] = {}
    for ball, rule in DEX_BALL_UNLOCKS.items():
        for mid in rule["milestones"]:
            caught, total = milestone_progress(_MILESTONES_BY_ID[mid], seen)
            if caught >= total:
                unlocked[ball] = rule["price"]
                break
    return unlocked


def milestone_progress(milestone: dict, seen: set[int]) -> tuple[int, int]:
    lo, hi = milestone["range"]
    total = hi - lo + 1
    caught = sum(1 for sid in seen if lo <= sid <= hi)
    return caught, total


async def check_pokedex_milestones(user_id: int, seen: set[int] | None = None) -> list[dict]:
    if seen is None:
        seen = await repository.get_pokedex_seen(user_id)
    claimed = await repository.get_dex_milestones(user_id)
    newly_unlocked = []
    for m in POKEDEX_MILESTONES:
        if m["id"] in claimed:
            continue
        caught, total = milestone_progress(m, seen)
        if caught < total:
            continue
        claimed.add(m["id"])
        await repository.add_pokedollars(user_id, m["reward_money"])
        for qty, item in m.get("rewards", []):
            await repository.add_item(user_id, item, qty)
        newly_unlocked.append(m)
    if newly_unlocked:
        await repository.set_dex_milestones(user_id, claimed)
    return newly_unlocked


async def notify_milestone_unlocked(bot, user_id: int, milestone: dict) -> None:
    try:
        user = bot.get_user(user_id) or await bot.fetch_user(user_id)
        lo, hi = milestone["range"]
        reward_bits = [f"**₽{milestone['reward_money']:,}**"]
        for qty, item in milestone.get("rewards", []):
            reward_bits.append(f"{qty:,}× {item_display(item)}")
        embed = Embed(
            title=f"🏆 Pokédex Milestone Unlocked: {milestone['name']}!",
            description=f"You've caught every species from **#{lo}** to **#{hi}**!\n\n"
                        f"**Rewards:** " + ", ".join(reward_bits),
            color=0xF7B71E)
        await user.send(embed=embed)
    except Exception:
        pass


async def check_and_notify_milestones(bot, user_id: int, seen: set[int] | None = None) -> None:
    for m in await check_pokedex_milestones(user_id, seen):
        await notify_milestone_unlocked(bot, user_id, m)


def milestone_display_lines(seen: set[int]) -> list[str]:
    lines = []
    for m in POKEDEX_MILESTONES:
        caught, total = milestone_progress(m, seen)
        complete = caught >= total
        mark = "✅" if complete else "▫️"
        lines.append(f"{mark} **{m['name']}** — {caught}/{total}")
    return lines
