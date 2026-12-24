from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Any

from discord import PartialEmoji

from core import i18n
from core.emoji import emoji_name

from pokemon.battle.gimmick_data import DYNAMAX_MAX_LEVEL, MAX_CANDY, MAX_SOUP, SIGNATURE_Z, TERA_SHARD, TERA_SHARDS_PER_CHANGE, Z_CRYSTAL_TYPES
from pokemon.dex.gamedata import items_data
from pokemon.generations.ruleset import GenerationRuleset

ItemTable = dict[str, dict[str, Any]]

_TR = object()

POKEBALL_EMOJI: dict[str, str] = {
    "Poké Ball":    "<:poke_ball:1519185387879272488>",    "Great Ball":  "<:great_ball:1519185393306566727>",  "Ultra Ball":   "<:ultra_ball:1519185399476650036>",
    "Master Ball":  "<:master_ball:1519185404685975643>",  "Safari Ball": "<:safari_ball:1519185411052671238>", "Level Ball":   "<:level_ball:1519185433039474798>",
    "Lure Ball":    "<:lure_ball:1519185444481532004>",    "Moon Ball":   "<:moon_ball:1519185449263042570>",   "Friend Ball":  "<:friend_ball:1519185421802803235>",
    "Love Ball":    "<:love_ball:1519185437464465500>",    "Heavy Ball":  "<:heavy_ball:1519185427389481100>",  "Fast Ball":    "<:fast_ball:1519185416689815552>",
    "Premier Ball": "<:premier_ball:1519185489549070380>", "Repeat Ball": "<:repeat_ball:1519185473384222730>", "Timer Ball":   "<:timer_ball:1519185479461765161>",
    "Nest Ball":    "<:nest_ball:1519185466367414334>",    "Net Ball":    "<:net_ball:1519185455290253403>",    "Dive Ball":    "<:dive_ball:1519185461317472426>",
    "Luxury Ball":  "<:luxury_ball:1519185484763631717>",  "Heal Ball":   "<:heal_ball:1519185501637185666>",   "Quick Ball":   "<:quick_ball:1519185508607987732>",
    "Dusk Ball":    "<:dusk_ball:1519185495786127402>",    "Dream Ball":  "<:dream_ball:1519185513876029550>",  "Cherish Ball": "<:cherish_ball:1519185969310339092>"
}

POKEBALL_DATA: ItemTable = {
    "Poké Ball":    { "price": 200,   "base_mult": 1.0,   "cond": None,         "gen": 1, "emoji": POKEBALL_EMOJI["Poké Ball"],    "desc": _TR },
    "Great Ball":   { "price": 600,   "base_mult": 1.5,   "cond": None,         "gen": 1, "emoji": POKEBALL_EMOJI["Great Ball"],   "desc": _TR },
    "Ultra Ball":   { "price": 1200,  "base_mult": 2.0,   "cond": None,         "gen": 1, "emoji": POKEBALL_EMOJI["Ultra Ball"],   "desc": _TR },
    "Master Ball":  { "price": None,  "base_mult": 255.0, "cond": None,         "gen": 1, "emoji": POKEBALL_EMOJI["Master Ball"],  "desc": _TR },
    "Safari Ball":  { "price": None,  "base_mult": 1.5,   "cond": None,         "gen": 1, "emoji": POKEBALL_EMOJI["Safari Ball"],  "desc": _TR },
    "Fast Ball":    { "price": 1000,  "base_mult": 4.0,   "cond": "fast",       "gen": 2, "emoji": POKEBALL_EMOJI["Fast Ball"],    "desc": _TR },
    "Friend Ball":  { "price": 1000,  "base_mult": 1.0,   "cond": None,         "gen": 2, "emoji": POKEBALL_EMOJI["Friend Ball"],  "desc": _TR },
    "Heavy Ball":   { "price": 1000,  "base_mult": 1.0,   "cond": "heavy",      "gen": 2, "emoji": POKEBALL_EMOJI["Heavy Ball"],   "desc": _TR },
    "Level Ball":   { "price": 1000,  "base_mult": 1.0,   "cond": "level",      "gen": 2, "emoji": POKEBALL_EMOJI["Level Ball"],   "desc": _TR },
    "Love Ball":    { "price": 1000,  "base_mult": 8.0,   "cond": "same_sp",    "gen": 2, "emoji": POKEBALL_EMOJI["Love Ball"],    "desc": _TR },
    "Lure Ball":    { "price": 1000,  "base_mult": 3.0,   "cond": "water",      "gen": 2, "emoji": POKEBALL_EMOJI["Lure Ball"],    "desc": _TR },
    "Moon Ball":    { "price": 1000,  "base_mult": 4.0,   "cond": "moon_evo",   "gen": 2, "emoji": POKEBALL_EMOJI["Moon Ball"],    "desc": _TR },
    "Net Ball":     { "price": 1000,  "base_mult": 3.5,   "cond": "water_bug",  "gen": 3, "emoji": POKEBALL_EMOJI["Net Ball"],     "desc": _TR },
    "Dive Ball":    { "price": 1000,  "base_mult": 3.5,   "cond": "dive",       "gen": 3, "emoji": POKEBALL_EMOJI["Dive Ball"],    "desc": _TR },
    "Nest Ball":    { "price": 1000,  "base_mult": 1.0,   "cond": "weak",       "gen": 3, "emoji": POKEBALL_EMOJI["Nest Ball"],    "desc": _TR },
    "Repeat Ball":  { "price": 1000,  "base_mult": 3.5,   "cond": "caught",     "gen": 3, "emoji": POKEBALL_EMOJI["Repeat Ball"],  "desc": _TR },
    "Timer Ball":   { "price": 1000,  "base_mult": 1.0,   "cond": "turns",      "gen": 3, "emoji": POKEBALL_EMOJI["Timer Ball"],   "desc": _TR },
    "Luxury Ball":  { "price": 3000,  "base_mult": 1.0,   "cond": None,         "gen": 3, "emoji": POKEBALL_EMOJI["Luxury Ball"],  "desc": _TR },
    "Premier Ball": { "price": None,  "base_mult": 1.0,   "cond": None,         "gen": 3, "emoji": POKEBALL_EMOJI["Premier Ball"], "desc": _TR },
    "Dusk Ball":    { "price": 1000,  "base_mult": 3.5,   "cond": "night",      "gen": 4, "emoji": POKEBALL_EMOJI["Dusk Ball"],    "desc": _TR },
    "Heal Ball":    { "price": 300,   "base_mult": 1.0,   "cond": None,         "gen": 4, "emoji": POKEBALL_EMOJI["Heal Ball"],    "desc": _TR },
    "Quick Ball":   { "price": 1000,  "base_mult": 5.0,   "cond": "first_turn", "gen": 4, "emoji": POKEBALL_EMOJI["Quick Ball"],   "desc": _TR },
    "Dream Ball":   { "price": None,  "base_mult": 255.0, "cond": "asleep",     "gen": 5, "emoji": POKEBALL_EMOJI["Dream Ball"],   "desc": _TR },
    "Cherish Ball": { "price": None,  "base_mult": 1.0,   "cond": None,         "gen": 5, "emoji": POKEBALL_EMOJI["Cherish Ball"], "desc": _TR }
}
BUYABLE_BALLS = [n for n, d in POKEBALL_DATA.items() if d["price"] is not None]
UNINHERITABLE_BALLS = frozenset({ "Master Ball", "Cherish Ball" })

BATTLE_ITEMS: ItemTable = {
    "Potion":          { "price": 300,   "emoji": PartialEmoji(name="potion",        id=1519185975195074730), "type": "heal",    "hp": 20,                  "gen": 1, "desc": _TR },
    "Super Potion":    { "price": 700,   "emoji": PartialEmoji(name="super_potion",  id=1519185978957234196), "type": "heal",    "hp": 50,                  "gen": 1, "desc": _TR },
    "Hyper Potion":    { "price": 1500,  "emoji": PartialEmoji(name="hyper_potion",  id=1519185982732112033), "type": "heal",    "hp": 200,                 "gen": 1, "desc": _TR },
    "Max Potion":      { "price": 3000,  "emoji": PartialEmoji(name="max_potion",    id=1519185986410778685), "type": "heal",    "hp": 9999,                "gen": 1, "desc": _TR },
    "Full Restore":    { "price": 5000,  "emoji": PartialEmoji(name="full_restore",  id=1519185989895979019), "type": "full",    "hp": 9999,                "gen": 1, "desc": _TR },
    "Revive":          { "price": 1500,  "emoji": PartialEmoji(name="revive",        id=1519185994769891471), "type": "revive",                             "gen": 1, "desc": _TR },
    "Max Revive":      { "price": 4000,  "emoji": PartialEmoji(name="max_revive",    id=1519185999878426664), "type": "max_revive",                         "gen": 2, "desc": _TR },
    "Antidote":        { "price": 100,   "emoji": PartialEmoji(name="antidote",      id=1519186004198690866), "type": "cure",   "cures": "poison",          "gen": 1, "desc": _TR },
    "Burn Heal":       { "price": 250,   "emoji": PartialEmoji(name="burn_heal",     id=1519186008216961106), "type": "cure",   "cures": "burn",            "gen": 1, "desc": _TR },
    "Ice Heal":        { "price": 250,   "emoji": PartialEmoji(name="ice_heal",      id=1519186012734095444), "type": "cure",   "cures": "freeze",          "gen": 1, "desc": _TR },
    "Awakening":       { "price": 250,   "emoji": PartialEmoji(name="awakening",     id=1519186016735592590), "type": "cure",   "cures": "sleep",           "gen": 1, "desc": _TR },
    "Paralyze Heal":   { "price": 200,   "emoji": PartialEmoji(name="paralyze_heal", id=1519186020929638451), "type": "cure",   "cures": "paralysis",       "gen": 1, "desc": _TR },
    "Full Heal":       { "price": 600,   "emoji": PartialEmoji(name="full_heal",     id=1519186024889188403), "type": "cure",   "cures": "all",             "gen": 1, "desc": _TR },
    "Ether":           { "price": 1200,  "emoji": PartialEmoji(name="ether",         id=1519186028823318610), "type": "pp",     "pp": 10,                   "gen": 1, "desc": _TR },
    "Max Ether":       { "price": 2000,  "emoji": PartialEmoji(name="max_ether",     id=1519186034196349068), "type": "pp",     "pp": 9999,                 "gen": 1, "desc": _TR },
    "Elixir":          { "price": 3000,  "emoji": PartialEmoji(name="elixir",        id=1519186037425963061), "type": "pp_all", "pp": 10,                   "gen": 1, "desc": _TR },
    "Max Elixir":      { "price": 5000,  "emoji": PartialEmoji(name="max_elixir",    id=1519186043046199437), "type": "pp_all", "pp": 9999,                 "gen": 2, "desc": _TR },
    "X Attack":        { "price": 1000,  "emoji": PartialEmoji(name="x_attack",      id=1519186048834469948), "type": "stat",   "stat": "atk", "stages": 1, "gen": 1, "desc": _TR },
    "X Defense":       { "price": 1000,  "emoji": PartialEmoji(name="x_defense",     id=1519186055893618828), "type": "stat",   "stat": "def", "stages": 1, "gen": 1, "desc": _TR },
    "X Sp. Atk":       { "price": 1000,  "emoji": PartialEmoji(name="x_sp_atk",      id=1519186061815844975), "type": "stat",   "stat": "spa", "stages": 1, "gen": 1, "desc": _TR },
    "X Sp. Def":       { "price": 1000,  "emoji": PartialEmoji(name="x_sp_def",      id=1519186067335544876), "type": "stat",   "stat": "spd", "stages": 1, "gen": 3, "desc": _TR },
    "X Speed":         { "price": 1000,  "emoji": PartialEmoji(name="x_speed",       id=1519186074247626872), "type": "stat",   "stat": "spe", "stages": 1, "gen": 1, "desc": _TR },
    "X Accuracy":      { "price": 1000,  "emoji": PartialEmoji(name="x_accuracy",    id=1519186080627429506), "type": "stat",   "stat": "acc", "stages": 1, "gen": 1, "desc": _TR },
    "Mega Ring":       { "price": 10000, "emoji": PartialEmoji(name="mega_ring",     id=1519186092681592923), "type": "gear",                               "gen": 6, "desc": _TR },
    "Z-Power Ring":    { "price": 10000, "emoji": PartialEmoji(name="z_power_ring",  id=1582295846249299980), "type": "gear",                               "gen": 7, "desc": _TR },
    "Dynamax Band":    { "price": 10000, "emoji": PartialEmoji(name="dynamax_band",  id=1582295785507397783), "type": "gear",                               "gen": 8, "desc": _TR },
    "Tera Orb":        { "price": 10000, "emoji": PartialEmoji(name="tera_orb",      id=1585607619807285310), "type": "gear",                               "gen": 9, "desc": _TR }    
}

GEM_ITEMS: ItemTable = {
    "Normal Gem":   { "emoji": PartialEmoji(name="normal_gem",   id=1585605354895450284), "price": 2000, "gen": 5, "desc": _TR },
    "Fire Gem":     { "emoji": PartialEmoji(name="fire_gem",     id=1585605301435105370), "price": 2000, "gen": 5, "desc": _TR },
    "Water Gem":    { "emoji": PartialEmoji(name="water_gem",    id=1585607631240962130), "price": 2000, "gen": 5, "desc": _TR },
    "Electric Gem": { "emoji": PartialEmoji(name="electric_gem", id=1585605283030372417), "price": 2000, "gen": 5, "desc": _TR },
    "Grass Gem":    { "emoji": PartialEmoji(name="grass_gem",    id=1585605319357370399), "price": 2000, "gen": 5, "desc": _TR },
    "Ice Gem":      { "emoji": PartialEmoji(name="ice_gem",      id=1585605331122262099), "price": 2000, "gen": 5, "desc": _TR },
    "Fighting Gem": { "emoji": PartialEmoji(name="fighting_gem", id=1585605297534140521), "price": 2000, "gen": 5, "desc": _TR },
    "Poison Gem":   { "emoji": PartialEmoji(name="poison_gem",   id=1585605361887485962), "price": 2000, "gen": 5, "desc": _TR },
    "Ground Gem":   { "emoji": PartialEmoji(name="ground_gem",   id=1585605323807527063), "price": 2000, "gen": 5, "desc": _TR },
    "Flying Gem":   { "emoji": PartialEmoji(name="flying_gem",   id=1585605304874307594), "price": 2000, "gen": 5, "desc": _TR },
    "Psychic Gem":  { "emoji": PartialEmoji(name="psychic_gem",  id=1585605366253887601), "price": 2000, "gen": 5, "desc": _TR },
    "Bug Gem":      { "emoji": PartialEmoji(name="bug_gem",      id=1585605264567173162), "price": 2000, "gen": 5, "desc": _TR },
    "Rock Gem":     { "emoji": PartialEmoji(name="rock_gem",     id=1585605369684688926), "price": 2000, "gen": 5, "desc": _TR },
    "Ghost Gem":    { "emoji": PartialEmoji(name="ghost_gem",    id=1585605315402010695), "price": 2000, "gen": 5, "desc": _TR },
    "Dragon Gem":   { "emoji": PartialEmoji(name="dragon_gem",   id=1585605279762874388), "price": 2000, "gen": 5, "desc": _TR },
    "Dark Gem":     { "emoji": PartialEmoji(name="dark_gem",     id=1585605275266588753), "price": 2000, "gen": 5, "desc": _TR },
    "Steel Gem":    { "emoji": PartialEmoji(name="steel_gem",    id=1585605382364069888), "price": 2000, "gen": 5, "desc": _TR },
    "Fairy Gem":    { "emoji": PartialEmoji(name="fairy_gem",    id=1585605290395570259), "price": 2000, "gen": 5, "desc": _TR }
}
MEMORY_ITEMS: ItemTable = {
    "Fire Memory":     { "emoji": PartialEmoji(name="fire_memory",     id=1585605303250976888), "price": 20000, "gen": 7, "desc": _TR },
    "Water Memory":    { "emoji": PartialEmoji(name="water_memory",    id=1585607633610612766), "price": 20000, "gen": 7, "desc": _TR },
    "Electric Memory": { "emoji": PartialEmoji(name="electric_memory", id=1585605285341437952), "price": 20000, "gen": 7, "desc": _TR },
    "Grass Memory":    { "emoji": PartialEmoji(name="grass_memory",    id=1585605321953513522), "price": 20000, "gen": 7, "desc": _TR },
    "Ice Memory":      { "emoji": PartialEmoji(name="ice_memory",      id=1585605333353631867), "price": 20000, "gen": 7, "desc": _TR },
    "Fighting Memory": { "emoji": PartialEmoji(name="fighting_memory", id=1585605299455262754), "price": 20000, "gen": 7, "desc": _TR },
    "Poison Memory":   { "emoji": PartialEmoji(name="poison_memory",   id=1585605364504858757), "price": 20000, "gen": 7, "desc": _TR },
    "Ground Memory":   { "emoji": PartialEmoji(name="ground_memory",   id=1585605325556547644), "price": 20000, "gen": 7, "desc": _TR },
    "Flying Memory":   { "emoji": PartialEmoji(name="flying_memory",   id=1585605307151814766), "price": 20000, "gen": 7, "desc": _TR },
    "Psychic Memory":  { "emoji": PartialEmoji(name="psychic_memory",  id=1585605367906308166), "price": 20000, "gen": 7, "desc": _TR },
    "Bug Memory":      { "emoji": PartialEmoji(name="bug_memory",      id=1585605266957795460), "price": 20000, "gen": 7, "desc": _TR },
    "Rock Memory":     { "emoji": PartialEmoji(name="rock_memory",     id=1585605371614072862), "price": 20000, "gen": 7, "desc": _TR },
    "Ghost Memory":    { "emoji": PartialEmoji(name="ghost_memory",    id=1585605317725528176), "price": 20000, "gen": 7, "desc": _TR },
    "Dragon Memory":   { "emoji": PartialEmoji(name="dragon_memory",   id=1585605281340203090), "price": 20000, "gen": 7, "desc": _TR },
    "Dark Memory":     { "emoji": PartialEmoji(name="dark_memory",     id=1585605277309206541), "price": 20000, "gen": 7, "desc": _TR },
    "Steel Memory":    { "emoji": PartialEmoji(name="steel_memory",    id=1585605383987404840), "price": 20000, "gen": 7, "desc": _TR },
    "Fairy Memory":    { "emoji": PartialEmoji(name="fairy_memory",    id=1585605295760085044), "price": 20000, "gen": 7, "desc": _TR }
}
HELD_ITEMS: ItemTable = {
    "Leftovers":        { "emoji": PartialEmoji(name="leftovers",        id=1519186100889845810), "price": 8000,  "gen": 2, "desc": _TR },
    "Choice Band":      { "emoji": PartialEmoji(name="choice_band",      id=1519186110507651085), "price": 12000, "gen": 3, "desc": _TR },
    "Choice Specs":     { "emoji": PartialEmoji(name="choice_specs",     id=1519186120347222137), "price": 12000, "gen": 4, "desc": _TR },
    "Choice Scarf":     { "emoji": PartialEmoji(name="choice_scarf",     id=1519186128454815864), "price": 12000, "gen": 4, "desc": _TR },
    "Life Orb":         { "emoji": PartialEmoji(name="life_orb",         id=1519186136445091861), "price": 12000, "gen": 4, "desc": _TR },
    "Rocky Helmet":     { "emoji": PartialEmoji(name="rocky_helmet",     id=1519186143608963204), "price": 8000,  "gen": 5, "desc": _TR },
    "Focus Sash":       { "emoji": PartialEmoji(name="focus_sash",       id=1519186151976730745), "price": 6000,  "gen": 4, "desc": _TR },
    "Focus Band":       { "emoji": PartialEmoji(name="focus_band",       id=1522722476352602122), "price": 4000,  "gen": 2, "desc": _TR },
    "Sitrus Berry":     { "emoji": PartialEmoji(name="sitrus_berry",     id=1519186159647985695), "price": 2000,  "gen": 3, "desc": _TR },
    "Black Sludge":     { "emoji": PartialEmoji(name="black_sludge",     id=1519186167453716520), "price": 8000,  "gen": 4, "desc": _TR },
    "Weakness Policy":  { "emoji": PartialEmoji(name="weakness_policy",  id=1519186176110493716), "price": 6000,  "gen": 5, "desc": _TR },
    "Expert Belt":      { "emoji": PartialEmoji(name="expert_belt",      id=1519186185581363300), "price": 8000,  "gen": 4, "desc": _TR },
    "Air Balloon":      { "emoji": PartialEmoji(name="air_balloon",      id=1519526517988917380), "price": 1000,  "gen": 5, "desc": _TR },
    "Eviolite":         { "emoji": PartialEmoji(name="eviolite",         id=1519186193827368991), "price": 6000,  "gen": 4, "desc": _TR },
    "Everstone":        { "emoji": PartialEmoji(name="everstone",        id=1519526528596054207), "price": 3000,  "gen": 1, "desc": _TR },
    "Destiny Knot":     { "emoji": PartialEmoji(name="destiny_knot",     id=1519526538582818939), "price": 5000,  "gen": 4, "desc": _TR },
    "Guise Charm":      { "emoji": PartialEmoji(name="guise_charm",      id=1585605327418687518), "price": 1000,  "gen": 6, "desc": _TR },
    "Exp. Share":       { "emoji": PartialEmoji(name="exp_share",        id=1522722460712042517), "price": None,  "gen": 1, "desc": _TR },
    "Lucky Egg":        { "emoji": PartialEmoji(name="lucky_egg",        id=1585094379759079484), "price": 10000, "gen": 2, "desc": _TR },
    "Blue Orb":         { "emoji": PartialEmoji(name="blue_orb",         id=1519186201641226532), "price": 30000, "gen": 6, "desc": _TR },
    "Red Orb":          { "emoji": PartialEmoji(name="red_orb",          id=1519186210432614460), "price": 30000, "gen": 6, "desc": _TR },
    "Griseous Orb":     { "emoji": PartialEmoji(name="griseous_orb",     id=1519186218787799051), "price": 15000, "gen": 4, "desc": _TR },
    "Flame Orb":        { "emoji": PartialEmoji(name="flame_orb",        id=1522722349324042310), "price": 10000, "gen": 4, "desc": _TR },
    "Toxic Orb":        { "emoji": PartialEmoji(name="toxic_orb",        id=1522722359205953638), "price": 10000, "gen": 4, "desc": _TR },
    "White Herb":       { "emoji": PartialEmoji(name="white_herb",       id=1522722368953254000), "price": 2000,  "gen": 3, "desc": _TR },
    "Power Herb":       { "emoji": PartialEmoji(name="power_herb",       id=1522722378034184364), "price": 2000,  "gen": 4, "desc": _TR },
    "Mental Herb":      { "emoji": PartialEmoji(name="mental_herb",      id=1522722440663400591), "price": 2000,  "gen": 3, "desc": _TR },
    "Red Card":         { "emoji": PartialEmoji(name="red_card",         id=1522722387626561714), "price": 2000,  "gen": 4, "desc": _TR },
    "Eject Button":     { "emoji": PartialEmoji(name="eject_button",     id=1522722396006650038), "price": 2000,  "gen": 4, "desc": _TR },
    "Ring Target":      { "emoji": PartialEmoji(name="ring_target",      id=1522722405032788179), "price": 2000,  "gen": 5, "desc": _TR },
    "Assault Vest":     { "emoji": PartialEmoji(name="assault_vest",     id=1522722413220200469), "price": 12000, "gen": 6, "desc": _TR },
    "Scope Lens":       { "emoji": PartialEmoji(name="scope_lens",       id=1522722422858584064), "price": 8000,  "gen": 2, "desc": _TR },
    "Razor Claw":       { "emoji": PartialEmoji(name="razor_claw",       id=1522722432337576046), "price": 5000,  "gen": 4, "desc": _TR },
    "Bright Powder":    { "emoji": PartialEmoji(name="bright_powder",    id=1522722448154562630), "price": 3000,  "gen": 2, "desc": _TR },
    "Charcoal":         { "emoji": PartialEmoji(name="charcoal",         id=1525763940095627354), "price": 3000,  "gen": 2, "desc": _TR },
    "Mystic Water":     { "emoji": PartialEmoji(name="mystic_water",     id=1525763947532128326), "price": 3000,  "gen": 2, "desc": _TR },
    "Miracle Seed":     { "emoji": PartialEmoji(name="miracle_seed",     id=1525763955258294325), "price": 3000,  "gen": 2, "desc": _TR },
    "Magnet":           { "emoji": PartialEmoji(name="magnet",           id=1525763963067957258), "price": 3000,  "gen": 2, "desc": _TR },
    "Never-Melt Ice":   { "emoji": PartialEmoji(name="never_melt_ice",   id=1525763970227765318), "price": 3000,  "gen": 2, "desc": _TR },
    "Black Belt":       { "emoji": PartialEmoji(name="black_belt",       id=1525763978674835506), "price": 3000,  "gen": 2, "desc": _TR },
    "Poison Barb":      { "emoji": PartialEmoji(name="poison_barb",      id=1525763987176947903), "price": 3000,  "gen": 2, "desc": _TR },
    "Soft Sand":        { "emoji": PartialEmoji(name="soft_sand",        id=1525763996156956702), "price": 3000,  "gen": 2, "desc": _TR },
    "Sharp Beak":       { "emoji": PartialEmoji(name="sharp_beak",       id=1525764004654612500), "price": 3000,  "gen": 2, "desc": _TR },
    "Twisted Spoon":    { "emoji": PartialEmoji(name="twisted_spoon",    id=1525764012913070172), "price": 3000,  "gen": 2, "desc": _TR },
    "Silver Powder":    { "emoji": PartialEmoji(name="silver_powder",    id=1525764023050571866), "price": 3000,  "gen": 2, "desc": _TR },
    "Hard Stone":       { "emoji": PartialEmoji(name="hard_stone",       id=1525764032433356890), "price": 3000,  "gen": 2, "desc": _TR },
    "Spell Tag":        { "emoji": PartialEmoji(name="spell_tag",        id=1525764042000437358), "price": 3000,  "gen": 2, "desc": _TR },
    "Dragon Fang":      { "emoji": PartialEmoji(name="dragon_fang",      id=1525764050750017586), "price": 3000,  "gen": 2, "desc": _TR },
    "Black Glasses":    { "emoji": PartialEmoji(name="black_glasses",    id=1525764060535066775), "price": 3000,  "gen": 2, "desc": _TR },
    "Silk Scarf":       { "emoji": PartialEmoji(name="silk_scarf",       id=1525764070542934190), "price": 3000,  "gen": 2, "desc": _TR },
    "Metal Coat":       { "emoji": PartialEmoji(name="metal_coat",       id=1519187639650095155), "price": 8000,  "gen": 2, "desc": _TR },
    "Razor Fang":       { "emoji": PartialEmoji(name="razor_fang",       id=1525764107582701689), "price": 4000,  "gen": 4, "desc": _TR },
    "Sea Incense":      { "emoji": PartialEmoji(name="sea_incense",      id=1519527099311067246), "price": 2000,  "gen": 3, "desc": _TR },
    "Lax Incense":      { "emoji": PartialEmoji(name="lax_incense",      id=1519527115924705441), "price": 2000,  "gen": 3, "desc": _TR },
    "Rose Incense":     { "emoji": PartialEmoji(name="rose_incense",     id=1519527130541719652), "price": 2000,  "gen": 4, "desc": _TR },
    "Pure Incense":     { "emoji": PartialEmoji(name="pure_incense",     id=1519527143460049097), "price": 2000,  "gen": 4, "desc": _TR },
    "Rock Incense":     { "emoji": PartialEmoji(name="rock_incense",     id=1519527157746106561), "price": 2000,  "gen": 4, "desc": _TR },
    "Odd Incense":      { "emoji": PartialEmoji(name="odd_incense",      id=1519527172665118900), "price": 2000,  "gen": 4, "desc": _TR },
    "Luck Incense":     { "emoji": PartialEmoji(name="luck_incense",     id=1519527190004498657), "price": 2000,  "gen": 4, "desc": _TR },
    "Wave Incense":     { "emoji": PartialEmoji(name="wave_incense",     id=1519527206286655670), "price": 2000,  "gen": 4, "desc": _TR },
    "Full Incense":     { "emoji": PartialEmoji(name="full_incense",     id=1519527219452448930), "price": 2000,  "gen": 4, "desc": _TR },
    **GEM_ITEMS,
    **MEMORY_ITEMS,
    "Wellspring Mask":  { "emoji": PartialEmoji(name="wellspring_mask",  id=1585607635225542749), "price": 30000, "gen": 9, "desc": _TR },
    "Hearthflame Mask": { "emoji": PartialEmoji(name="hearthflame_mask", id=1585605328995881119), "price": 30000, "gen": 9, "desc": _TR },
    "Cornerstone Mask": { "emoji": PartialEmoji(name="cornerstone_mask", id=1585605270661374003), "price": 30000, "gen": 9, "desc": _TR },
    "Rusted Sword":     { "emoji": PartialEmoji(name="rusted_sword",     id=1585605375032426536), "price": 30000, "gen": 8, "desc": _TR },
    "Rusted Shield":    { "emoji": PartialEmoji(name="rusted_shield",    id=1585605373325213876), "price": 30000, "gen": 8, "desc": _TR },
    "Mirror Herb":      { "emoji": PartialEmoji(name="mirror_herb",      id=1585605348864299142), "price": 4000,  "gen": 9, "desc": _TR },
    "Utility Umbrella": { "emoji": PartialEmoji(name="utility_umbrella", id=1585607628732506254), "price": 8000,  "gen": 8, "desc": _TR },
    "Booster Energy":   { "emoji": PartialEmoji(name="booster_energy",   id=1585605262943715378), "price": 12000, "gen": 9, "desc": _TR },
    "Oval Stone":       { "emoji": PartialEmoji(name="oval_stone",       id=1585605356527296562), "price": 5000,  "gen": 4, "desc": _TR },
    "Strawberry Sweet": { "emoji": PartialEmoji(name="strawberry_sweet", id=1585605385740615852), "price": 5000,  "gen": 8, "desc": _TR }
}


EMOJI_IDS: dict[str, int] = {
    "normalium_z": 1582295814221332674,
    "fightinium_z": 1582295796559118367,
    "flyinium_z": 1582295800682250270,
    "poisonium_z": 1582295818743058463,
    "groundium_z": 1582295806701215775,
    "rockium_z": 1582295822928711787,
    "buginium_z": 1582295779190767766,
    "ghostium_z": 1582295802984923267,
    "steelium_z": 1582295839911714836,
    "firium_z": 1582295798643818516,
    "waterium_z": 1582295843673743373,
    "grassium_z": 1582295804901724203,
    "electrium_z": 1582295791345868871,
    "psychium_z": 1582295821108388000,
    "icium_z": 1582295809213341786,
    "dragonium_z": 1582295783565299762,
    "darkinium_z": 1582295781803561081,
    "fairium_z": 1582295793879089172,
    "pikanium_z": 1582295816322809938,
    "snorlium_z": 1582295834912096307,
    "mewnium_z": 1582295811117678643,
    "eevium_z": 1582295788774498477
}


def _z_crystal_emoji(name: str) -> PartialEmoji:
    key = emoji_name(name)
    return PartialEmoji(name=key, id=EMOJI_IDS[key])


def _z_crystal_items() -> ItemTable:
    out: ItemTable = {
        name: { "emoji": _z_crystal_emoji(name), "price": 8000, "gen": 7, "desc": _TR }
        for name, t in Z_CRYSTAL_TYPES.items()
    }
    for name, sig in SIGNATURE_Z.items():
        out[name] = {
            "emoji": _z_crystal_emoji(name), "price": 15000, "gen": 7,
            "desc": _TR
        }
    return out


Z_CRYSTALS: ItemTable = _z_crystal_items()
HELD_ITEMS.update(Z_CRYSTALS)

TYPE_BOOST_ITEMS: dict[str, str] = {
    "Charcoal": "Fire", "Mystic Water": "Water", "Miracle Seed": "Grass",
    "Magnet": "Electric", "Never-Melt Ice": "Ice", "Black Belt": "Fighting",
    "Poison Barb": "Poison", "Soft Sand": "Ground", "Sharp Beak": "Flying",
    "Twisted Spoon": "Psychic", "Silver Powder": "Bug", "Hard Stone": "Rock",
    "Spell Tag": "Ghost", "Dragon Fang": "Dragon", "Black Glasses": "Dark",
    "Metal Coat": "Steel", "Silk Scarf": "Normal", "Fairy Feather": "Fairy"
}
CHOICE_ITEM_STAT = { "Choice Band": "atk", "Choice Specs": "spa", "Choice Scarf": "spe" }
POWER_ITEM_IV_STAT: dict[str, str] = {
    "Power Weight": "hp", "Power Bracer": "atk", "Power Belt": "def",
    "Power Lens": "spa", "Power Band": "spd", "Power Anklet": "spe"
}
PLATE_TYPES: dict[str, str] = {
    "Flame Plate": "Fire", "Splash Plate": "Water", "Zap Plate": "Electric",
    "Meadow Plate": "Grass", "Icicle Plate": "Ice", "Fist Plate": "Fighting",
    "Toxic Plate": "Poison", "Earth Plate": "Ground", "Sky Plate": "Flying",
    "Mind Plate": "Psychic", "Insect Plate": "Bug", "Stone Plate": "Rock",
    "Spooky Plate": "Ghost", "Draco Plate": "Dragon", "Dread Plate": "Dark",
    "Iron Plate": "Steel", "Pixie Plate": "Fairy"
}

EVOLUTION_ITEMS: ItemTable = {
    "Fire Stone":          { "emoji": PartialEmoji(name="fire_stone",          id=1519187542799548617), "price": 5000,  "gen": 1, "desc": _TR },
    "Water Stone":         { "emoji": PartialEmoji(name="water_stone",         id=1519187551108333580), "price": 5000,  "gen": 1, "desc": _TR },
    "Thunder Stone":       { "emoji": PartialEmoji(name="thunder_stone",       id=1519187560662827088), "price": 5000,  "gen": 1, "desc": _TR },
    "Leaf Stone":          { "emoji": PartialEmoji(name="leaf_stone",          id=1519187569105965178), "price": 5000,  "gen": 1, "desc": _TR },
    "Moon Stone":          { "emoji": PartialEmoji(name="moon_stone",          id=1519187579562360932), "price": 5000,  "gen": 1, "desc": _TR },
    "Sun Stone":           { "emoji": PartialEmoji(name="sun_stone",           id=1519187592728412242), "price": 5000,  "gen": 2, "desc": _TR },
    "Shiny Stone":         { "emoji": PartialEmoji(name="shiny_stone",         id=1519187602157076552), "price": 8000,  "gen": 4, "desc": _TR },
    "Dusk Stone":          { "emoji": PartialEmoji(name="dusk_stone",          id=1519187613544747008), "price": 8000,  "gen": 4, "desc": _TR },
    "Dawn Stone":          { "emoji": PartialEmoji(name="dawn_stone",          id=1519187622356844547), "price": 8000,  "gen": 4, "desc": _TR },
    "Ice Stone":           { "emoji": PartialEmoji(name="ice_stone",           id=1585605334893076484), "price": 5000,  "gen": 4, "desc": _TR },
    "Galarica Cuff":       { "emoji": PartialEmoji(name="galarica_cuff",       id=1585605309185925120), "price": 8000,  "gen": 8, "desc": _TR },
    "Galarica Wreath":     { "emoji": PartialEmoji(name="galarica_wreath",     id=1585605313523097691), "price": 8000,  "gen": 8, "desc": _TR },
    "Black Augurite":      { "emoji": PartialEmoji(name="black_augurite",      id=1585605260716544140), "price": 8000,  "gen": 8, "desc": _TR },
    "Peat Block":          { "emoji": PartialEmoji(name="peat_block",          id=1585605359563706392), "price": 8000,  "gen": 8, "desc": _TR },
    "Tart Apple":          { "emoji": PartialEmoji(name="tart_apple",          id=1585605392602370100), "price": 8000,  "gen": 8, "desc": _TR },
    "Sweet Apple":         { "emoji": PartialEmoji(name="sweet_apple",         id=1585605387577593896), "price": 8000,  "gen": 8, "desc": _TR },
    "Scroll of Darkness":  { "emoji": PartialEmoji(name="scroll_of_darkness",  id=1585605378052464710), "price": 30000, "gen": 8, "desc": _TR },
    "Scroll of Waters":    { "emoji": PartialEmoji(name="scroll_of_waters",    id=1585605380610723840), "price": 30000, "gen": 8, "desc": _TR },
    "Cracked Pot":         { "emoji": PartialEmoji(name="cracked_pot",         id=1585605273345851484), "price": 8000,  "gen": 8, "desc": _TR },
    "Chipped Pot":         { "emoji": PartialEmoji(name="chipped_pot",         id=1585605268836716718), "price": 20000, "gen": 8, "desc": _TR },
    "Syrupy Apple":        { "emoji": PartialEmoji(name="syrupy_apple",        id=1585605390479925289), "price": 8000,  "gen": 9, "desc": _TR },
    "Metal Alloy":         { "emoji": PartialEmoji(name="metal_alloy",         id=1585605347094171690), "price": 12000, "gen": 9, "desc": _TR },
    "Auspicious Armor":    { "emoji": PartialEmoji(name="auspicious_armor",    id=1585605258879705181), "price": 12000, "gen": 9, "desc": _TR },
    "Malicious Armor":     { "emoji": PartialEmoji(name="malicious_armor",     id=1585605340358246400), "price": 12000, "gen": 9, "desc": _TR },
    "Unremarkable Teacup": { "emoji": PartialEmoji(name="unremarkable_teacup", id=1585607626186825838), "price": 8000,  "gen": 9, "desc": _TR },
    "Masterpiece Teacup":  { "emoji": PartialEmoji(name="masterpiece_teacup",  id=1585605342069260358), "price": 20000, "gen": 9, "desc": _TR }
}
TRADE_EVOLUTION_ITEMS: ItemTable = {
    "King's Rock":    { "emoji": PartialEmoji(name="kings_rock",     id=1519187631311818853), "price": 8000,  "gen": 2, "slug": "kings-rock",     "desc": _TR },
    "Metal Coat":     { "emoji": PartialEmoji(name="metal_coat",     id=1519187639650095155), "price": 8000,  "gen": 2, "slug": "metal-coat",     "desc": _TR },
    "Dragon Scale":   { "emoji": PartialEmoji(name="dragon_scale",   id=1519187650488041524), "price": 8000,  "gen": 2, "slug": "dragon-scale",   "desc": _TR },
    "Up-Grade":       { "emoji": PartialEmoji(name="up_grade",       id=1519187660504043594), "price": 8000,  "gen": 2, "slug": "up-grade",       "desc": _TR },
    "Dubious Disc":   { "emoji": PartialEmoji(name="dubious_disc",   id=1519187668519485610), "price": 12000, "gen": 4, "slug": "dubious-disc",   "desc": _TR },
    "Protector":      { "emoji": PartialEmoji(name="protector",      id=1519187678011199519), "price": 8000,  "gen": 4, "slug": "protector",      "desc": _TR },
    "Electirizer":    { "emoji": PartialEmoji(name="electirizer",    id=1519187687498846369), "price": 8000,  "gen": 4, "slug": "electirizer",    "desc": _TR },
    "Magmarizer":     { "emoji": PartialEmoji(name="magmarizer",     id=1519187698500370662), "price": 8000,  "gen": 4, "slug": "magmarizer",     "desc": _TR },
    "Reaper Cloth":   { "emoji": PartialEmoji(name="reaper_cloth",   id=1519187707119800404), "price": 8000,  "gen": 4, "slug": "reaper-cloth",   "desc": _TR },
    "Deep Sea Tooth": { "emoji": PartialEmoji(name="deep_sea_tooth", id=1519187717806620775), "price": 8000,  "gen": 3, "slug": "deep-sea-tooth", "desc": _TR },
    "Deep Sea Scale": { "emoji": PartialEmoji(name="deep_sea_scale", id=1519187728091320471), "price": 8000,  "gen": 3, "slug": "deep-sea-scale", "desc": _TR },
    "Prism Scale":    { "emoji": PartialEmoji(name="prism_scale",    id=1519187744788840579), "price": 8000,  "gen": 5, "slug": "prism-scale",    "desc": _TR },
    "Sachet":         { "emoji": PartialEmoji(name="sachet",         id=1519187754985197628), "price": 8000,  "gen": 6, "slug": "sachet",         "desc": _TR },
    "Whipped Dream":  { "emoji": PartialEmoji(name="whipped_dream",  id=1519187764808122498), "price": 8000,  "gen": 6, "slug": "whipped-dream",  "desc": _TR }
}

FORM_ITEMS: ItemTable = {
    "Gracidea":      { "emoji": PartialEmoji(name="gracidea",      id=1519186229340405910), "price": 1000,  "gen": 4, "desc": _TR },
    "DNA Splicers":  { "emoji": PartialEmoji(name="dna_splicers",  id=1519186240522682441), "price": 50000, "gen": 5, "desc": _TR },
    "Reveal Glass":  { "emoji": PartialEmoji(name="reveal_glass",  id=1519186254858555453), "price": 30000, "gen": 5, "desc": _TR },
    "Prison Bottle": { "emoji": PartialEmoji(name="prison_bottle", id=1519186267055718502), "price": 30000, "gen": 6, "desc": _TR },
    "Rotom Catalog": { "emoji": PartialEmoji(name="rotom_catalog", id=1582295825583710350), "price": 30000, "gen": 8, "desc": _TR },
    "Meteorite":     { "emoji": PartialEmoji(name="meteorite",     id=1519186281756885102), "price": 30000, "gen": 3, "desc": _TR }
}
ARCEUS_PLATES: ItemTable = {
    "Flame Plate":  { "emoji": PartialEmoji(name="flame_plate",  id=1519187288603627590), "price": 20000, "gen": 4, "desc": _TR },
    "Splash Plate": { "emoji": PartialEmoji(name="splash_plate", id=1519187297978028052), "price": 20000, "gen": 4, "desc": _TR },
    "Zap Plate":    { "emoji": PartialEmoji(name="zap_plate",    id=1519187312993374369), "price": 20000, "gen": 4, "desc": _TR },
    "Meadow Plate": { "emoji": PartialEmoji(name="meadow_plate", id=1519187323764604978), "price": 20000, "gen": 4, "desc": _TR },
    "Icicle Plate": { "emoji": PartialEmoji(name="icicle_plate", id=1519187335936348190), "price": 20000, "gen": 4, "desc": _TR },
    "Fist Plate":   { "emoji": PartialEmoji(name="fist_plate",   id=1519187351308337255), "price": 20000, "gen": 4, "desc": _TR },
    "Toxic Plate":  { "emoji": PartialEmoji(name="toxic_plate",  id=1519187365078499389), "price": 20000, "gen": 4, "desc": _TR },
    "Earth Plate":  { "emoji": PartialEmoji(name="earth_plate",  id=1519187380253491312), "price": 20000, "gen": 4, "desc": _TR },
    "Sky Plate":    { "emoji": PartialEmoji(name="sky_plate",    id=1519187393184399520), "price": 20000, "gen": 4, "desc": _TR },
    "Mind Plate":   { "emoji": PartialEmoji(name="mind_plate",   id=1519187406887063584), "price": 20000, "gen": 4, "desc": _TR },
    "Insect Plate": { "emoji": PartialEmoji(name="insect_plate", id=1519187418996015166), "price": 20000, "gen": 4, "desc": _TR },
    "Stone Plate":  { "emoji": PartialEmoji(name="stone_plate",  id=1519187432145293382), "price": 20000, "gen": 4, "desc": _TR },
    "Spooky Plate": { "emoji": PartialEmoji(name="spooky_plate", id=1519187444384272495), "price": 20000, "gen": 4, "desc": _TR },
    "Draco Plate":  { "emoji": PartialEmoji(name="draco_plate",  id=1519187456585633904), "price": 20000, "gen": 4, "desc": _TR },
    "Dread Plate":  { "emoji": PartialEmoji(name="dread_plate",  id=1519187470481096754), "price": 20000, "gen": 4, "desc": _TR },
    "Iron Plate":   { "emoji": PartialEmoji(name="iron_plate",   id=1519187483298893968), "price": 20000, "gen": 4, "desc": _TR },
    "Pixie Plate":  { "emoji": PartialEmoji(name="pixie_plate",  id=1519187497333035048), "price": 20000, "gen": 6, "desc": _TR }
}
GENESECT_DRIVES: ItemTable = {
    "Burn Drive":  { "emoji": PartialEmoji(name="burn_drive",  id=1519187505755459665), "price": 15000, "gen": 5, "desc": _TR },
    "Chill Drive": { "emoji": PartialEmoji(name="chill_drive", id=1519187513837752360), "price": 15000, "gen": 5, "desc": _TR },
    "Douse Drive": { "emoji": PartialEmoji(name="douse_drive", id=1519187522914095245), "price": 15000, "gen": 5, "desc": _TR },
    "Shock Drive": { "emoji": PartialEmoji(name="shock_drive", id=1519187532967841824), "price": 15000, "gen": 5, "desc": _TR }
}

MEGA_STONES: ItemTable = {
    "Venusaurite":    { "emoji": PartialEmoji(name="venusaurite",    id=1519187775478304820), "price": 15000, "gen": 6, "species_id": 3 },
    "Charizardite X": { "emoji": PartialEmoji(name="charizardite_x", id=1519187785582641174), "price": 15000, "gen": 6, "species_id": 6,   "form_suffix": "mega-x" },
    "Charizardite Y": { "emoji": PartialEmoji(name="charizardite_y", id=1519187796428849193), "price": 15000, "gen": 6, "species_id": 6,   "form_suffix": "mega-y" },
    "Blastoisinite":  { "emoji": PartialEmoji(name="blastoisinite",  id=1519187808139477022), "price": 15000, "gen": 6, "species_id": 9 },
    "Beedrillite":    { "emoji": PartialEmoji(name="beedrillite",    id=1519187818470051892), "price": 5000,  "gen": 6, "species_id": 15 },
    "Pidgeotite":     { "emoji": PartialEmoji(name="pidgeotite",     id=1519187828570062910), "price": 5000,  "gen": 6, "species_id": 18 },
    "Alakazite":      { "emoji": PartialEmoji(name="alakazite",      id=1519187838468362400), "price": 5000,  "gen": 6, "species_id": 65 },
    "Slowbronite":    { "emoji": PartialEmoji(name="slowbronite",    id=1519187850447425606), "price": 5000,  "gen": 6, "species_id": 80 },
    "Gengarite":      { "emoji": PartialEmoji(name="gengarite",      id=1519187862787194880), "price": 15000, "gen": 6, "species_id": 94 },
    "Kangaskhanite":  { "emoji": PartialEmoji(name="kangaskhanite",  id=1519187873444921536), "price": 25000, "gen": 6, "species_id": 115 },
    "Pinsirite":      { "emoji": PartialEmoji(name="pinsirite",      id=1519187882915659886), "price": 5000,  "gen": 6, "species_id": 127 },
    "Gyaradosite":    { "emoji": PartialEmoji(name="gyaradosite",    id=1519187892369363007), "price": 15000, "gen": 6, "species_id": 130 },
    "Aerodactylite":  { "emoji": PartialEmoji(name="aerodactylite",  id=1519187903966744627), "price": 5000,  "gen": 6, "species_id": 142 },
    "Mewtwonite X":   { "emoji": PartialEmoji(name="mewtwonite_x",   id=1519187915442229379), "price": 15000, "gen": 6, "species_id": 150, "form_suffix": "mega-x" },
    "Mewtwonite Y":   { "emoji": PartialEmoji(name="mewtwonite_y",   id=1519187925277868102), "price": 25000, "gen": 6, "species_id": 150, "form_suffix": "mega-y" },
    "Ampharosite":    { "emoji": PartialEmoji(name="ampharosite",    id=1519187935394795650), "price": 5000,  "gen": 6, "species_id": 181 },
    "Steelixite":     { "emoji": PartialEmoji(name="steelixite",     id=1519187944970260512), "price": 5000,  "gen": 6, "species_id": 208 },
    "Scizorite":      { "emoji": PartialEmoji(name="scizorite",      id=1519187955263213699), "price": 15000, "gen": 6, "species_id": 212 },
    "Heracronite":    { "emoji": PartialEmoji(name="heracronite",    id=1519187965371482142), "price": 5000,  "gen": 6, "species_id": 214 },
    "Houndoominite":  { "emoji": PartialEmoji(name="houndoominite",  id=1519187976809222397), "price": 5000,  "gen": 6, "species_id": 229 },
    "Tyranitarite":   { "emoji": PartialEmoji(name="tyranitarite",   id=1519187986829279272), "price": 15000, "gen": 6, "species_id": 248 },
    "Sceptilite":     { "emoji": PartialEmoji(name="sceptilite",     id=1519187997998710795), "price": 15000, "gen": 6, "species_id": 254 },
    "Blazikenite":    { "emoji": PartialEmoji(name="blazikenite",    id=1519188007855460352), "price": 15000, "gen": 6, "species_id": 257 },
    "Swampertite":    { "emoji": PartialEmoji(name="swampertite",    id=1519188017724653578), "price": 15000, "gen": 6, "species_id": 260 },
    "Gardevoirite":   { "emoji": PartialEmoji(name="gardevoirite",   id=1519188028197699624), "price": 15000, "gen": 6, "species_id": 282 },
    "Sablenite":      { "emoji": PartialEmoji(name="sablenite",      id=1519188038998036590), "price": 5000,  "gen": 6, "species_id": 302 },
    "Mawilite":       { "emoji": PartialEmoji(name="mawilite",       id=1519188050419126373), "price": 15000, "gen": 6, "species_id": 303 },
    "Aggronite":      { "emoji": PartialEmoji(name="aggronite",      id=1519188062922604676), "price": 5000,  "gen": 6, "species_id": 306 },
    "Medichamite":    { "emoji": PartialEmoji(name="medichamite",    id=1519188073525543034), "price": 5000,  "gen": 6, "species_id": 308 },
    "Manectite":      { "emoji": PartialEmoji(name="manectite",      id=1519188083663175780), "price": 5000,  "gen": 6, "species_id": 310 },
    "Sharpedonite":   { "emoji": PartialEmoji(name="sharpedonite",   id=1519188094274768917), "price": 5000,  "gen": 6, "species_id": 319 },
    "Cameruptite":    { "emoji": PartialEmoji(name="cameruptite",    id=1519188104437563483), "price": 5000,  "gen": 6, "species_id": 323 },
    "Altarianite":    { "emoji": PartialEmoji(name="altarianite",    id=1519188115028443148), "price": 15000, "gen": 6, "species_id": 334 },
    "Banettite":      { "emoji": PartialEmoji(name="banettite",      id=1519188124750577754), "price": 5000,  "gen": 6, "species_id": 354 },
    "Absolite":       { "emoji": PartialEmoji(name="absolite",       id=1519188133843959969), "price": 5000,  "gen": 6, "species_id": 359 },
    "Glalitite":      { "emoji": PartialEmoji(name="glalitite",      id=1519188144745087169), "price": 5000,  "gen": 6, "species_id": 362 },
    "Salamencite":    { "emoji": PartialEmoji(name="salamencite",    id=1519188154861486250), "price": 15000, "gen": 6, "species_id": 373 },
    "Metagrossite":   { "emoji": PartialEmoji(name="metagrossite",   id=1519188167289471151), "price": 15000, "gen": 6, "species_id": 376 },
    "Latiasite":      { "emoji": PartialEmoji(name="latiasite",      id=1519188178580279426), "price": 25000, "gen": 6, "species_id": 380 },
    "Latiosite":      { "emoji": PartialEmoji(name="latiosite",      id=1519188189519024300), "price": 25000, "gen": 6, "species_id": 381 },
    "Lopunnite":      { "emoji": PartialEmoji(name="lopunnite",      id=1519188201531773008), "price": 5000,  "gen": 6, "species_id": 428 },
    "Garchompite":    { "emoji": PartialEmoji(name="garchompite",    id=1519188212923236543), "price": 5000,  "gen": 6, "species_id": 445 },
    "Lucarionite":    { "emoji": PartialEmoji(name="lucarionite",    id=1519188224751439872), "price": 15000, "gen": 6, "species_id": 448 },
    "Abomasite":      { "emoji": PartialEmoji(name="abomasite",      id=1519188237136953487), "price": 15000, "gen": 6, "species_id": 460 },
    "Galladite":      { "emoji": PartialEmoji(name="galladite",      id=1519188248964894730), "price": 5000,  "gen": 6, "species_id": 475 },
    "Audinite":       { "emoji": PartialEmoji(name="audinite",       id=1519188259417096222), "price": 5000,  "gen": 6, "species_id": 531 },
    "Diancite":       { "emoji": PartialEmoji(name="diancite",       id=1519188271379517511), "price": 25000, "gen": 6, "species_id": 719 },
    # Legends: Z-A
    "Raichunite X":   { "emoji": PartialEmoji(name="raichunite_x",   id=1582602293373829162), "price": 5000,  "gen": 9, "species_id": 26,  "form_suffix": "mega-x" },
    "Raichunite Y":   { "emoji": PartialEmoji(name="raichunite_y",   id=1582602295168864276), "price": 5000,  "gen": 9, "species_id": 26,  "form_suffix": "mega-y" },
    "Clefablite":     { "emoji": PartialEmoji(name="clefablite",     id=1582602225002217472), "price": 5000,  "gen": 9, "species_id": 36 },
    "Victreebelite":  { "emoji": PartialEmoji(name="victreebelite",  id=1582602319059484712), "price": 5000,  "gen": 9, "species_id": 71 },
    "Starminite":     { "emoji": PartialEmoji(name="starminite",     id=1582602314521387108), "price": 15000, "gen": 9, "species_id": 121 },
    "Dragoninite":    { "emoji": PartialEmoji(name="dragoninite",    id=1582602237606363166), "price": 15000, "gen": 9, "species_id": 149 },
    "Meganiumite":    { "emoji": PartialEmoji(name="meganiumite",    id=1582602285186293830), "price": 15000, "gen": 9, "species_id": 154 },
    "Feraligite":     { "emoji": PartialEmoji(name="feraligite",     id=1582602255042093117), "price": 15000, "gen": 9, "species_id": 160 },
    "Skarmorite":     { "emoji": PartialEmoji(name="skarmorite",     id=1582602305432199189), "price": 5000,  "gen": 9, "species_id": 227 },
    "Chimechite":     { "emoji": PartialEmoji(name="chimechite",     id=1582602223072976897), "price": 5000,  "gen": 9, "species_id": 358 },
    "Absolite Z":     { "emoji": PartialEmoji(name="absolite_z",     id=1582602213769875486), "price": 5000,  "gen": 9, "species_id": 359, "form_suffix": "mega-z" },
    "Staraptite":     { "emoji": PartialEmoji(name="staraptite",     id=1582602308490104883), "price": 5000,  "gen": 9, "species_id": 398 },
    "Garchompite Z":  { "emoji": PartialEmoji(name="garchompite_z",  id=1582602263006945350), "price": 15000, "gen": 9, "species_id": 445, "form_suffix": "mega-z" },
    "Lucarionite Z":  { "emoji": PartialEmoji(name="lucarionite_z",  id=1582602278085464084), "price": 15000, "gen": 9, "species_id": 448, "form_suffix": "mega-z" },
    "Froslassite":    { "emoji": PartialEmoji(name="froslassite",    id=1582602259391447213), "price": 5000,  "gen": 9, "species_id": 478 },
    "Heatranite":     { "emoji": PartialEmoji(name="heatranite",     id=1582602276135116810), "price": 25000, "gen": 9, "species_id": 485 },
    "Darkranite":     { "emoji": PartialEmoji(name="darkranite",     id=1582602229389725758), "price": 25000, "gen": 9, "species_id": 491 },
    "Emboarite":      { "emoji": PartialEmoji(name="emboarite",      id=1582602249212006665), "price": 15000, "gen": 9, "species_id": 500 },
    "Excadrite":      { "emoji": PartialEmoji(name="excadrite",      id=1582602251405623339), "price": 5000,  "gen": 9, "species_id": 530 },
    "Scolipite":      { "emoji": PartialEmoji(name="scolipite",      id=1582602297169674260), "price": 5000,  "gen": 9, "species_id": 545 },
    "Scraftinite":    { "emoji": PartialEmoji(name="scraftinite",    id=1582602303012208690), "price": 5000,  "gen": 9, "species_id": 560 },
    "Eelektrossite":  { "emoji": PartialEmoji(name="eelektrossite",  id=1582602247081173003), "price": 5000,  "gen": 9, "species_id": 604 },
    "Chandelurite":   { "emoji": PartialEmoji(name="chandelurite",   id=1582602219277131962), "price": 15000, "gen": 9, "species_id": 609 },
    "Golurkite":      { "emoji": PartialEmoji(name="golurkite",      id=1582602270665613452), "price": 5000,  "gen": 9, "species_id": 623 },
    "Chesnaughtite":  { "emoji": PartialEmoji(name="chesnaughtite",  id=1582602221743513601), "price": 15000, "gen": 9, "species_id": 652 },
    "Delphoxite":     { "emoji": PartialEmoji(name="delphoxite",     id=1582602231344144416), "price": 15000, "gen": 9, "species_id": 655 },
    "Greninjite":     { "emoji": PartialEmoji(name="greninjite",     id=1582602272523685999), "price": 15000, "gen": 9, "species_id": 658 },
    "Pyroarite":      { "emoji": PartialEmoji(name="pyroarite",      id=1582602291070898271), "price": 5000,  "gen": 9, "species_id": 668 },
    "Floettite":      { "emoji": PartialEmoji(name="floettite",      id=1582602257311203338), "price": 15000, "gen": 9, "species_id": 670 },
    "Meowsticite":    { "emoji": PartialEmoji(name="meowsticite",    id=1582602287094693979), "price": 5000,  "gen": 9, "species_id": 678 },
    "Malamarite":     { "emoji": PartialEmoji(name="malamarite",     id=1582602282753720372), "price": 5000,  "gen": 9, "species_id": 687 },
    "Barbaracite":    { "emoji": PartialEmoji(name="barbaracite",    id=1582602215422431282), "price": 5000,  "gen": 9, "species_id": 689 },
    "Dragalgite":     { "emoji": PartialEmoji(name="dragalgite",     id=1582602235068551258), "price": 5000,  "gen": 9, "species_id": 691 },
    "Hawluchanite":   { "emoji": PartialEmoji(name="hawluchanite",   id=1582602274524500110), "price": 5000,  "gen": 9, "species_id": 701 },
    "Zygardite":      { "emoji": PartialEmoji(name="zygardite",      id=1582602322645753856), "price": 25000, "gen": 9, "species_id": 718 },
    "Crabominite":    { "emoji": PartialEmoji(name="crabominite",    id=1582602226646655047), "price": 5000,  "gen": 9, "species_id": 740 },
    "Golisopite":     { "emoji": PartialEmoji(name="golisopite",     id=1582602268954468452), "price": 15000, "gen": 9, "species_id": 768 },
    "Drampanite":     { "emoji": PartialEmoji(name="drampanite",     id=1582602239472705636), "price": 5000,  "gen": 9, "species_id": 780 },
    "Magearnite":     { "emoji": PartialEmoji(name="magearnite",     id=1582602280585400471), "price": 25000, "gen": 9, "species_id": 801 },
    "Zeraorite":      { "emoji": PartialEmoji(name="zeraorite",      id=1582602320493936753), "price": 25000, "gen": 9, "species_id": 807 },
    "Falinksite":     { "emoji": PartialEmoji(name="falinksite",     id=1582602253070508148), "price": 5000,  "gen": 9, "species_id": 870 },
    "Scovillainite":  { "emoji": PartialEmoji(name="scovillainite",  id=1582602299694383255), "price": 5000,  "gen": 9, "species_id": 952 },
    "Glimmoranite":   { "emoji": PartialEmoji(name="glimmoranite",   id=1582602267213701272), "price": 15000, "gen": 9, "species_id": 970 },
    "Tatsugirinite":  { "emoji": PartialEmoji(name="tatsugirinite",  id=1582602316459024499), "price": 5000,  "gen": 9, "species_id": 978 },
    "Baxcalibrite":   { "emoji": PartialEmoji(name="baxcalibrite",   id=1582602216978518087), "price": 15000, "gen": 9, "species_id": 998 }
}
_species_mega_stones: dict[int, list[str]] = {}
for _name, _d in MEGA_STONES.items():
    _species_mega_stones.setdefault(_d["species_id"], []).append(_name)
SPECIES_MEGA_STONES: dict[int, list[str]] = _species_mega_stones

_X_Y_Z_MEGA = re.compile(r"-mega-[xyz]$")


def mega_stone_matches_form(stone: dict[str, Any], form_slug: str) -> bool:
    suffix = stone.get("form_suffix")
    return form_slug.endswith(f"-{suffix}") if suffix else not _X_Y_Z_MEGA.search(form_slug)


def mega_stone_for_form(species_id: int, form_slug: str) -> str | None:
    return next((n for n in SPECIES_MEGA_STONES.get(species_id, ()) if mega_stone_matches_form(MEGA_STONES[n], form_slug)), None)


EV_VITAMINS: ItemTable = {
    "HP Up":   { "emoji": PartialEmoji(name="hp_up",   id=1519188275439337562), "stat": "hp",  "price": 2000, "gen": 1, "desc": _TR },
    "Protein": { "emoji": PartialEmoji(name="protein", id=1519188280015589557), "stat": "atk", "price": 2000, "gen": 1, "desc": _TR },
    "Iron":    { "emoji": PartialEmoji(name="iron",    id=1519188283794657321), "stat": "def", "price": 2000, "gen": 1, "desc": _TR },
    "Calcium": { "emoji": PartialEmoji(name="calcium", id=1519188288190021642), "stat": "spa", "price": 2000, "gen": 1, "desc": _TR },
    "Zinc":    { "emoji": PartialEmoji(name="zinc",    id=1519188292418011268), "stat": "spd", "price": 2000, "gen": 1, "desc": _TR },
    "Carbos":  { "emoji": PartialEmoji(name="carbos",  id=1519188296880754759), "stat": "spe", "price": 2000, "gen": 1, "desc": _TR }
}
EV_BERRIES: ItemTable = {
    "Pomeg Berry":  { "emoji": PartialEmoji(name="pomeg_berry",  id=1519188304501801136), "stat": "hp",  "price": 500, "gen": 3, "desc": _TR },
    "Kelpsy Berry": { "emoji": PartialEmoji(name="kelpsy_berry", id=1519188312550543413), "stat": "atk", "price": 500, "gen": 3, "desc": _TR },
    "Qualot Berry": { "emoji": PartialEmoji(name="qualot_berry", id=1519188319999623188), "stat": "def", "price": 500, "gen": 3, "desc": _TR },
    "Hondew Berry": { "emoji": PartialEmoji(name="hondew_berry", id=1519188326895063070), "stat": "spa", "price": 500, "gen": 3, "desc": _TR },
    "Grepa Berry":  { "emoji": PartialEmoji(name="grepa_berry",  id=1519188333643956398), "stat": "spd", "price": 500, "gen": 3, "desc": _TR },
    "Tamato Berry": { "emoji": PartialEmoji(name="tamato_berry", id=1519188342519107715), "stat": "spe", "price": 500, "gen": 3, "desc": _TR }
}
CUSTOM_TRAINING_ITEMS: ItemTable = {
    "IV Booster":       { "emoji": PartialEmoji(name="iv_booster",      id=1585605337744941167), "price": 80000,  "gen": 6, "desc": _TR },
    "EV Reorganizer":   { "emoji": PartialEmoji(name="ev_reorganizer",  id=1585605287878991943), "price": 100000, "gen": 6, "desc": _TR },
    "PP Up":            { "emoji": PartialEmoji(name="pp_up",           id=1522722481134243972), "price": 4000,   "gen": 2, "desc": _TR },
    "PP Max":           { "emoji": PartialEmoji(name="pp_max",          id=1522722485232075022), "price": 10000,  "gen": 3, "desc": _TR },
    "Nature Capsule":   { "emoji": PartialEmoji(name="nature_capsule",  id=1585605352165216318), "price": 40000,  "gen": 6, "desc": _TR },
    MAX_CANDY:          { "emoji": PartialEmoji(name="dynamax_candy",   id=1582295787193372753), "price": 30000,  "gen": 8, "desc": _TR, "desc_args": { "max": DYNAMAX_MAX_LEVEL } },
    MAX_SOUP:           { "emoji": PartialEmoji(name="max_soup",        id=1585605344019750932), "price": 60000,  "gen": 8, "desc": _TR },
    TERA_SHARD:         { "emoji": PartialEmoji(name="tera_shard",      id=1585607622797819935), "price": 1000,   "gen": 9, "desc": _TR, "desc_args": { "count": TERA_SHARDS_PER_CHANGE } },
    "Ability Capsule":  { "emoji": PartialEmoji(name="ability_capsule", id=1535869544915148840), "price": 5000,   "gen": 6, "desc": _TR }
}

TM_EMOJIS: dict[str, PartialEmoji] = {
    "Normal":   PartialEmoji(name="tm_normal",   id=1535555983085142056),
    "Fire":     PartialEmoji(name="tm_fire",     id=1535556024097054801),
    "Water":    PartialEmoji(name="tm_water",    id=1535556029247393792),
    "Electric": PartialEmoji(name="tm_electric", id=1535556037556572210),
    "Grass":    PartialEmoji(name="tm_grass",    id=1535556033697677372),
    "Ice":      PartialEmoji(name="tm_ice",      id=1535556046372741150),
    "Fighting": PartialEmoji(name="tm_fighting", id=1535555987065274459),
    "Poison":   PartialEmoji(name="tm_poison",   id=1535555996980609034),
    "Ground":   PartialEmoji(name="tm_ground",   id=1535556001535889459),
    "Flying":   PartialEmoji(name="tm_flying",   id=1535555991528022056),
    "Psychic":  PartialEmoji(name="tm_psychic",  id=1535556041809461268),
    "Bug":      PartialEmoji(name="tm_bug",      id=1535556010293596243),
    "Rock":     PartialEmoji(name="tm_rock",     id=1535556006048702504),
    "Ghost":    PartialEmoji(name="tm_ghost",    id=1535556015087550504),
    "Dragon":   PartialEmoji(name="tm_dragon",   id=1535556051406168095),
    "Dark":     PartialEmoji(name="tm_dark",     id=1535556056053317733),
    "Steel":    PartialEmoji(name="tm_steel",    id=1535556020192153660),
    "Fairy":    PartialEmoji(name="tm_fairy",    id=1535556059941314570)
}

HOLDABLE_ITEMS: ItemTable = {
    **HELD_ITEMS, **MEGA_STONES, **TRADE_EVOLUTION_ITEMS, **ARCEUS_PLATES, **GENESECT_DRIVES
}

SHOP_CATEGORIES: list[tuple[str, PartialEmoji | str, ItemTable]] = [
    ("Poké Balls", POKEBALL_EMOJI["Poké Ball"], POKEBALL_DATA),
    ("Battle Items", PartialEmoji(name="potion", id=1519185975195074730), BATTLE_ITEMS),
    ("Held Items", PartialEmoji(name="life_orb", id=1519186136445091861), HELD_ITEMS),
    ("Evolution Items", PartialEmoji(name="water_stone", id=1519187551108333580), { **EVOLUTION_ITEMS, **TRADE_EVOLUTION_ITEMS }),
    ("Training Items", PartialEmoji(name="hp_up", id=1519188275439337562), { **EV_VITAMINS, **EV_BERRIES, **CUSTOM_TRAINING_ITEMS }),
    ("Mega Stones", PartialEmoji(name="mega_o", id=1582249198844125184), MEGA_STONES),
    ("TMs", TM_EMOJIS["Dragon"], {}),
    ("Miscellaneous", PartialEmoji(name="gracidea", id=1519186229340405910), { **FORM_ITEMS, **ARCEUS_PLATES, **GENESECT_DRIVES })
]

ALL_CATALOG_TABLES: list[ItemTable] = [
    POKEBALL_DATA, BATTLE_ITEMS, HELD_ITEMS, EVOLUTION_ITEMS, TRADE_EVOLUTION_ITEMS,
    FORM_ITEMS, ARCEUS_PLATES, GENESECT_DRIVES, MEGA_STONES, EV_VITAMINS, EV_BERRIES,
    CUSTOM_TRAINING_ITEMS
]

_DESC_KEY_PREFIX = "pokemon.dex.items_repo."
_DESCRIBED_TABLES: dict[str, ItemTable] = {
    "pokeball": POKEBALL_DATA, "battle": BATTLE_ITEMS, "held": HELD_ITEMS, "evolution": EVOLUTION_ITEMS,
    "trade_evolution": TRADE_EVOLUTION_ITEMS, "form": FORM_ITEMS, "arceus_plate": ARCEUS_PLATES,
    "genesect_drive": GENESECT_DRIVES, "mega_stone": MEGA_STONES, "ev_vitamin": EV_VITAMINS,
    "ev_berry": EV_BERRIES, "custom_training": CUSTOM_TRAINING_ITEMS
}


def _desc_slug(name: str) -> str:
    folded = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "_", folded).strip("_")


def _attach_descriptions() -> None:
    for table_key, table in _DESCRIBED_TABLES.items():
        for name, data in table.items():
            if data.get("desc") is not _TR or "desc_key" in data:
                continue
            if name in Z_CRYSTAL_TYPES:
                data["desc_key"], data["desc_args"] = _DESC_KEY_PREFIX + "desc.z_crystal", {"type": Z_CRYSTAL_TYPES[name]}
            else:
                data["desc_key"] = f"{_DESC_KEY_PREFIX}desc.{table_key}.{_desc_slug(name)}"
                data["desc_args"] = data.get("desc_args", {})
            data["desc"] = i18n.tr(i18n.DEFAULT_LANGUAGE, data["desc_key"], **data["desc_args"])


_attach_descriptions()


def item_desc(data: dict[str, Any], lang: str = i18n.DEFAULT_LANGUAGE) -> str:
    key = data.get("desc_key")
    if key is None:
        return data.get("desc") or ""
    return i18n.tr(lang, key, **data.get("desc_args", {}))


def shop_category_label(name: str, lang: str = i18n.DEFAULT_LANGUAGE) -> str:
    return i18n.tr(lang, f"{_DESC_KEY_PREFIX}category.{_desc_slug(name)}") if name in _CATEGORY_NAMES else name


_CATEGORY_NAMES = frozenset(name for name, _emoji, _table in SHOP_CATEGORIES)


@dataclass(frozen=True, slots=True)
class ItemInfo:
    name: str
    table: str
    price: int | None
    emoji: object
    description: str
    gen_introduced: int
    fling_power: int | None = None
    fling_effect: str | None = None


def find_item(name: str) -> ItemInfo | None:
    for table_name, table in (
        ("balls", POKEBALL_DATA), ("battle", BATTLE_ITEMS), ("held", HELD_ITEMS),
        ("evolution", EVOLUTION_ITEMS), ("trade_evolution", TRADE_EVOLUTION_ITEMS),
        ("form", FORM_ITEMS), ("plate", ARCEUS_PLATES), ("drive", GENESECT_DRIVES),
        ("mega_stone", MEGA_STONES), ("vitamin", EV_VITAMINS), ("berry", EV_BERRIES),
        ("training", CUSTOM_TRAINING_ITEMS)
    ):
        entry = table.get(name)
        if entry is not None:
            fling = get_fling_data(name)
            return ItemInfo(
                name=name, table=table_name, price=entry.get("price"),
                emoji=entry.get("emoji", "🎁"), description=entry.get("desc", ""),
                gen_introduced=entry.get("gen", 1),
                fling_power=fling.get("fling_power"), fling_effect=fling.get("fling_effect")
            )
    return None


def available_in(table: ItemTable, ruleset: GenerationRuleset) -> dict[str, dict]:
    return { name: entry for name, entry in table.items() if entry.get("gen", 1) <= ruleset.number }


_FLING_EFFECTS = { "brn": "burn", "par": "paralysis", "psn": "poison", "tox": "bad_poison", "slp": "sleep", "frz": "freeze" }


def get_fling_data(item_name: str | None) -> dict:
    fling = (items_data().get(item_name or "") or {}).get("fling")
    if not fling:
        return { "fling_power": None, "fling_effect": None }
    effect = _FLING_EFFECTS.get(fling.get("status")) or ("flinch" if fling.get("volatile") == "flinch" else None)
    return { "fling_power": fling["bp"], "fling_effect": effect }
