from __future__ import annotations

from core.choices import ChoiceSet
from pokemon.battle.gimmick_data import TERA_TYPES
from pokemon.commands.spawning import NATURES

GENDER = ChoiceSet(("Male", "Female", "Genderless"))
NATURE = ChoiceSet(NATURES)
RANDOM_TERA = "random"
TERA_TYPE = ChoiceSet({ **{ t: t for t in TERA_TYPES}, RANDOM_TERA: "Random (rolled each battle)" })
