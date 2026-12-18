from __future__ import annotations

from pokemon.dex.learnsets_repo import get_default_repository as learnsets
from pokemon.battle.items import registered_item_slugs

from pokemon.dex.species import get_default_repository as species_repo
from .world import registries

# roles: lead, hazard, remove, pivot, wall, pwall, swall, cleric, setup, sweeper, breaker, revenge, weather, stall, utility
SETS: list[tuple] = [
    ("Garchomp", "rough-skin", "Life Orb", "Jolly", ["earthquake", "outrage", "stone-edge", "swords-dance"], {"setup", "sweeper", "breaker"}),
    ("Garchomp", "rough-skin", "Leftovers", "Jolly", ["earthquake", "dragon-claw", "stealth-rock", "toxic"], {"hazard", "lead", "utility"}),
    ("Tyranitar", "sand-stream", "Leftovers", "Adamant", ["crunch", "stone-edge", "earthquake", "dragon-dance"], {"setup", "sweeper", "weather"}),
    ("Tyranitar", "sand-stream", "Choice Band", "Adamant", ["crunch", "stone-edge", "earthquake", "superpower"], {"breaker", "weather"}),
    ("Excadrill", "sand-rush", "Life Orb", "Jolly", ["earthquake", "iron-head", "rock-slide", "swords-dance"], {"setup", "sweeper"}),
    ("Excadrill", "sand-force", "Focus Sash", "Jolly", ["rapid-spin", "earthquake", "iron-head", "rock-slide"], {"remove", "lead"}),
    ("Scizor", "technician", "Life Orb", "Adamant", ["bullet-punch", "u-turn", "superpower", "swords-dance"], {"pivot", "revenge", "setup"}),
    ("Scizor", "technician", "Choice Band", "Adamant", ["bullet-punch", "u-turn", "knock-off", "superpower"], {"breaker", "pivot", "revenge"}),
    ("Heatran", "flash-fire", "Leftovers", "Timid", ["lava-plume", "earth-power", "stealth-rock", "toxic"], {"hazard", "lead", "wall"}),
    ("Heatran", "flash-fire", "Choice Specs", "Modest", ["fire-blast", "earth-power", "flash-cannon", "dark-pulse"], {"breaker"}),
    ("Ferrothorn", "iron-barbs", "Leftovers", "Relaxed", ["thunder-wave", "spikes", "power-whip", "gyro-ball"], {"hazard", "wall", "lead", "stall"}),
    ("Skarmory", "sturdy", "Leftovers", "Impish", ["spikes", "roost", "brave-bird", "whirlwind"], {"hazard", "pwall", "wall", "stall"}),
    ("Blissey", "natural-cure", "Leftovers", "Bold", ["soft-boiled", "toxic", "seismic-toss", "heal-bell"], {"swall", "cleric", "wall", "stall"}),
    ("Chansey", "natural-cure", "Eviolite", "Bold", ["soft-boiled", "seismic-toss", "toxic", "heal-bell"], {"swall", "wall", "stall"}),
    ("Gengar", "cursed-body", "Life Orb", "Timid", ["shadow-ball", "sludge-bomb", "focus-blast", "thunderbolt"], {"sweeper", "breaker"}),
    ("Gengar", "cursed-body", "Focus Sash", "Timid", ["shadow-ball", "sludge-bomb", "will-o-wisp", "destiny-bond"], {"lead", "utility"}),
    ("Alakazam", "magic-guard", "Life Orb", "Timid", ["psychic", "shadow-ball", "focus-blast", "calm-mind"], {"sweeper", "setup"}),
    ("Gyarados", "intimidate", "Lum Berry", "Adamant", ["dragon-dance", "waterfall", "earthquake", "stone-edge"], {"setup", "sweeper"}),
    ("Salamence", "intimidate", "Life Orb", "Adamant", ["dragon-dance", "outrage", "earthquake", "fire-blast"], {"setup", "sweeper"}),
    ("Salamence", "intimidate", "Leftovers", "Jolly", ["roost", "dragon-dance", "outrage", "earthquake"], {"setup", "sweeper"}),
    ("Dragonite", "multiscale", "Lum Berry", "Adamant", ["dragon-dance", "outrage", "extreme-speed", "earthquake"], {"setup", "sweeper", "revenge"}),
    ("Starmie", "natural-cure", "Leftovers", "Timid", ["hydro-pump", "ice-beam", "thunderbolt", "rapid-spin"], {"remove", "sweeper"}),
    ("Starmie", "natural-cure", "Life Orb", "Timid", ["surf", "psyshock", "ice-beam", "recover"], {"sweeper", "utility"}),
    ("Latios", "levitate", "Life Orb", "Timid", ["psyshock", "surf", "ice-beam", "recover"], {"sweeper", "breaker"}),
    ("Latias", "levitate", "Leftovers", "Timid", ["calm-mind", "dragon-pulse", "psyshock", "roost"], {"setup", "wall", "sweeper"}),
    ("Infernape", "blaze", "Life Orb", "Naive", ["close-combat", "flare-blitz", "u-turn", "grass-knot"], {"sweeper", "breaker", "pivot"}),
    ("Breloom", "technician", "Life Orb", "Jolly", ["spore", "mach-punch", "bullet-seed", "swords-dance"], {"setup", "sweeper", "revenge"}),
    ("Conkeldurr", "guts", "Flame Orb", "Adamant", ["drain-punch", "mach-punch", "knock-off", "bulk-up"], {"setup", "breaker", "sweeper"}),
    ("Toxicroak", "dry-skin", "Life Orb", "Adamant", ["swords-dance", "drain-punch", "sucker-punch", "gunk-shot"], {"setup", "sweeper", "revenge"}),
    ("Mamoswine", "thick-fat", "Life Orb", "Jolly", ["ice-shard", "earthquake", "knock-off", "stone-edge"], {"breaker", "revenge"}),
    ("Magnezone", "magnet-pull", "Leftovers", "Modest", ["thunderbolt", "flash-cannon", "substitute", "volt-switch"], {"pivot", "breaker", "utility"}),
    ("Jirachi", "serene-grace", "Leftovers", "Jolly", ["iron-head", "ice-punch", "u-turn", "wish"], {"pivot", "utility", "cleric"}),
    ("Clefable", "magic-guard", "Leftovers", "Bold", ["calm-mind", "moonblast", "soft-boiled", "thunder-wave"], {"setup", "wall", "swall"}),
    ("Gliscor", "poison-heal", "Toxic Orb", "Impish", ["earthquake", "roost", "protect", "substitute"], {"pwall", "wall", "stall", "utility"}),
    ("Hippowdon", "sand-stream", "Leftovers", "Impish", ["earthquake", "slack-off", "stealth-rock", "toxic"], {"hazard", "lead", "pwall", "weather", "wall"}),
    ("Forretress", "sturdy", "Leftovers", "Relaxed", ["spikes", "rapid-spin", "gyro-ball", "volt-switch"], {"hazard", "remove", "lead", "pwall"}),
    ("Rhyperior", "solid-rock", "Life Orb", "Adamant", ["earthquake", "stone-edge", "megahorn", "rock-polish"], {"breaker", "setup", "sweeper"}),
    ("Volcarona", "flame-body", "Leftovers", "Timid", ["quiver-dance", "fire-blast", "bug-buzz", "giga-drain"], {"setup", "sweeper"}),
    ("Zapdos", "pressure", "Leftovers", "Timid", ["thunderbolt", "heat-wave", "roost", "hidden-power"], {"pivot", "wall", "sweeper"}),
    ("Swampert", "torrent", "Leftovers", "Relaxed", ["waterfall", "earthquake", "ice-punch", "stealth-rock"], {"hazard", "wall", "lead"}),
    ("Slowbro", "regenerator", "Leftovers", "Bold", ["scald", "slack-off", "thunder-wave", "psyshock"], {"wall", "pwall", "utility"}),
    ("Vaporeon", "water-absorb", "Leftovers", "Bold", ["scald", "wish", "protect", "toxic"], {"wall", "cleric", "stall"}),
    ("Umbreon", "synchronize", "Leftovers", "Careful", ["foul-play", "wish", "protect", "toxic"], {"swall", "wall", "stall", "cleric"}),
    ("Weavile", "pressure", "Life Orb", "Jolly", ["ice-shard", "knock-off", "low-kick", "swords-dance"], {"revenge", "setup", "sweeper"}),
    ("Lucario", "inner-focus", "Life Orb", "Naive", ["close-combat", "extreme-speed", "bullet-punch", "swords-dance"], {"sweeper", "setup", "revenge"}),
    ("Machamp", "no-guard", "Life Orb", "Adamant", ["close-combat", "stone-edge", "bullet-punch", "knock-off"], {"breaker"}),
    ("Bisharp", "defiant", "Life Orb", "Adamant", ["swords-dance", "iron-head", "knock-off", "low-kick"], {"setup", "sweeper", "revenge"}),
    ("Mienshao", "regenerator", "Life Orb", "Jolly", ["high-jump-kick", "u-turn", "stone-edge", "knock-off"], {"pivot", "breaker"}),
    ("Azumarill", "huge-power", "Sitrus Berry", "Adamant", ["aqua-jet", "play-rough", "waterfall", "belly-drum"], {"setup", "sweeper", "revenge"}),
    ("Crobat", "infiltrator", "Life Orb", "Jolly", ["brave-bird", "u-turn", "roost", "taunt"], {"pivot", "utility"}),
    ("Porygon2", "trace", "Eviolite", "Bold", ["recover", "ice-beam", "thunderbolt", "toxic"], {"wall", "swall"}),
    ("Cresselia", "levitate", "Leftovers", "Bold", ["moonlight", "psychic", "ice-beam", "thunder-wave"], {"wall", "swall", "pwall", "stall"}),
    ("Suicune", "pressure", "Leftovers", "Calm", ["calm-mind", "scald", "rest", "sleep-talk"], {"setup", "wall", "swall", "stall"}),
    ("Reuniclus", "magic-guard", "Life Orb", "Quiet", ["calm-mind", "psychic", "focus-blast", "recover"], {"setup", "sweeper", "wall"}),
    ("Mandibuzz", "overcoat", "Leftovers", "Impish", ["foul-play", "roost", "taunt", "toxic"], {"pwall", "wall", "stall", "utility"}),
    ("Chandelure", "flash-fire", "Choice Specs", "Modest", ["shadow-ball", "fire-blast", "energy-ball", "trick"], {"breaker"}),
    ("Hydreigon", "levitate", "Life Orb", "Timid", ["dark-pulse", "dragon-pulse", "flamethrower", "roost"], {"sweeper", "breaker"}),
    ("Talonflame", "gale-wings", "Life Orb", "Jolly", ["brave-bird", "flare-blitz", "u-turn", "roost"], {"revenge", "pivot", "sweeper"}),
    ("Greninja", "protean", "Life Orb", "Timid", ["hydro-pump", "ice-beam", "dark-pulse", "u-turn"], {"sweeper", "pivot", "breaker"}),
    ("Heracross", "guts", "Flame Orb", "Adamant", ["close-combat", "megahorn", "knock-off", "facade"], {"breaker", "sweeper"}),
    ("Gastrodon", "storm-drain", "Leftovers", "Relaxed", ["scald", "recover", "toxic", "earthquake"], {"wall", "swall", "stall"}),
    ("Amoonguss", "regenerator", "Black Sludge", "Calm", ["spore", "giga-drain", "sludge-bomb", "protect"], {"wall", "utility", "stall"}),
    ("Tentacruel", "clear-body", "Black Sludge", "Timid", ["scald", "toxic-spikes", "rapid-spin", "sludge-bomb"], {"hazard", "remove", "wall", "lead"}),
    ("Metagross", "clear-body", "Life Orb", "Jolly", ["meteor-mash", "earthquake", "zen-headbutt", "bullet-punch"], {"breaker", "revenge", "sweeper"}),
    ("Dugtrio", "arena-trap", "Focus Sash", "Jolly", ["earthquake", "stone-edge", "sucker-punch", "stealth-rock"], {"lead", "hazard", "revenge"}),
    ("Bronzong", "levitate", "Leftovers", "Sassy", ["stealth-rock", "gyro-ball", "toxic", "protect"], {"hazard", "wall", "lead", "stall"}),
    ("Cloyster", "skill-link", "Focus Sash", "Jolly", ["shell-smash", "icicle-spear", "rock-blast", "hydro-pump"], {"setup", "sweeper", "lead"}),
    ("Krookodile", "intimidate", "Life Orb", "Jolly", ["earthquake", "crunch", "stone-edge", "superpower"], {"breaker", "sweeper"}),
    ("Aerodactyl", "unnerve", "Focus Sash", "Jolly", ["stealth-rock", "taunt", "earthquake", "rock-slide"], {"lead", "hazard", "revenge"}),
    ("Rotom", "levitate", "Leftovers", "Bold", ["will-o-wisp", "volt-switch", "shadow-ball", "pain-split"], {"pivot", "utility"}),
    ("Ninetales", "drought", "Leftovers", "Timid", ["fire-blast", "solar-beam", "will-o-wisp", "sunny-day"], {"weather", "utility"}),
    ("Politoed", "drizzle", "Leftovers", "Calm", ["scald", "ice-beam", "encore", "toxic"], {"weather", "utility", "wall"}),
    ("Abomasnow", "snow-warning", "Life Orb", "Naive", ["blizzard", "wood-hammer", "earthquake", "ice-shard"], {"weather", "breaker"}),
    ("Venusaur", "chlorophyll", "Leftovers", "Timid", ["sleep-powder", "giga-drain", "sludge-bomb", "synthesis"], {"utility", "wall"}),
    ("Charizard", "blaze", "Life Orb", "Timid", ["fire-blast", "air-slash", "roost", "focus-blast"], {"sweeper"}),
    ("Blastoise", "torrent", "Leftovers", "Bold", ["scald", "rapid-spin", "roar", "toxic"], {"remove", "wall"}),
    ("Raikou", "pressure", "Life Orb", "Timid", ["thunderbolt", "shadow-ball", "hidden-power", "calm-mind"], {"sweeper", "setup"}),
    ("Entei", "pressure", "Choice Band", "Adamant", ["flare-blitz", "extreme-speed", "stone-edge", "sacred-fire"], {"breaker", "revenge"}),
    ("Celebi", "natural-cure", "Leftovers", "Calm", ["leaf-storm", "psychic", "recover", "u-turn"], {"pivot", "utility"}),
    ("Espeon", "synchronize", "Life Orb", "Timid", ["psychic", "shadow-ball", "calm-mind", "morning-sun"], {"sweeper", "setup"}),
    ("Steelix", "sturdy", "Leftovers", "Impish", ["stealth-rock", "earthquake", "roar", "toxic"], {"hazard", "pwall", "lead"}),
    ("Roserade", "technician", "Life Orb", "Timid", ["sleep-powder", "leaf-storm", "sludge-bomb", "toxic-spikes"], {"lead", "hazard", "sweeper"}),
    ("Nidoking", "sheer-force", "Life Orb", "Timid", ["earth-power", "sludge-wave", "ice-beam", "thunderbolt"], {"breaker", "sweeper"}),
    ("Sableye", "prankster", "Leftovers", "Careful", ["will-o-wisp", "recover", "foul-play", "taunt"], {"utility", "wall", "stall"}),
    ("Quagsire", "unaware", "Chesto Berry", "Relaxed", ["rest", "earthquake", "toxic", "scald"], {"wall", "pwall", "stall"}),
    ("Lapras", "water-absorb", "Leftovers", "Modest", ["freeze-dry", "surf", "thunderbolt", "heal-bell"], {"cleric", "breaker"}),
    ("Venomoth", "tinted-lens", "Life Orb", "Timid", ["quiver-dance", "bug-buzz", "sleep-powder", "sludge-bomb"], {"setup", "sweeper"}),
    ("Haxorus", "mold-breaker", "Life Orb", "Jolly", ["dragon-dance", "outrage", "earthquake", "axe-kick" if False else "poison-jab"], {"setup", "sweeper"}),
    ("Terrakion", "justified", "Life Orb", "Jolly", ["close-combat", "stone-edge", "earthquake", "swords-dance"], {"sweeper", "breaker", "setup"}),
    ("Cobalion", "justified", "Leftovers", "Jolly", ["close-combat", "iron-head", "stealth-rock", "volt-switch"], {"hazard", "lead", "pivot"}),
    ("Keldeo", "justified", "Life Orb", "Timid", ["hydro-pump", "scald", "icy-wind", "calm-mind"], {"sweeper", "setup"}),
    ("Sceptile", "overgrow", "Life Orb", "Timid", ["leaf-storm", "dragon-pulse", "focus-blast", "earthquake"], {"sweeper"}),
    ("Blaziken", "speed-boost", "Life Orb", "Adamant", ["flare-blitz", "close-combat", "stone-edge", "swords-dance"], {"sweeper", "setup"}),
    ("Aggron", "rock-head", "Leftovers", "Impish", ["head-smash", "earthquake", "stealth-rock", "toxic"], {"hazard", "wall", "pwall", "lead"}),
    ("Walrein", "thick-fat", "Leftovers", "Calm", ["protect", "toxic", "substitute", "super-fang"], {"wall", "stall"}),
    ("Togekiss", "serene-grace", "Leftovers", "Timid", ["air-slash", "roost", "nasty-plot", "thunder-wave"], {"setup", "sweeper", "wall"})
]


def role_index() -> dict[str, list[int]]:
    out: dict[str, list[int]] = {}
    for i, entry in enumerate(SETS):
        for r in entry[5]:
            out.setdefault(r, []).append(i)
    return out


def validate_sets(verbose: bool = False) -> tuple[list[tuple], list[str]]:
    reg = registries()
    items = registered_item_slugs()
    good, bad = [], []
    for entry in SETS:
        sp_name, ability, item, nature, moves, roles = entry
        sp = species_repo().by_name(sp_name)
        if sp is None:
            bad.append(f"{sp_name}: unknown species")
            continue
        if sp.id > 721:
            bad.append(f"{sp_name}: outside Gen 6 dex")
            continue
        problems = []
        if ability not in {a.name for a in sp.abilities}:
            problems.append(f"ability {ability!r} not in {[a.name for a in sp.abilities]}")
        if item not in items:
            problems.append(f"item {item!r} not implemented")
        known = learnsets().get(sp.id).all_learnable()
        for mv in moves:
            if mv not in reg.moves:
                problems.append(f"move {mv!r} missing from moves.json")
            elif known and mv not in known:
                problems.append(f"move {mv!r} not learnable")
        if len(set(moves)) != len(moves):
            problems.append("duplicate move")
        if problems:
            bad.append(f"{sp_name} ({item}): " + "; ".join(problems))
        else:
            good.append(entry)
    return good, bad
