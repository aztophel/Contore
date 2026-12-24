from __future__ import annotations

import re

from pokemon.dex.gamedata import ABILITIES_PATH, ability_description, abilities_data


def display_name(slug: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", slug.lower()).strip().title()


class AbilityFlavorTextRepository:
    def get(self, slug: str) -> str | None:
        return ability_description(slug)


def load_known_ability_slugs(path=ABILITIES_PATH) -> list[str]:
    return sorted(abilities_data(path))


_default_repository = AbilityFlavorTextRepository()


def get_default_repository() -> AbilityFlavorTextRepository:
    return _default_repository


PINCH_ABILITY_TYPE = { "blaze": "Fire", "overgrow": "Grass", "torrent": "Water", "swarm": "Bug" }
NORMAL_CONVERT_ABILITY = { "aerilate": "Flying", "pixilate": "Fairy", "refrigerate": "Ice", "galvanize": "Electric", "dragonize": "Dragon" }
