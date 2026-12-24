from __future__ import annotations

from datetime import datetime

from core import i18n

GENDER_FORM_SPECIES: dict[int, dict[str, str | None]] = {
    668: { "male": None, "female": "pyroar-female" },
    678: { "male": None, "female": "meowstic-female" },
    876: { "male": None, "female": "indeedee-female" },
    902: { "male": None, "female": "basculegion-female" },
    916: { "male": None, "female": "oinkologne-female" }
}

FORM_CHANGE_RULES: dict[int, list[dict]] = {
    492: [ # Shaymin
        { "from_slug": None, "to_slug": "shaymin-sky", "kind": "item", "item": "Gracidea", "hour_range": (4, 20), "blocked_status": { "freeze" }, "consume_item": True },
        { "from_slug": "shaymin-sky", "to_slug": None, "kind": "auto_revert", "hour_range": (4, 20), "revert_on_status": { "freeze" }}
    ],
    487: [ # Giratina
        { "from_slug": None, "to_slug": "giratina-origin", "kind": "held_item", "item": "Griseous Orb" },
        { "from_slug": "giratina-origin", "to_slug": None, "kind": "held_item_removed", "item": "Griseous Orb" }
    ],
    382: [{ "from_slug": None, "to_slug": "kyogre-primal", "kind": "held_item", "item": "Blue Orb", "battle_only": True }], # Kyogre
    383: [{ "from_slug": None, "to_slug": "groudon-primal", "kind": "held_item", "item": "Red Orb", "battle_only": True }], # Groudon
    555: [ # Darmanitan
        { "ability": "zen-mode", "from_slug": None, "to_slug": "darmanitan-zen", "kind": "hp_threshold", "below_pct": 0.5 },
        { "ability": "zen-mode", "from_slug": "darmanitan-zen", "to_slug": None, "kind": "hp_threshold", "above_pct": 0.5 },
        { "ability": "zen-mode", "from_slug": "darmanitan-galar-standard", "to_slug": "darmanitan-galar-zen", "kind": "hp_threshold", "below_pct": 0.5 },
        { "ability": "zen-mode", "from_slug": "darmanitan-galar-zen", "to_slug": "darmanitan-galar-standard", "kind": "hp_threshold", "above_pct": 0.5 }
    ],
    351: [ # Castform
        { "ability": "forecast", "kind": "weather", "weathers": frozenset({ "sun", "harsh_sun" }), "to_slug": "castform-sunny" },
        { "ability": "forecast", "kind": "weather", "weathers": frozenset({ "rain", "heavy_rain" }), "to_slug": "castform-rainy" },
        { "ability": "forecast", "kind": "weather", "weathers": frozenset({ "hail", "snow" }), "to_slug": "castform-snowy" }
    ],
    386: [ # Deoxys
        { "kind": "item", "item": "Meteorite", "from_slug": None, "to_slug": "deoxys-attack", "consume_item": False },
        { "kind": "item", "item": "Meteorite", "from_slug": "deoxys-attack", "to_slug": "deoxys-defense", "consume_item": False },
        { "kind": "item", "item": "Meteorite", "from_slug": "deoxys-defense", "to_slug": "deoxys-speed", "consume_item": False },
        { "kind": "item", "item": "Meteorite", "from_slug": "deoxys-speed", "to_slug": None, "consume_item": False }
    ],
    421: [{ "ability": "flower-gift", "kind": "weather", "weathers": frozenset({ "sun", "harsh_sun" }), "to_slug": "cherrim-sunshine" }], # Cherrim
    493: [ # Arceus
        { "kind": "held_item_override", "item": "Flame Plate", "to_slug": "arceus-fire" },
        { "kind": "held_item_override", "item": "Splash Plate", "to_slug": "arceus-water" },
        { "kind": "held_item_override", "item": "Zap Plate", "to_slug": "arceus-electric" },
        { "kind": "held_item_override", "item": "Meadow Plate", "to_slug": "arceus-grass" },
        { "kind": "held_item_override", "item": "Icicle Plate", "to_slug": "arceus-ice" },
        { "kind": "held_item_override", "item": "Fist Plate", "to_slug": "arceus-fighting" },
        { "kind": "held_item_override", "item": "Toxic Plate", "to_slug": "arceus-poison" },
        { "kind": "held_item_override", "item": "Earth Plate", "to_slug": "arceus-ground" },
        { "kind": "held_item_override", "item": "Sky Plate", "to_slug": "arceus-flying" },
        { "kind": "held_item_override", "item": "Mind Plate", "to_slug": "arceus-psychic" },
        { "kind": "held_item_override", "item": "Insect Plate", "to_slug": "arceus-bug" },
        { "kind": "held_item_override", "item": "Stone Plate", "to_slug": "arceus-rock" },
        { "kind": "held_item_override", "item": "Draco Plate", "to_slug": "arceus-dragon" },
        { "kind": "held_item_override", "item": "Dread Plate", "to_slug": "arceus-dark" },
        { "kind": "held_item_override", "item": "Iron Plate", "to_slug": "arceus-steel" },
        { "kind": "held_item_override", "item": "Pixie Plate", "to_slug": "arceus-fairy" }
    ],
    641: [ # Tornadus
        { "kind": "item", "item": "Reveal Glass", "from_slug": None, "to_slug": "tornadus-therian", "consume_item": False },
        { "kind": "item", "item": "Reveal Glass", "from_slug": "tornadus-therian", "to_slug": None, "consume_item": False }
    ],
    642: [ # Thundurus
        { "kind": "item", "item": "Reveal Glass", "from_slug": None, "to_slug": "thundurus-therian", "consume_item": False },
        { "kind": "item", "item": "Reveal Glass", "from_slug": "thundurus-therian", "to_slug": None, "consume_item": False }
    ],
    645: [ # Landorus
        { "kind": "item", "item": "Reveal Glass", "from_slug": None, "to_slug": "landorus-therian", "consume_item": False },
        { "kind": "item", "item": "Reveal Glass", "from_slug": "landorus-therian", "to_slug": None, "consume_item": False }
    ],
    646: [], # Kyurem
    649: [ # Genesect
        { "kind": "held_item_override", "item": "Burn Drive", "to_slug": "genesect-burn" },
        { "kind": "held_item_override", "item": "Chill Drive", "to_slug": "genesect-chill" },
        { "kind": "held_item_override", "item": "Douse Drive", "to_slug": "genesect-douse" },
        { "kind": "held_item_override", "item": "Shock Drive", "to_slug": "genesect-shock" }
    ],
    720: [  # Hoopa
        { "kind": "item", "item": "Prison Bottle", "from_slug": None, "to_slug": "hoopa-unbound", "consume_item": False },
        { "kind": "item", "item": "Prison Bottle", "from_slug": "hoopa-unbound", "to_slug": None, "consume_item": False }
    ],
    888: [ # Zacian
        { "from_slug": None, "to_slug": "zacian-crowned", "kind": "held_item", "item": "Rusted Sword" },
        { "from_slug": "zacian-crowned", "to_slug": None, "kind": "held_item_removed", "item": "Rusted Sword" }
    ],
    889: [ # Zamazenta
        { "from_slug": None, "to_slug": "zamazenta-crowned", "kind": "held_item", "item": "Rusted Shield" },
        { "from_slug": "zamazenta-crowned", "to_slug": None, "kind": "held_item_removed", "item": "Rusted Shield" }
    ],
    1017: [ # Ogerpon
        { "kind": "held_item_override", "item": "Wellspring Mask", "to_slug": "ogerpon-wellspring-mask" },
        { "kind": "held_item_override", "item": "Hearthflame Mask", "to_slug": "ogerpon-hearthflame-mask" },
        { "kind": "held_item_override", "item": "Cornerstone Mask", "to_slug": "ogerpon-cornerstone-mask" }
    ]
}


def resolve_item_form_change(
    species_id: int, current_form: str | None, status: str | None, item_name: str, *, hour: int | None = None, lang: str = i18n.DEFAULT_LANGUAGE,
) -> tuple[str | None, bool, str | None]:
    rules = FORM_CHANGE_RULES.get(species_id, [])
    rule = next(
        (r for r in rules if r.get("kind") == "item" and r["item"] == item_name and r["from_slug"] == current_form),
        None)
    if rule is None:
        return None, False, i18n.tr(lang, "pokemon.dex.form_rules.no_effect", item=item_name)

    if status in rule.get("blocked_status", set()):
        return None, False, i18n.tr(lang, "pokemon.dex.form_rules.blocked_by_status")

    lo, hi = rule.get("hour_range", (0, 24))
    check_hour = hour if hour is not None else datetime.now().hour
    if not (lo <= check_hour < hi):
        return None, False, i18n.tr(lang, "pokemon.dex.form_rules.wrong_hour", item=item_name, start=lo, end=hi)

    return rule["to_slug"], rule.get("consume_item", True), None


def resolve_held_item_form(
    species_id: int, held_item: str | None, current_form: str | None, *, in_battle: bool = True
) -> str | None:
    rules = FORM_CHANGE_RULES.get(species_id, [])

    override_rules = [r for r in rules if r.get("kind") == "held_item_override"]
    if override_rules:
        for r in override_rules:
            if held_item == r["item"]:
                return r["to_slug"]
        return None

    if not in_battle:
        battle_only_slugs = { r["to_slug"] for r in rules if r.get("battle_only") and r.get("kind") == "held_item" }
        if current_form in battle_only_slugs:
            return None

    for r in rules:
        kind = r.get("kind")
        if kind not in ("held_item", "held_item_removed"):
            continue
        if r.get("battle_only") and not in_battle:
            continue
        if kind == "held_item" and r["from_slug"] == current_form and held_item == r["item"]:
            return r["to_slug"]
        if kind == "held_item_removed" and r["from_slug"] == current_form and held_item != r["item"]:
            return r["to_slug"]
    return current_form
