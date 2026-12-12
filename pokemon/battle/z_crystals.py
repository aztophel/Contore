from __future__ import annotations

from .move_spec import MoveCategory

Z_CRYSTAL_TYPES = {
    "Normalium Z": "Normal", "Fightinium Z": "Fighting", "Flyinium Z": "Flying", "Poisonium Z": "Poison",
    "Groundium Z": "Ground", "Rockium Z": "Rock", "Buginium Z": "Bug", "Ghostium Z": "Ghost", "Steelium Z": "Steel",
    "Firium Z": "Fire", "Waterium Z": "Water", "Grassium Z": "Grass", "Electrium Z": "Electric",
    "Psychium Z": "Psychic", "Icium Z": "Ice", "Dragonium Z": "Dragon", "Darkinium Z": "Dark", "Fairium Z": "Fairy"
}
SIGNATURE_Z = {
    "Pikanium Z": dict(species_id=25, base="volt-tackle", slug="catastropika", name="Catastropika", type="Electric", category=MoveCategory.PHYSICAL, power=210, contact=True),
    "Snorlium Z": dict(species_id=143, base="giga-impact", slug="pulverizing-pancake", name="Pulverizing Pancake", type="Normal", category=MoveCategory.PHYSICAL, power=210, contact=True),
    "Mewnium Z": dict(species_id=151, base="psychic", slug="genesis-supernova", name="Genesis Supernova", type="Psychic", category=MoveCategory.SPECIAL, power=185, terrain="psychic"),
    "Eevium Z": dict(species_id=133, base="last-resort", slug="extreme-evoboost", name="Extreme Evoboost", type="Normal", category=MoveCategory.STATUS, power=None, boost={ "atk": 2, "def": 2, "spa": 2, "spd": 2, "spe": 2 })
}
