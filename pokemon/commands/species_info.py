from __future__ import annotations

import asyncio
import random
from datetime import datetime
from io import BytesIO
from json import loads
from math import ceil, cos, pi, sin
from PIL import Image, ImageDraw, ImageFont

from discord import ButtonStyle, Embed, File, Interaction, MediaGalleryItem, PartialEmoji, SelectOption, SeparatorSpacing
from discord.app_commands import autocomplete, describe
from discord.ui import ActionRow, Button, Container, LayoutView, MediaGallery, Section, Select, Separator, TextDisplay, Thumbnail, button
from discord.utils import MISSING

from core import i18n
from core.rarity import RARITY_COLORS, RARITY_EMOJI
from core.views import SimplePageView

from pokemon.battle.abilities.type_conversion import converted_move_type
from pokemon.battle.gimmick_data import SIGNATURE_Z, default_tera_type
from pokemon.battle.types import type_effectiveness
from pokemon.commands import repository
from pokemon.commands.breeding import egg_hatch_hours
from pokemon.commands.dex_search import resolve_species, species_autocomplete
from pokemon.commands.display import FAINTED, FEMALE, MALE, SHINY, STATUS_EMOJI, TYPE_EMOJI, gender_str, item_display, pokemoji, poketypes, species_emoji
from pokemon.commands.groups import pokemon_group
from pokemon.commands.leveling import total_xp_for_level
from pokemon.commands.moveset import move_display_name, move_summary
from pokemon.commands.resolve import resolve_owned_pokemon, respond
from pokemon.commands.spawning import has_natures
from pokemon.commands.stats import calc_stat_with_nature, iv_avg_percent, pokemon_max_hp, pokemon_stats
from pokemon.dex.abilities_repo import get_default_repository as get_ability_flavor
from pokemon.dex.evolution import EvolutionCondition, get_default_repository as get_evolution_repo
from pokemon.dex.form_rules import GENDER_FORM_SPECIES
from pokemon.dex.items_repo import MEGA_STONES, POKEBALL_EMOJI, mega_stone_for_form
from pokemon.dex.learnsets_repo import get_default_repository as get_learnsets
from pokemon.dex.natures import NATURE_MODS
from pokemon.dex.species import RARITY_TIERS, Species, SpeciesForm, carry_form_slug, egg_group_name, get_default_repository as get_species_repo
from pokemon.dex.sprites import official_artwork_url
from pokemon.dex.stat_keys import STAT_KEYS, STAT_LABEL, STAT_SHORT
from pokemon.dex.type_chart import TYPE_COLOR, TYPE_ORDER
from pokemon.generations.ruleset import ALL_GENERATIONS, DEFAULT_GENERATION, GenerationRuleset
from pokemon.generations.species_types import types_override

_GEN_ROMAN: dict[int, str] = { 1: "I", 2: "II", 3: "III", 4: "IV", 5: "V", 6: "VI", 7: "VII", 8: "VIII", 9: "IX", 10: "X" }


def _species_mega_stones() -> dict[int, list[str]]:
    out: dict[int, list[str]] = {}
    for name, data in MEGA_STONES.items():
        out.setdefault(data["species_id"], []).append(name)
    return out


_SPECIES_MEGA_STONES = _species_mega_stones()


ABILITY_TYPE_MODS: dict[str, dict[str, float]] = {
    "levitate": { "Ground": 0.0 },
    "volt-absorb": { "Electric": 0.0 },
    "lightning-rod": { "Electric": 0.0 },
    "motor-drive": { "Electric": 0.0 },
    "water-absorb": { "Water": 0.0 },
    "storm-drain": { "Water": 0.0 },
    "dry-skin": { "Water": 0.0, "Fire": 1.25 },
    "flash-fire": { "Fire": 0.0 },
    "well-baked-body": { "Fire": 0.0 },
    "sap-sipper": { "Grass": 0.0 },
    "earth-eater": { "Ground": 0.0 },
    "thick-fat": { "Fire": 0.5, "Ice": 0.5 },
    "heatproof": { "Fire": 0.5 },
    "water-bubble": { "Fire": 0.5 },
    "purifying-salt": { "Ghost": 0.5 },
    "fluffy": { "Fire": 2.0 }
}
SUPER_EFFECTIVE_REDUCERS = frozenset({ "filter", "solid-rock", "prism-armor" })
WONDER_GUARD = "wonder-guard"

STELLAR_EMOJI = PartialEmoji(name="type_stellar", id=1585094384364556382)


_FONT_PATHS = {
    "bold": ["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
             "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"],
    "reg": ["/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"]
}
_font_cache: dict[tuple[str, int], ImageFont.FreeTypeFont] = {}


_MONO_PATHS = {
    "reg": ["/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationMono-Regular.ttf"],
    "bold": ["/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf",
             "/usr/share/fonts/truetype/liberation/LiberationMono-Bold.ttf"]
}
_mono_cache: dict[tuple[str, int], ImageFont.FreeTypeFont] = {}


_MULT_COLOR: dict[float, tuple[int, int, int]] = {
    0.0: (27, 27, 38), 0.25: (124, 0, 0), 0.375: (144, 0, 0), 0.5: (164, 0, 0), 1.25: (60, 112, 10), 1.5: (68, 140, 8),
    2.0: (78, 154, 6), 3.0: (96, 184, 16), 4.0: (115, 210, 22)
}
_MULT_LABEL: dict[float, str] = { 0.0: "0", 0.25: "¼", 0.375: "⅜", 0.5: "½", 1.25: "1¼", 1.5: "1½", 2.0: "2", 3.0: "3", 4.0: "4" }
_CELL_BORDER = (60, 60, 68, 255)
_CELL_BLANK_FILL = (255, 255, 255, 18)


_ANSI_RGB: dict[int, tuple[int, int, int]] = {
    31: (222, 70, 74), 32: (27, 141, 77), 33: (179, 108, 0),
    34: (38, 120, 210), 35: (196, 58, 140), 36: (0, 137, 149)
}
_SB_TEXT, _SB_DIM = (228, 228, 230), (150, 150, 156)
_STAT_SCALE: list[tuple[int, tuple[int, int, int]]] = [
    (30, _ANSI_RGB[31]), (60, _ANSI_RGB[33]), (90, _ANSI_RGB[32]),
    (120, _ANSI_RGB[36]), (150, _ANSI_RGB[34]), (255, _ANSI_RGB[35])
]
STAT_BLOCK_WIDTH = 320

_XP_RGB = (88, 160, 255)
SHADE_CELL = 2

_HEX_STAT_ORDER = ["hp", "atk", "def", "spd", "spe", "spa"]
_PENTAGON_STAT_ORDER = ["hp", "atk", "def", "spe", "spa"]
_UNIFIED_SPECIAL_LABEL = "Spc"
_NO_CHART_ABILITY = "__none__"


def affects_type_chart(ability: str | None) -> bool:
    return bool(ability) and (ability in ABILITY_TYPE_MODS or ability in SUPER_EFFECTIVE_REDUCERS or ability == WONDER_GUARD)


def apply_ability(ability: str | None, attacking_type: str, base_multiplier: float) -> float:
    if ability is None:
        return base_multiplier
    if ability == WONDER_GUARD:
        return base_multiplier if base_multiplier > 1 else 0.0
    if ability in SUPER_EFFECTIVE_REDUCERS:
        return base_multiplier * 0.75 if base_multiplier > 1 else base_multiplier
    return base_multiplier * ABILITY_TYPE_MODS.get(ability, {}).get(attacking_type, 1.0)


def _ruleset_for(generation: int | None) -> GenerationRuleset:
    return ALL_GENERATIONS.get(generation, DEFAULT_GENERATION)


def generation_types(species: Species, form: SpeciesForm | None, generation: int | None) -> tuple[str, ...]:
    if form is not None:
        return form.types
    override = types_override(generation, species.id) if generation is not None else None
    return tuple(override) if override else species.types


def base_stat_total(base_stats: dict[str, int], unified_special: bool = False) -> int:
    total = sum(base_stats.values())
    if unified_special:
        total -= base_stats.get("spd", 0)
    return total


def visual_rarity(species: Species) -> str:
    bst_floor = { "common": 0, "uncommon": 400, "rare": 500, "epic": 575 }
    max_nudge_idx = RARITY_TIERS.index("epic")

    base = species.rarity
    idx = RARITY_TIERS.index(base) if base in RARITY_TIERS else 0
    if idx >= max_nudge_idx:
        return base

    catch_rate, bst = species.catch_rate, species.bst
    floor = bst_floor.get(base, 0)
    next_floor = bst_floor.get(RARITY_TIERS[idx + 1], floor + 175) if idx + 1 < len(RARITY_TIERS) else floor + 175
    gap = max(1, next_floor - floor)
    bst_progress = max(0.0, min(1.5, (bst - floor) / gap))

    catch_factor = max(0.0, min(1.0, (90 - catch_rate) / 90))
    combined = 0.5 * catch_factor + 0.5 * min(1.0, bst_progress)

    min_catch_factor = 0.15
    nudge_threshold = 0.5 if idx < max_nudge_idx - 2 else 0.7 if idx < max_nudge_idx - 1 else 0.9
    if catch_factor >= min_catch_factor and combined >= nudge_threshold:
        idx += 1
    return RARITY_TIERS[idx]


def catch_prob_pokeball_fullhp(catch_rate: int) -> float:
    a = catch_rate / 3.0
    if a >= 255:
        return 100.0
    a = max(1.0, a)
    b = 1_048_560.0 / ((16_711_680.0 / a) ** 0.25)
    return min(100.0, (b / 65_536.0) ** 4 * 100.0)


def gender_display(gender_rate: int | None, lang: str = i18n.DEFAULT_LANGUAGE) -> str:
    if gender_rate is None or gender_rate == -1:
        return i18n.tr(lang, "pokemon.species_info.genderless")
    if gender_rate == 0:
        return i18n.tr(lang, "pokemon.species_info.male_only", male=MALE)
    if gender_rate == 8:
        return i18n.tr(lang, "pokemon.species_info.female_only", female=FEMALE)
    f_pct = gender_rate * 12.5
    return f"{MALE} {100 - f_pct:.4g}% · {FEMALE} {f_pct:.4g}%"


def ev_yield_display(effort_yield: dict) -> str:
    parts = [f"+{v:,} {STAT_LABEL[k]}" for k, v in effort_yield.items() if v > 0]
    return "  ".join(parts) or "—"


def evo_condition_desc(e: EvolutionCondition, lang: str = i18n.DEFAULT_LANGUAGE) -> str:
    parts: list[str] = []
    if e.min_level:
        parts.append(f"Lv. {e.min_level}")
    elif e.trigger == "trade":
        held = e.held_item
        parts.append(i18n.tr(lang, "pokemon.species_info.trade_with", item=held.replace("-", " ").title()) if held
                     else i18n.tr(lang, "pokemon.species_info.trade"))
    elif e.item:
        parts.append(e.item.replace("-", " ").title())
    if e.min_happiness:
        parts.append(i18n.tr(lang, "pokemon.species_info.bond", min_happiness=e.min_happiness))
    if e.time_of_day:
        parts.append(e.time_of_day.title())
    if e.known_move:
        parts.append(i18n.tr(lang, "pokemon.species_info.knows_move", move=move_display_name(e.known_move)))
    if e.known_move_type:
        parts.append(i18n.tr(lang, "pokemon.species_info.knows_type", known_move_type=e.known_move_type.title()))
    if e.gender == 1:
        parts.append(i18n.tr(lang, "pokemon.species_info.female"))
    elif e.gender == 2:
        parts.append(i18n.tr(lang, "pokemon.species_info.male"))
    return ", ".join(parts) or (e.trigger or "").replace("-", " ").title()


def evo_chain_text(species_id: int, shiny: bool = False, lang: str = i18n.DEFAULT_LANGUAGE, form_slug: str | None = None,
                   generation: int | None = None) -> str:
    species_repo = get_species_repo()
    origin = species_repo.get(species_id)
    evo_repo = get_evolution_repo()

    base = species_id
    seen: set[int] = set()
    while True:
        sp = species_repo.get(base)
        if not sp or sp.prevo is None or sp.prevo in seen:
            break
        seen.add(base)
        base = sp.prevo

    viewed_gender = None
    gender_forms = GENDER_FORM_SPECIES.get(species_id)
    if gender_forms is not None:
        viewed_gender = 1 if form_slug == gender_forms["female"] else 2

    def applies(evo: EvolutionCondition, from_form: str | None) -> bool:
        if not evo.allows_form(from_form) or not evo.exists_in(generation):
            return False
        return not (evo.to_id == species_id and viewed_gender is not None and evo.gender not in (None, viewed_gender))

    lines: list[str] = []

    def _walk(sid: int, depth: int, cond: str | None = None) -> None:
        if depth > 6 or len(lines) > 24:
            return
        sp2 = species_repo.get(sid)
        name = sp2.name if sp2 else f"#{sid}"
        stage_form = carry_form_slug(origin, form_slug, sp2)
        pad = " \u200b \u200b " * depth
        hi = "**" if sid == species_id else ""
        suffix = f" \u200b *({cond})*" if cond else ""
        lines.append(f"{pad} \u200b \u200b └ {species_emoji(sid, shiny, stage_form)} {hi}{name}{hi}{suffix}")
        for evo in evo_repo.evolutions_from(sid):
            if applies(evo, stage_form):
                _walk(evo.to_id, depth + 1, evo_condition_desc(evo, lang))

    _walk(base, 0)
    return "\n".join(lines) if len(lines) > 1 else i18n.tr(lang, "pokemon.species_info.no_evolution")


def _stat_dis(stat: str, nature: str) -> str:
    dis = STAT_SHORT[stat]
    if nature == "Perfect":
        return f"\u001b[32m{dis:<3}\u001b[0m"
    if nature == "Wretch":
        return f"\u001b[31m{dis:<3}\u001b[0m"
    mods = NATURE_MODS.get(nature)
    if mods and stat in mods:
        return f"\u001b[{32 if mods[0] == stat else 31}m{dis:<3}\u001b[0m"
    return f"{dis:<3}"


def _get_font(style: str, size: int):
    key = (style, size)
    if key not in _font_cache:
        for path in _FONT_PATHS.get(style, _FONT_PATHS["reg"]):
            try:
                _font_cache[key] = ImageFont.truetype(path, size)
                break
            except Exception:
                continue
        else:
            _font_cache[key] = ImageFont.load_default()
    return _font_cache[key]


def _draw_shadowed_text(img, xy: tuple[float, float], text: str, font, fill=(255, 255, 255, 255)) -> None:
    if len(fill) == 3:
        fill = (*fill, 255)
    x, y = xy
    pad = 4
    tw = int(font.getlength(text))
    th = font.size
    lw, lh = tw + pad * 2 + 4, th + pad * 2 + 4
    ox, oy = int(x) - pad, int(y) - pad
    layer = Image.new("RGBA", (lw, lh), (0, 0, 0, 0))
    ld = ImageDraw.Draw(layer)
    lx, ly = x - ox, y - oy
    for dx, dy in ((0, 2), (-1, -1), (0, -1), (-1, 0), (0, 1), (1, 0)):
        ld.text((lx + dx, ly + dy), text, font=font, fill=(0, 0, 0, 80))
    ld.text((lx + 1, ly + 1), text, font=font, fill=(0, 0, 0, 120))
    ld.text((lx, ly), text, font=font, fill=fill)
    img.alpha_composite(layer, dest=(ox, oy))


def _mono(style: str, size: int):
    key = (style, size)
    if key not in _mono_cache:
        for path in _MONO_PATHS[style]:
            try:
                _mono_cache[key] = ImageFont.truetype(path, size)
                break
            except OSError:
                continue
        else:
            _mono_cache[key] = ImageFont.load_default()
    return _mono_cache[key]


def stat_value_rgb(value: int) -> tuple[int, int, int]:
    if value <= _STAT_SCALE[0][0]:
        return _STAT_SCALE[0][1]
    for (v0, c0), (v1, c1) in zip(_STAT_SCALE, _STAT_SCALE[1:]):
        if value <= v1:
            t = (value - v0) / (v1 - v0)
            return tuple(round(a + (b - a) * t) for a, b in zip(c0, c1))
    return _STAT_SCALE[-1][1]


def _draw_semibold(draw: ImageDraw.ImageDraw, xy: tuple[float, float], text: str, font, fill: tuple[int, int, int], anchor: str = "la") -> None:
    draw.text((xy[0] + 1, xy[1]), text, font=font, fill=fill + (120,), anchor=anchor)
    draw.text(xy, text, font=font, fill=fill + (255,), anchor=anchor)


def _panel(width: int, height: int) -> Image.Image:
    s = 4
    big = Image.new("RGBA", (width * s, height * s), (0, 0, 0, 0))
    ImageDraw.Draw(big).rounded_rectangle([0, 0, width * s - 1, height * s - 1], radius=12 * s, fill=(0, 0, 0, 38), outline=(255, 255, 255, 30), width=s)
    return big.resize((width, height), Image.LANCZOS)


def _draw_bar(draw: ImageDraw.ImageDraw, x0: int, y0: int, x1: int, y1: int, frac: float, rgb: tuple[int, int, int]) -> None:
    fill_x = x0 + round((x1 - x0) * max(0.0, min(1.0, frac)))
    if fill_x > x0:
        draw.rectangle([x0, y0, fill_x - 1, y1 - 1], fill=rgb + (255,))
    if fill_x >= x1:
        return
    draw.rectangle([fill_x, y0, x1 - 1, y1 - 1], fill=rgb + (40,))
    c = SHADE_CELL
    for y in range(y0, y1):
        for x in range(fill_x, x1):
            if ((x - x0) // c + (y - y0) // c) % 2 == 0:
                draw.point((x, y), fill=rgb + (175,))


def _stat_label_rgb(stat: str, nature: str | None) -> tuple[int, int, int]:
    if nature == "Perfect":
        return _ANSI_RGB[32]
    if nature == "Wretch":
        return _ANSI_RGB[31]
    mods = NATURE_MODS.get(nature) if nature else None
    if mods and stat in mods:
        return _ANSI_RGB[32] if mods[0] == stat else _ANSI_RGB[31]
    return _SB_TEXT


def render_base_stats(base_stats: dict, nature: str | None = None, width: int = STAT_BLOCK_WIDTH, filename: str = "base_stats.png", unified_special: bool = False) -> File:
    rows = [(k, base_stats[k]) for k in STAT_KEYS if base_stats[k] and not (unified_special and k == "spd")]
    if unified_special:
        nature = None
    pad_x, pad_y, row_h, gap = 12, 10, 22, 2
    height = pad_y * 2 + max(1, len(rows)) * row_h - gap

    img = _panel(width, height)
    draw = ImageDraw.Draw(img)
    font = _mono("reg", 14)
    dot_x = pad_x + round(font.getlength("SpD")) + 8
    num_right = dot_x + round(font.getlength("·")) + 8 + round(font.getlength("000"))
    bar_x0, bar_x1 = num_right + 12, width - pad_x

    for i, (key, v) in enumerate(rows):
        y0 = pad_y + i * row_h
        y1 = y0 + row_h - gap
        _draw_bar(draw, bar_x0, y0, bar_x1, y1, v / 255, stat_value_rgb(v))
        mid = (y0 + y1) / 2
        label = _UNIFIED_SPECIAL_LABEL if unified_special and key == "spa" else STAT_SHORT[key]
        _draw_semibold(draw, (pad_x, mid), label, font, _stat_label_rgb(key, nature), "lm")
        _draw_semibold(draw, (dot_x, mid), "·", font, _SB_DIM, "lm")
        _draw_semibold(draw, (num_right, mid), str(v), font, _SB_TEXT, "rm")

    buf = BytesIO()
    img.save(buf, "PNG")
    buf.seek(0)
    return File(buf, filename=filename)


def render_level_bar(level: int, xp_into_level: int, xp_needed: int, width: int = STAT_BLOCK_WIDTH, filename: str = "level.png") -> File:
    pad_x, pad_y = 12, 9
    height = 52
    img = _panel(width, height)
    draw = ImageDraw.Draw(img)
    f_lbl, f_lvl, f_xp = _mono("reg", 13), _mono("bold", 17), _mono("reg", 12)

    maxed = level >= 100
    top = pad_y + 9
    _draw_semibold(draw, (pad_x, top), "Lv.", f_lbl, _SB_DIM, "ls")
    draw.text((pad_x + round(f_lbl.getlength("Lv. ")), top + 1), str(level), font=f_lvl, fill=_SB_TEXT, anchor="ls")
    if maxed:
        right = "MAX LEVEL"
    else:
        right = f"{max(0, xp_into_level):,} / {xp_needed:,} XP"
    _draw_semibold(draw, (width - pad_x, top), right, f_xp, _SB_DIM, "rs")

    bar_y0, bar_y1 = height - pad_y - 14, height - pad_y
    _draw_bar(draw, pad_x, bar_y0, width - pad_x, bar_y1, 1.0 if maxed else xp_into_level / max(1, xp_needed), _XP_RGB)

    buf = BytesIO()
    img.save(buf, "PNG")
    buf.seek(0)
    return File(buf, filename=filename)


def _generate_type_chart_image_sync(defender_types: list[str], ability: str | None = None, ruleset: GenerationRuleset | None = None) -> File:
    types = [t for t in TYPE_ORDER if ruleset is None or ruleset.type_available(t)]
    mults = {t: apply_ability(ability, t, type_effectiveness(t, defender_types, ruleset=ruleset)) for t in types}
    rows = 3 if len(types) == 15 else 2  # Gen 1's fifteen types fit a tidy 3 x 5 block
    cols = ceil(len(types) / rows)
    rows_of_types = [types[i:i + cols] for i in range(0, len(types), cols)]

    cell_x, cell_y, gap_x, gap_y_inner, gap_y_between, pad = 46, 28, 3, 2, 12, 8
    width = pad * 2 + cols * cell_x + (cols - 1) * gap_x
    row_block_h = cell_y + gap_y_inner + cell_y
    height = pad * 2 + rows * row_block_h + (rows - 1) * gap_y_between

    img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img, "RGBA")
    f_head, f_val = _get_font("bold", 13), _get_font("bold", 14)

    for r, row_types in enumerate(rows_of_types):
        y0 = pad + r * (row_block_h + gap_y_between)
        for c, t in enumerate(row_types):
            x0 = pad + c * (cell_x + gap_x)
            hcol = TYPE_COLOR.get(t, (120, 120, 120))
            draw.rectangle([x0, y0, x0 + cell_x, y0 + cell_y], fill=hcol + (255,), outline=_CELL_BORDER, width=1)
            abbr = t[:3].upper()
            tw = draw.textlength(abbr, font=f_head)
            _draw_shadowed_text(img, (x0 + (cell_x - tw) / 2, y0 + (cell_y - f_head.size) / 2 - 1), abbr, f_head)

            vy0 = y0 + cell_y + gap_y_inner
            mult = mults[t]
            if mult == 1.0:
                draw.rectangle([x0, vy0, x0 + cell_x, vy0 + cell_y], fill=_CELL_BLANK_FILL, outline=_CELL_BORDER, width=1)
            else:
                vcol = _MULT_COLOR.get(mult, (90, 90, 90))
                draw.rectangle([x0, vy0, x0 + cell_x, vy0 + cell_y], fill=vcol + (255,), outline=_CELL_BORDER, width=1)
                label = _MULT_LABEL.get(mult, f"{mult:g}")
                lw = draw.textlength(label, font=f_val)
                _draw_shadowed_text(img, (x0 + (cell_x - lw) / 2, vy0 + (cell_y - f_val.size) / 2 - 1), label, f_val, (255, 221, 87))

    buf = BytesIO()
    img.save(buf, "PNG")
    buf.seek(0)
    return File(buf, filename="type_chart.png")


def _hex_point(cx, cy, radius, index, total=len(_HEX_STAT_ORDER)):
    angle = -pi / 2 + index * (2 * pi / total)
    return cx + radius * cos(angle), cy + radius * sin(angle)


def _generate_iv_ev_hexagon_sync(ivs: dict, evs: dict, base_stats: dict, level: int, nature: str, size: int = 320, unified_special: bool = False,
                                   stat_values: dict | None = None) -> File:
    order = _PENTAGON_STAT_ORDER if unified_special else _HEX_STAT_ORDER
    sides = len(order)
    pad = 60
    cx, cy = size // 2, size // 2
    max_r = size // 2 - pad

    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img, "RGBA")
    font, font_sm, font_val = _get_font("bold", 13), _get_font("reg", 11), _get_font("reg", 10)

    for frac in (0.25, 0.5, 0.75, 1.0):
        pts = [_hex_point(cx, cy, max_r * frac, i, sides) for i in range(sides)]
        draw.polygon(pts, outline=(120, 120, 130, 140))

    for i, key in enumerate(order):
        x, y = _hex_point(cx, cy, max_r, i, sides)
        draw.line([(cx, cy), (x, y)], fill=(120, 120, 130, 140), width=1)
        lx, ly = _hex_point(cx, cy, max_r + 24, i, sides)
        label = _UNIFIED_SPECIAL_LABEL if unified_special and key == "spa" else STAT_SHORT[key]
        if stat_values:
            stat_val = stat_values[key]
        elif key == "hp":
            stat_val = int((2 * base_stats[key] + ivs[key] + evs[key] // 4) * level / 100) + level + 10
        else:
            stat_val = calc_stat_with_nature(base_stats[key], level, ivs[key], evs[key], key, nature)
        tw = draw.textlength(label, font=font)
        draw.text((lx - tw / 2, ly - 11), label, fill=(230, 230, 235), font=font)
        vtxt = str(stat_val)
        vw = draw.textlength(vtxt, font=font_val)
        draw.text((lx - vw / 2, ly + 3), vtxt, fill=(165, 190, 225), font=font_val)

    def _poly_for(values: dict, scale: float, floor: float = 0.0, sqrt: bool = False):
        pts = []
        for i, k in enumerate(order):
            frac = max(0.0, min(1.0, values.get(k, 0) / scale))
            if sqrt:
                frac = frac ** 0.5
            pts.append(_hex_point(cx, cy, max_r * (floor + (1 - floor) * frac), i, sides))
        return pts

    iv_pts = _poly_for(ivs, 31)
    ev_pts = _poly_for(evs, 252, floor=0.08, sqrt=True)

    ev_layer = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    ImageDraw.Draw(ev_layer, "RGBA").polygon(ev_pts, fill=(231, 76, 60, 90), outline=(231, 76, 60, 230))
    img = Image.alpha_composite(img, ev_layer)

    iv_layer = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    ImageDraw.Draw(iv_layer, "RGBA").polygon(iv_pts, fill=(52, 152, 219, 90), outline=(52, 152, 219, 230))
    img = Image.alpha_composite(img, iv_layer)

    draw = ImageDraw.Draw(img, "RGBA")
    for (x, y), (x2, y2) in zip(iv_pts, ev_pts):
        draw.ellipse([x - 3, y - 3, x + 3, y + 3], fill=(52, 152, 219, 255))
        draw.ellipse([x2 - 3, y2 - 3, x2 + 3, y2 + 3], fill=(231, 76, 60, 255))

    draw.rectangle([10, size - 26, 24, size - 16], fill=(52, 152, 219, 220))
    draw.text((28, size - 28), f"IV ({iv_avg_percent(ivs):.0f}%)", fill=(230, 230, 235), font=font_sm)
    draw.rectangle([10, size - 44, 24, size - 34], fill=(231, 76, 60, 220))
    draw.text((28, size - 46), f"EV ({sum(evs.values())}/510)", fill=(230, 230, 235), font=font_sm)

    buf = BytesIO()
    img.save(buf, "PNG")
    buf.seek(0)
    return File(buf, filename="stats_hex.png")


def sorted_abilities(species: Species | SpeciesForm, fallback: Species | None = None) -> list:
    return sorted(species.abilities or (fallback.abilities if fallback else ()), key=lambda a: a.is_hidden)


def _ability_effect_summary(name: str, lang: str = i18n.DEFAULT_LANGUAGE) -> str:
    mods = ABILITY_TYPE_MODS.get(name)
    if mods:
        return ", ".join(f"{t} ×{m:g}" for t, m in mods.items())
    return i18n.tr(lang, "pokemon.species_info.se_reduced") if name != WONDER_GUARD else i18n.tr(lang, "pokemon.species_info.se_only")


def _gallery(file: File) -> MediaGallery:
    return MediaGallery(MediaGalleryItem(f"attachment://{file.filename}"))


class SpeciesButtons(ActionRow):
    def __init__(self, user_id: int, species: Species, shiny: bool = False, generation: int | None = None, lang: str = i18n.DEFAULT_LANGUAGE):
        super().__init__()
        self.lang = lang
        self.btn_moves.label = i18n.tr(lang, "pokemon.species_info.move_list")
        self.btn_abilities.label = i18n.tr(lang, "pokemon.species_info.ability_info")
        self.user_id = user_id
        self.species = species
        self.shiny = shiny
        self.generation = generation

    @button(label="Move List", emoji="📋", style=ButtonStyle.blurple, custom_id="sv:moves")
    async def btn_moves(self, ctx: Interaction, _: Button):
        lang = await i18n.get_user_language(ctx.user.id)
        learnset = get_learnsets().get(self.species.id, self.generation)

        def _line(mv_name: str, tag: str) -> str:
            summary = move_summary(mv_name)
            power = summary["base_power"] if summary["base_power"] else "—"
            typ = TYPE_EMOJI.get(summary["type_name"], "❔")
            cat_e = "⚔️" if summary["category"] == "physical" else "✨" if summary["category"] == "special" else "🌀"
            return (f"`{tag:<6}` {cat_e} {typ} **{move_display_name(mv_name)}** \u200b · \u200b {power} BP \u200b · \u200b {summary['pp']} PP")

        evo_lines = [_line(mv, i18n.tr(lang, "pokemon.species_info.tag_evo")) for lvl, mv in learnset.level_moves if lvl == 0]
        lv_lines = [_line(mv, f"Lv.{lvl:>3}") for lvl, mv in learnset.level_moves if lvl > 0]
        egg_lines = [_line(mv, i18n.tr(lang, "pokemon.species_info.tag_egg")) for mv in sorted(learnset.egg_moves)]
        oth_lines = [_line(mv, "TM") for mv in sorted(set(learnset.tm_moves) | set(learnset.tutor_moves))]

        event_lines = [_line(mv, i18n.tr(lang, "pokemon.species_info.tag_event")) for mv in sorted(learnset.event_moves)]

        sections = [s for s in (evo_lines, lv_lines, egg_lines, oth_lines, event_lines) if s]
        all_lines: list[str] = []
        for i, sec in enumerate(sections):
            if i > 0:
                all_lines.append("-" * 34)
            all_lines.extend(sec)
        all_lines = all_lines or [i18n.tr(lang, "pokemon.species_info.no_move_data")]

        page_size = 18
        chunks = [all_lines[i:i + page_size] for i in range(0, len(all_lines), page_size)] or [[]]

        def _embed_for(idx: int) -> Embed:
            return Embed(
                title=i18n.tr(
                    self.lang, "pokemon.species_info.learnable",
                    emoji=species_emoji(self.species.id, self.shiny),
                    species=self.species.name
                ),
                description="\n".join(chunks[idx]), color=0xF52754
            ).set_footer(
                text=i18n.tr(
                    self.lang, "pokemon.species_info.learnable_footer",
                    page=idx + 1,
                    count=len(chunks),
                    evolution_count=len(evo_lines),
                    level_count=len(lv_lines),
                    egg_count=len(egg_lines),
                    other_count=len(oth_lines)
                )
            )

        embeds = [_embed_for(i) for i in range(len(chunks))]
        await ctx.response.send_message(
            embed=embeds[0], view=SimplePageView(embeds, ctx.user.id) if len(embeds) > 1 else MISSING,
            ephemeral=True
        )

    @button(label="Ability Info", emoji="✨", style=ButtonStyle.blurple, custom_id="sv:abilities")
    async def btn_abilities(self, ctx: Interaction, _: Button):
        lang = await i18n.get_user_language(ctx.user.id)
        await ctx.response.defer(ephemeral=True, thinking=True)
        if not sorted_abilities(self.species):
            await ctx.edit_original_response(content=i18n.tr(lang, "pokemon.species_info.no_ability_data"))
            return
        flavor_repo = get_ability_flavor()
        embed = Embed(
            title=i18n.tr(
                self.lang, "pokemon.species_info.abilities_title",
                emoji=species_emoji(self.species.id, self.shiny),
                species=self.species.name
            ),
            color=0x5865F2
        )
        for ab in sorted_abilities(self.species):
            label = move_display_name(ab.name)
            if ab.is_hidden:
                label = i18n.tr(self.lang, "pokemon.species_info.hidden_ability_label", name=label)
            embed.add_field(name=label, value=flavor_repo.get(ab.name) or "—", inline=False)
        await ctx.edit_original_response(embed=embed)


async def _server_generation(ctx: Interaction) -> int | None:
    if not ctx.guild_id:
        return None
    return (await repository.get_pokemon_config(ctx.guild_id)).get("generation")


_BASE_FORM = "-"
_SELECT_MAX_OPTIONS = 25


class SpeciesLayout(LayoutView):
    def __init__(self, user_id: int, species: Species, shiny: bool = False, ability: str | None = None, generation: int | None = None, lang: str = i18n.DEFAULT_LANGUAGE, form_slug: str | None = None):
        super().__init__(timeout=None)
        self.lang = lang
        self.user_id, self.shiny = user_id, shiny
        self.species = get_species_repo().for_generation(species.id, generation)
        self.generation = generation
        self.ruleset = _ruleset_for(generation)
        self.ability: str | None = ability
        self.form_slug: str | None = form_slug if species.form(form_slug) else None
        self._bst_images: dict[str | None, bytes] = {}

    def _chart_ability(self) -> str | None:
        ability = self.ability
        if not affects_type_chart(ability) or not self.ruleset.mechanics.has_abilities or not self.ruleset.ability_allowed(ability):
            return None
        return ability

    def _form_selects(self) -> list[ActionRow]:
        species, shiny = self.species, self.shiny
        if not species.forms and not species.mega_forms:
            return []
        unified = self.ruleset.mechanics.unified_special
        options = [SelectOption(
            label=species.name[:100], value=_BASE_FORM, emoji=species_emoji(species.id, shiny),
            description=f"{' / '.join(generation_types(species, None, self.generation))} · BST {base_stat_total(species.base_stats, unified)}", default=self.form_slug is None
        )]

        for form in (*species.forms, *species.mega_forms):
            key = "pokemon.species_info.mega_option_desc" if form.is_mega else "pokemon.species_info.form_option_desc"
            options.append(SelectOption(
                label=form.name[:100], value=form.slug, emoji=species_emoji(species.id, shiny, form.slug),
                description=i18n.tr(self.lang, key, types=" / ".join(form.types), bst=base_stat_total(form.base_stats, unified))[:100],
                default=form.slug == self.form_slug
            ))

        chunks = [options[i:i + _SELECT_MAX_OPTIONS] for i in range(0, len(options), _SELECT_MAX_OPTIONS)]
        rows = []
        for n, chunk in enumerate(chunks, 1):
            placeholder = i18n.tr(self.lang, "pokemon.species_info.form_select")
            if len(chunks) > 1:
                placeholder += f" ({n}/{len(chunks)})"
            select = Select(placeholder=placeholder, options=chunk)
            select.callback = self._on_pick_form
            rows.append(ActionRow(select))

        return rows

    async def _on_pick_form(self, ctx: Interaction) -> None:
        value = ctx.data["values"][0]
        self.form_slug = None if value == _BASE_FORM else value
        if self.ability not in {a.name for a in sorted_abilities(self.species.form(self.form_slug) or self.species, self.species)}:
            self.ability = None
        files = await self.build()
        await ctx.response.edit_message(view=self, attachments=files)

    async def build(self) -> list[File]:
        species, shiny = self.species, self.shiny
        form = species.form(self.form_slug)
        shown = form or species
        shown_types = generation_types(species, form, self.generation)
        unified = self.ruleset.mechanics.unified_special
        self.clear_items()
        rarity = visual_rarity(species).upper()
        chart_ability = self._chart_ability()
        chart_file = await asyncio.to_thread(_generate_type_chart_image_sync, list(shown_types), chart_ability, self.ruleset)
        if self.form_slug not in self._bst_images:
            self._bst_images[self.form_slug] = (await asyncio.to_thread(render_base_stats, shown.base_stats, unified_special=unified)).fp.getvalue()
        bst_file = File(BytesIO(self._bst_images[self.form_slug]), filename="base_stats.png")

        flavor = (species.flavor_text or "").strip()
        header = [
            f"## #{species.id:03d}  {species_emoji(species.id, shiny, self.form_slug)} {form.name if form else species.name}",
            i18n.tr(
                self.lang, "pokemon.species_info.rarity_line",
                genus=species.genus,
                rarity_emoji=RARITY_EMOJI.get(rarity, '⚪'),
                rarity=rarity,
                generation=_GEN_ROMAN.get(species.generation_introduced, '?')
            ),
            poketypes(shown_types)
        ]
        if flavor:
            header.append(f"\u200b\n*{flavor}*")
        catch_pct = catch_prob_pokeball_fullhp(species.catch_rate)
        egg_grps = ", ".join(egg_group_name(g, self.generation) for g in species.egg_groups) or i18n.tr(self.lang, "pokemon.species_info.unknown")
        facts = [
            i18n.tr(self.lang, "pokemon.species_info.height_weight", height_m=species.height_m, weight_kg=species.weight_kg),
            i18n.tr(self.lang, "pokemon.species_info.catch_rate", catch_rate=species.catch_rate, catch_pct=catch_pct),
            i18n.tr(
                self.lang, "pokemon.species_info.friendship_growth",
                base_friendship=species.base_friendship,
                growth_rate=species.growth_rate.replace('-', ' ').title()
            ),
            i18n.tr(self.lang, "pokemon.species_info.gender", gender=gender_display(species.gender_rate, self.lang)),
            i18n.tr(
                self.lang, "pokemon.species_info.eggs",
                egg_grps=egg_grps,
                hatch_counter=species.hatch_counter,
                hours=egg_hatch_hours(species.id)
            ),
            i18n.tr(
                self.lang, "pokemon.species_info.ev_yield",
                yields=ev_yield_display(species.effort_yield),
                base_experience=species.base_experience
            )
        ]
        abilities = sorted_abilities(shown, species)
        ab_lines = [f"**{move_display_name(a.name)}**{'  ' + i18n.tr(self.lang, 'pokemon.species_info.hidden_tag') if a.is_hidden else ''}" for a in abilities]

        container = Container(accent_colour=RARITY_COLORS.get(rarity, 0x5865F2))
        container.add_item(Section("\n".join(header), accessory=Thumbnail(official_artwork_url(species.id, shiny, self.form_slug))))
        container.add_item(Separator())
        container.add_item(TextDisplay("\n".join(facts)))
        container.add_item(TextDisplay(i18n.tr(self.lang, "pokemon.species_info.abilities_bold") + "\n" + ("\n".join(ab_lines) or "—")))
        container.add_item(TextDisplay(i18n.tr(self.lang, "pokemon.species_info.base_stats_bold", bst=base_stat_total(shown.base_stats, unified))))
        container.add_item(_gallery(bst_file))
        container.add_item(TextDisplay(i18n.tr(self.lang, "pokemon.species_info.evolution_chain") + "\n" + evo_chain_text(species.id, shiny, self.lang, self.form_slug, self.generation)))
        if species.mega_forms:
            stones = _SPECIES_MEGA_STONES.get(species.id, [])
            if form is not None and form.is_mega:
                stones = [st for st in [mega_stone_for_form(species.id, form.slug)] if st]
            stone_str = "  ".join(f"{MEGA_STONES[st]['emoji']} **{st}**" for st in stones)
            names = "  /  ".join(f.name for f in species.mega_forms)
            container.add_item(TextDisplay(i18n.tr(self.lang, "pokemon.species_info.mega_title.other" if len(species.mega_forms) > 1 else "pokemon.species_info.mega_title.one")
                + f"\n{stone_str or names}"))
        container.add_item(Separator())
        if chart_ability:
            container.add_item(TextDisplay(i18n.tr(
            self.lang, "pokemon.species_info.type_chart_ability",
            move=move_display_name(chart_ability),
            ability_effect_summary=_ability_effect_summary(chart_ability, self.lang))))
        else:
            container.add_item(TextDisplay(i18n.tr(self.lang, "pokemon.species_info.type_chart")))
        container.add_item(_gallery(chart_file))
        container.add_item(TextDisplay(f"-# **`#{species.id:03d}` {species.name} \u200b · \u200b pika pika**"))

        if len(abilities) >= 2 and any(affects_type_chart(a.name) for a in abilities):
            options = [
                SelectOption(
                    label=i18n.tr(self.lang, "pokemon.species_info.hidden_short_label", name=move_display_name(a.name)) if a.is_hidden else move_display_name(a.name), value=a.name,
                    description=_ability_effect_summary(a.name, self.lang)[:100] if affects_type_chart(a.name) else i18n.tr(self.lang, "pokemon.species_info.no_effect"), default=a.name == self.ability
                ) for a in abilities
            ]
            select = Select(placeholder=i18n.tr(self.lang, "pokemon.species_info.chart_select"), options=options)
            select.callback = self._on_pick_ability
            container.add_item(ActionRow(select))
        for row in self._form_selects():
            container.add_item(row)
        container.add_item(SpeciesButtons(self.user_id, species, shiny, self.generation, self.lang))
        self.add_item(container)
        return [chart_file, bst_file]

    async def _on_pick_ability(self, ctx: Interaction) -> None:
        self.ability = ctx.data["values"][0]
        files = await self.build()
        await ctx.response.edit_message(view=self, attachments=files)


class SpeciesLinkButtons(ActionRow):
    def __init__(self, species: Species, shiny: bool = False, ability: str | None = None, lang: str = i18n.DEFAULT_LANGUAGE, form_slug: str | None = None):
        super().__init__()
        self._view_species.label = i18n.tr(lang, "pokemon.species_info.species_button")
        self.species, self.shiny, self.ability, self.form_slug = species, shiny, ability, form_slug

    @button(label="Species Info", emoji="📖", style=ButtonStyle.blurple)
    async def _view_species(self, ctx: Interaction, _: Button):
        layout = SpeciesLayout(
            ctx.user.id, self.species, self.shiny, ability=self.ability, generation=await _server_generation(ctx),
            lang=await i18n.get_user_language(ctx.user.id), form_slug=self.form_slug
        )
        files = await layout.build()
        await ctx.response.send_message(view=layout, files=files, ephemeral=True)


@pokemon_group.command(name="species", description="View detailed information about any Pokémon species")
@describe(
    query="National Dex number (e.g. 25) or name (e.g. Pikachu)",
    ephemeral="Whether to make this species visible only to you or not"
)
@autocomplete(query=species_autocomplete)
async def pokemon_species(ctx: Interaction, query: str, ephemeral: bool = True):
    lang = await i18n.get_user_language(ctx.user.id)
    species = resolve_species(query, fuzzy=True)
    if species is None:
        await ctx.response.send_message(
            i18n.tr(lang, "pokemon.species_info.species_not_found", query=query), ephemeral=True
        )
        return

    layout = SpeciesLayout(
        ctx.user.id, species, shiny=random.randint(1, 4096) == 1, generation=await _server_generation(ctx),
        lang=await i18n.get_user_language(ctx.user.id)
    )
    files = await layout.build()
    await ctx.response.send_message(view=layout, files=files, ephemeral=ephemeral)


async def build_pokemon_info_layout(p: dict, lang: str = i18n.DEFAULT_LANGUAGE, generation: int | None = None) -> tuple[LayoutView, list[File]]:
    species_repo = get_species_repo()
    species = species_repo.for_generation(p["species_id"], generation)
    if not species:
        species = Species(
            id=p["species_id"], name="?", types=(), base_stats={}, abilities=(),
            height_m=0, weight_kg=0, gender_rate=-1, catch_rate=45, base_experience=64,
            growth_rate="medium-fast", base_friendship=70, egg_groups=(),
            generation_introduced=1, hatch_counter=20, rarity="common"
        )

    form = species.form(p.get("form"))
    display_types = form.types if form else species.types
    display_stats = form.base_stats if form else species.base_stats
    base_name = form.name if form else species.name
    rarity = visual_rarity(species).upper()
    shiny = bool(p["shiny"])

    max_hp = pokemon_max_hp(p, species, generation)
    cur_hp = min(p.get("current_hp") or max_hp, max_hp)
    nature = p["nature"] if has_natures(generation) else None
    ball = POKEBALL_EMOJI.get(p.get("ball_type", "Poké Ball"), "🔴")

    name = p.get("nickname") or base_name
    header = [
        f"## {ball} {SHINY + ' ' if shiny else ''}{name}",
        f"{pokemoji(p)} **{p.get('nickname') or i18n.tr(lang, 'pokemon.species_info.unnamed')}** \u200b · \u200b {base_name}",
        poketypes(display_types),
        f"{RARITY_EMOJI.get(rarity, '⚪')} {rarity}"
    ]

    xp = total_xp_for_level(p["level"], species.growth_rate)
    needed = max(1, total_xp_for_level(p["level"] + 1, species.growth_rate) - xp)
    current = int(p["xp"] - xp)
    line1 = [f"**HP** {0 if p.get('fainted_at') else cur_hp}/{max_hp}"]
    g = gender_str(p.get("gender"))
    if g:
        line1.append(i18n.tr(lang, "pokemon.species_info.gender_line", symbol=g, gender=i18n.tr(lang, f"pokemon.common.{p.get('gender') or 'genderless'}").capitalize()))
    line2 = [i18n.tr(lang, "pokemon.species_info.bond_line", bond=p.get('friendship', 70))]
    if nature:
        line2.insert(0, i18n.tr(lang, "pokemon.species_info.nature_line", nature=nature))
    line3 = []
    status = p.get("status_cond")
    ability = p.get("ability")
    if status:
        line3.append(i18n.tr(
            lang, "pokemon.species_info.status_line",
            emoji=STATUS_EMOJI.get(status, ''),
            status=status.replace('_', ' ').title()
        ))
    if p.get("held_item"):
        line3.append(i18n.tr(lang, "pokemon.species_info.held_line", item=item_display(p['held_item'])))
    mechanics = _ruleset_for(generation).mechanics
    line4 = []
    if mechanics.has_terastallization:
        tera = p.get("tera_type") or default_tera_type(species, p.get("form"), p["id"])
        line4.append(i18n.tr(lang, "pokemon.species_info.tera_line", type=f"{TYPE_EMOJI.get(tera, STELLAR_EMOJI)} **{tera}**"))
    if mechanics.has_z_moves:
        crystal = next((name for name, sig in SIGNATURE_Z.items() if sig["species_id"] == species.id), None)
        if crystal is not None:
            line4.append(i18n.tr(lang, "pokemon.species_info.z_crystal_line", crystal=item_display(crystal)))
    info_lines = [" \u200b · \u200b ".join(line) for line in (line1, line2, line3, line4) if line]
    if ability:
        info_lines.extend(["\u200b", i18n.tr(lang, "pokemon.species_info.ability_line", move=move_display_name(ability))])
    if p.get("fainted_at"):
        dt = datetime.fromisoformat(p["fainted_at"])
        info_lines.append(i18n.tr(lang, "pokemon.species_info.fainted_since", fainted=FAINTED, timestamp=int(dt.timestamp())))

    moves_raw = loads(p.get("moves") or "[]")
    if moves_raw:
        indent = " \u200b" * 8
        move_lines = []
        for mv in moves_raw:
            summary = move_summary(mv["name"])
            power = summary["base_power"] if summary["base_power"] else "—"
            move_type = converted_move_type(ability, mv["name"], summary["type_name"]) or summary["type_name"]
            typ = TYPE_EMOJI.get(move_type, "❔")
            cat_emoji = "⚔️" if summary["category"] == "physical" else "✨" if summary["category"] == "special" else "🌀"
            move_lines.append(
                f"{typ} **{move_display_name(mv['name'])}** ({cat_emoji}) \u200b · \u200b {power} BP\n"
                f"{indent} · \u200b PP {mv['pp']}/{mv['max_pp']}"
            )
        moves_text = i18n.tr(lang, "pokemon.species_info.moves_bold") + "\n" + "\n".join(move_lines)
    else:
        moves_text = i18n.tr(lang, "pokemon.species_info.moves_bold") + "\n" + i18n.tr(lang, "pokemon.species_info.moves_none")

    cosmetic_id = p.get("cosmetic_species_id")
    if cosmetic_id and cosmetic_id != p["species_id"]:
        art = official_artwork_url(cosmetic_id, shiny, p.get("cosmetic_form"))
    else:
        art = official_artwork_url(p["species_id"], shiny, p.get("form"))

    gap = lambda: Separator(visible=False, spacing=SeparatorSpacing.small)
    container = Container(accent_colour=RARITY_COLORS.get(rarity, 0x5865F2))
    container.add_item(Section("\n".join(header), accessory=Thumbnail(art)))
    files: list[File] = []
    level_file = await asyncio.to_thread(render_level_bar, p["level"], current, needed)
    files.append(level_file)
    container.add_item(_gallery(level_file))
    container.add_item(TextDisplay("\n".join(info_lines)))
    container.add_item(Separator())
    container.add_item(TextDisplay(moves_text))
    container.add_item(gap())

    if display_stats:
        bst_file = await asyncio.to_thread(render_base_stats, display_stats, nature, unified_special=mechanics.unified_special)
        files.append(bst_file)
        container.add_item(TextDisplay(i18n.tr(lang, "pokemon.species_info.base_stats_bold_2", display_bst=base_stat_total(display_stats, mechanics.unified_special))))
        container.add_item(_gallery(bst_file))

    evos = [
        e for e in get_evolution_repo().evolutions_from(p["species_id"])
        if e.allows_form(p.get("form")) and e.exists_in(generation)
    ]
    if evos:
        container.add_item(TextDisplay(i18n.tr(lang, "pokemon.species_info.evolutions_bold") + "\n" + "\n".join(
            f" \u200b \u200b └ {species_emoji(e.to_id, shiny, carry_form_slug(species, p.get('form'), get_species_repo().get(e.to_id)))}"
            f" **{e.to_name}** ({evo_condition_desc(e, lang)})" for e in evos
        )))
    stones = _SPECIES_MEGA_STONES.get(p["species_id"], [])
    if stones:
        form_str = "  /  ".join(f.name for f in species.mega_forms) if species.mega_forms else i18n.tr(lang, "pokemon.species_info.mega_name", species=species.name)
        stone_str = " / ".join(f"{MEGA_STONES[st]['emoji']} {st}" for st in stones)
        container.add_item(TextDisplay(i18n.tr(lang, "pokemon.species_info.mega_block", form_str=form_str, stone_str=stone_str)))

    ivs = repository.parse_ivs(p["ivs"])
    evs = repository.parse_evs(p.get("evs"))
    unified_special = mechanics.unified_special
    hex_file = await asyncio.to_thread(_generate_iv_ev_hexagon_sync, ivs, evs, display_stats, p["level"], nature or "Hardy",
                                       unified_special=unified_special,
                                       stat_values=pokemon_stats(p, species, generation) if display_stats else None)
    files.append(hex_file)
    container.add_item(Separator())
    container.add_item(_gallery(hex_file))

    caught_dt = datetime.fromisoformat(p["caught_at"]) if p.get("caught_at") else None
    caught_str = caught_dt.strftime("%d/%m/%Y %H:%M:%S") if caught_dt else i18n.tr(lang, "pokemon.species_info.unknown")
    container.add_item(TextDisplay(i18n.tr(lang, "pokemon.species_info.caught_line", caught_str=caught_str, id=p['id'])))
    container.add_item(SpeciesLinkButtons(species, shiny, ability=p.get("ability"), lang=lang, form_slug=p.get("form")))

    layout = LayoutView(timeout=300)
    layout.add_item(container)
    return layout, files


@pokemon_group.command(name="info", description="View detailed info about one of your Pokémon")
@describe(
    pokemon="Pokémon ID, nickname, or species name",
    ephemeral="Whether to make this visible only to you or not"
)
async def pokemon_info(ctx: Interaction, pokemon: str, ephemeral: bool = True):
    lang = await i18n.get_user_language(ctx.user.id)
    p = await resolve_owned_pokemon(ctx, pokemon)
    if not p or p["owner_id"] != ctx.user.id:
        await respond(ctx, i18n.tr(lang, "pokemon.species_info.no_match", pokemon=pokemon), ephemeral=True)
        return
    layout, files = await build_pokemon_info_layout(p, lang, await _server_generation(ctx))
    if not ctx.response.is_done():
        await ctx.response.send_message(view=layout, files=files, ephemeral=ephemeral)
    elif ephemeral:
        await ctx.edit_original_response(content=None, embeds=[], view=layout, attachments=files)
    else:
        await ctx.delete_original_response()
        await ctx.followup.send(view=layout, files=files)


async def setup(bot) -> None:
    pass