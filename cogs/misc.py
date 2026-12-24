from __future__ import annotations

import asyncio
import hashlib
import random
import re
from typing import Any

from discord import AllowedMentions, Embed, Interaction, Message
from discord.app_commands import allowed_contexts, command, describe
from discord.ext import commands

from core import i18n
from core.emoji import custom_hash
from core.nlp import parse
from core.text import format_reply

MAX_DICE_PER_TERM = 1000
MAX_DIE_SIDES = 100000
MAX_TOTAL_DICE = 20000
MAX_GROUP_REPEATS = 100

DICE_MATCH = r"^(\d+|)([dD])(\d+)( |)(-[aAdD]|)$"

_GROUP_RE = re.compile(
    r"^\s*(\d{1,3})\s*\((.+)\)\s*(kh\d+|kl\d+|dh\d+|dl\d+)?\s*$",
    re.IGNORECASE | re.DOTALL)


class DiceParseError(Exception):
    def __init__(self, key: str, **fmt: Any):
        super().__init__(key)
        self.key = key
        self.fmt = fmt


_DICE_TOKEN_RE = re.compile(
    r"([+-]?)(\d*)d(\d+)(kh\d+|kl\d+|dh\d+|dl\d+)?|([+-]?\d+)(?!d)", re.IGNORECASE)

_FULL_EXPR_RE = re.compile(
    r"^[+-]?(?:\d*d\d+(?:kh\d+|kl\d+|dh\d+|dl\d+)?|\d+)"
    r"(?:[+-](?:\d*d\d+(?:kh\d+|kl\d+|dh\d+|dl\d+)?|\d+))*$",
    re.IGNORECASE
)

_ADV_SUFFIX_RE = re.compile(r"-\s*([ad])\s*$", re.IGNORECASE)


def _roll_dice_term(count: int, sides: int, keep: str | None) -> tuple[list[int], int]:
    if count <= 0 or count > MAX_DICE_PER_TERM:
        raise DiceParseError("count_per_term", max=MAX_DICE_PER_TERM)
    if sides <= 0 or sides > MAX_DIE_SIDES:
        raise DiceParseError("sides", max=MAX_DIE_SIDES)

    rolls = [random.randint(1, sides) for _ in range(count)]
    kept = rolls

    if keep:
        kind = keep[:2].lower()
        n = max(1, min(int(keep[2:]), count))
        ordered = sorted(range(count), key=lambda i: rolls[i], reverse=(kind in ("kh", "dh")))
        if kind in ("kh", "kl"):
            keep_idx = set(ordered[:n])
        else:
            drop_idx = set(ordered[:n])
            keep_idx = {i for i in range(count) if i not in drop_idx}
        kept = [rolls[i] for i in keep_idx]

    return rolls, sum(kept)


def _roll_expression_once(expr: str) -> tuple[int, list[str]]:
    if not _FULL_EXPR_RE.fullmatch(expr):
        raise DiceParseError("unparsable")

    total = 0
    detail_lines: list[str] = []
    total_dice_used = 0

    for m in _DICE_TOKEN_RE.finditer(expr):
        if m.group(3):
            sign = -1 if m.group(1) == "-" else 1
            count = int(m.group(2)) if m.group(2) else 1
            sides = int(m.group(3))
            keep = m.group(4)

            total_dice_used += count
            if total_dice_used > MAX_TOTAL_DICE:
                raise DiceParseError("too_many", max=MAX_TOTAL_DICE)

            rolls, kept_sum = _roll_dice_term(count, sides, keep)
            total += sign * kept_sum

            roll_str = ", ".join(str(r) for r in rolls)
            keep_note = f" ({keep})" if keep else ""
            sign_str = "−" if sign < 0 else ""
            detail_lines.append(f"{sign_str}{count}d{sides}{keep_note}: [{roll_str}] = {kept_sum}")
        else:
            val = int(m.group(5))
            total += val
            detail_lines.append(f"{'+' if val >= 0 else ''}{val}")

    if not detail_lines:
        raise DiceParseError("no_terms")

    return total, detail_lines


def _roll_expression_with_adv(expr: str, adv_mode: str | None, lang: str = i18n.DEFAULT_LANGUAGE) -> tuple[int, list[str]]:
    if adv_mode is None:
        return _roll_expression_once(expr)

    total_a, details_a = _roll_expression_once(expr)
    total_b, details_b = _roll_expression_once(expr)
    label_a, label_b = i18n.tr(lang, "misc.dice.roll_a"), i18n.tr(lang, "misc.dice.roll_b")
    if adv_mode == "a":
        chosen_total, chosen_label, other_total = (
            (total_a, label_a, total_b) if total_a >= total_b else (total_b, label_b, total_a))
        mode_label = i18n.tr(lang, "misc.dice.advantage")
    else:
        chosen_total, chosen_label, other_total = (
            (total_a, label_a, total_b) if total_a <= total_b else (total_b, label_b, total_a))
        mode_label = i18n.tr(lang, "misc.dice.disadvantage")

    sep = " ​ · ​ "
    combined_details = [f"**{mode_label}**",
                        i18n.tr(lang, "misc.dice.roll_line", label=label_a, rolls=sep.join(details_a), total=f"{total_a:,}"),
                        i18n.tr(lang, "misc.dice.roll_line", label=label_b, rolls=sep.join(details_b), total=f"{total_b:,}"),
                        i18n.tr(lang, "misc.dice.kept", label=chosen_label, kept=f"{chosen_total:,}", other=f"{other_total:,}")]
    return chosen_total, combined_details


def roll_dice_group(count_str: str, inner_expr: str, group_keep: str | None = None,
                    lang: str = i18n.DEFAULT_LANGUAGE) -> dict:
    count = int(count_str)
    if count < 1 or count > MAX_GROUP_REPEATS:
        raise DiceParseError("group_repeats", max=MAX_GROUP_REPEATS)

    inner = inner_expr.strip().lower().replace(" ", "")
    if not inner:
        raise DiceParseError("group_empty")

    adv_match = _ADV_SUFFIX_RE.search(inner)
    adv_mode = adv_match.group(1).lower() if adv_match else None
    base_expr = inner[:adv_match.start()] if adv_match else inner
    if not base_expr:
        raise DiceParseError("group_no_base")

    total_dice_used = 0
    for m in _DICE_TOKEN_RE.finditer(base_expr):
        if m.group(3):
            total_dice_used += (int(m.group(2)) if m.group(2) else 1) * count * (2 if adv_mode else 1)
    if total_dice_used > MAX_TOTAL_DICE:
        raise DiceParseError("group_too_many", max=MAX_TOTAL_DICE)

    results = []
    running_sum = 0
    for _ in range(count):
        total, detail = _roll_expression_with_adv(base_expr, adv_mode, lang)
        results.append({"total": total, "detail": detail})
        running_sum += total

    kept_indices = set(range(count))
    if group_keep:
        kind = group_keep[:2].lower()
        n = max(1, min(int(group_keep[2:]), count))
        ordered = sorted(range(count), key=lambda i: results[i]["total"], reverse=(kind in ("kh", "dh")))
        if kind in ("kh", "kl"):
            kept_indices = set(ordered[:n])
        else:
            drop_idx = set(ordered[:n])
            kept_indices = {i for i in range(count) if i not in drop_idx}

    for i, r in enumerate(results):
        r["kept"] = i in kept_indices
    kept_sum = sum(r["total"] for r in results if r["kept"])

    return {"mode": "group", "count": count, "base_expr": base_expr, "adv_mode": adv_mode,
            "results": results, "sum": kept_sum, "raw_sum": running_sum, "group_keep": group_keep}


def roll_dice_expression(raw: str, lang: str = i18n.DEFAULT_LANGUAGE) -> dict:
    stripped = raw.strip()
    group_match = _GROUP_RE.match(stripped)
    if group_match:
        return roll_dice_group(group_match.group(1), group_match.group(2), group_match.group(3), lang)

    expr = stripped.lower().replace(" ", "")
    if not expr:
        raise DiceParseError("empty")
    if len(expr) > 100:
        raise DiceParseError("too_long")

    adv_match = _ADV_SUFFIX_RE.search(expr)
    adv_mode = adv_match.group(1).lower() if adv_match else None
    base_expr = expr[:adv_match.start()] if adv_match else expr
    if not base_expr:
        raise DiceParseError("no_base")

    total, details = _roll_expression_with_adv(base_expr, adv_mode, lang)
    return {"mode": "single", "total": total, "rolls_detail": details, "adv_mode": adv_mode}


def _roll_many(amount: int, sides: int, advantage: bool, disadvantage: bool) -> tuple[list[int], int]:
    nums = []
    for _ in range(amount):
        num = random.randint(1, sides)
        if advantage or disadvantage:
            second = random.randint(1, sides)
            if second > num and advantage:
                num = second
            elif second < num and disadvantage:
                num = second
        nums.append(num)
    return nums, sum(nums)


async def handle_dice(message: Message):
    m = re.search(DICE_MATCH, message.content)
    if not m:
        return

    dice_amount = m.group(1)
    die_sides = m.group(3)
    has_advantage = m.group(5).lower() == "-a"
    has_disadvantage = m.group(5).lower() == "-d"

    if dice_amount == "":
        dice_amount = 1
    dice_amount = int(dice_amount)
    die_sides = int(die_sides)
    if dice_amount <= 0 or die_sides <= 0:
        return

    lang = await i18n.get_user_language(message.author.id)
    name = message.author.display_name
    if dice_amount > 5000000:
        await message.reply(i18n.tr(lang, "misc.too_many_dice"))
        return

    nums, total = await asyncio.to_thread(_roll_many, dice_amount, die_sides, has_advantage, has_disadvantage)

    mode = "_adv" if has_advantage else "_dis" if has_disadvantage else ""
    if dice_amount > 100:
        string = None
    elif dice_amount > 1:
        head = " ".join(f"**{n:,}**," for n in nums[:-1])
        string = i18n.tr(lang, f"misc.roll.many{mode}", name=name, head=head, last=f"{nums[-1]:,}", total=f"{total:,}")
    else:
        string = i18n.tr(lang, f"misc.roll.one{mode}", name=name, num=f"{nums[0]:,}")
    if string is None or len(string) > 500:
        await message.channel.send(i18n.tr(lang, "misc.roll_total", name=name, total=total), allowed_mentions=AllowedMentions.none())
    else:
        await message.channel.send(string, allowed_mentions=AllowedMentions.none())


semantic_cache: dict[str, Any] = {}
retry_cache: dict[tuple, int] = {}
_8ball_type_cache: dict[str, str] = {}

SIMILARITY_THRESHOLD = 0.95


_RATING_PATTERNS = [
    r"^on a scale",
    r"\bon a scale\b",
    r"^rate\s+(how|me|this|that|my|the|whether)\b",
    r"^how\s+(well|much|many|often|good|bad|cool|smart|dumb|fast|slow|strong|weak|funny|hot|pretty|ugly|big|small|tall|short|skilled|attractive|successful|popular|effective|bad|terrible)\b",
    r"^how\b.+\bam\s+i\b",
    r"^how\b.+\b(are|is|were|was)\b.+\b(they|we|he|she|it|you)\b",
    r"\bout of\s+(10|100|\d+)\b",
    r"^(score|rank|evaluate|assess|grade|judge)\b",
    r"^how would you rate\b",
    r"^what.+\b(score|rating|grade|rank|number)\b",
    r"how\s+\w+\s+(?:am|are|is)\s+(?:i|this|that|it|he|she|they)\b"
]


def _get_canonical_text(doc) -> str:
    if not doc.vector_norm:
        return doc.text.lower().strip()
    best_text, best_sim = None, 0.0
    for ct, cd in semantic_cache.items():
        sim = doc.similarity(cd)
        if sim > best_sim:
            best_sim = sim
            best_text = ct
    if best_sim >= SIMILARITY_THRESHOLD:
        return best_text
    clean = doc.text.lower().strip()
    semantic_cache[clean] = doc
    return clean


def _classify_input(doc) -> str:
    text_lower = doc.text.lower().strip()
    first_token = doc[0] if len(doc) > 0 else None
    is_question = (
        text_lower.endswith("?") or
        (first_token and (
            first_token.pos_ in ("AUX", "VERB") or
            first_token.tag_ in ("WDT", "WP", "WP$", "WRB")
        ))
    )

    lemmas = [t.lemma_ for t in doc]
    if any(w in lemmas for w in ("rate", "scale", "score", "rank", "evaluate", "grade")):
        return "rating"

    if not is_question:
        return "statement"

    clean = text_lower.rstrip("?!. ")

    for pat in _RATING_PATTERNS:
        if re.search(pat, clean, re.IGNORECASE):
            return "rating"

    if "rather" in lemmas or (
        "or" in [t.text for t in doc]
        and first_token
        and first_token.pos_ in ("AUX", "VERB")
    ):
        return "would_you_rather"

    if first_token and first_token.tag_ in ("WP", "WRB") and first_token.lemma_ != "whether":
        return "open_ended"

    return "yes" if random.random() > 0.5 else "no"


def _get_deterministic_choice(seed_text: str, options: list) -> str:
    h = int(hashlib.sha256(seed_text.encode()).hexdigest(), 16)
    return options[h % len(options)]


def _parse_wyr(doc, canonical_text: str, lang: str) -> str:
    text = doc.text.lower()
    if " or " in text:
        parts = text.split(" or ", 1)
        opt_a = parts[0].replace("would you rather", "").strip()
        opt_b = parts[1].replace("?", "").strip()
        chosen = _get_deterministic_choice(canonical_text, [opt_a, opt_b])
        return i18n.tr(lang, "misc.8ball.wyr_choice", choice=chosen.capitalize())
    return i18n.tr(lang, "misc.8ball.wyr_neither")


class MiscCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @command(name="roll", description="Roll dice using dice notation")
    @describe(dice="e.g. '2d20+5', '4d6kh3', '2d20dl1', '1d20-a'/'1d20-d' (adv/disadv), '6(4d6dl1)' (roll a group 6 times), '6(4d6dl1-a)' (advantage on each individual roll in the group)")
    @allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def roll_dice_command(self, ctx: Interaction, dice: str):
        lang = await i18n.get_user_language(ctx.user.id)
        try:
            result = roll_dice_expression(dice, lang)
        except DiceParseError as e:
            await ctx.response.send_message("❌ " + i18n.tr(lang, f"misc.dice.error.{e.key}", **e.fmt), ephemeral=True)
            return

        if result["mode"] == "group":
            embed = Embed(title=f"🎲 {dice.strip()}", color=custom_hash(ctx.user.id))
            lines = [
                f"**#{i}:** {r['total']:,}" + ("" if r.get("kept", True) else i18n.sentence_separator(lang) + "~~(" + i18n.tr(lang, "misc.dice.dropped") + ")~~")
                for i, r in enumerate(result["results"], 1)
            ]
            list_text = "\n".join(lines)
            if len(list_text) > 1024:
                list_text = list_text[:1000] + "\n..."
            embed.add_field(name=i18n.tr(lang, "misc.dice.results", count=result["count"]), value=list_text, inline=False)
            sum_label = i18n.tr(lang, "misc.dice.sum_kept" if result.get("group_keep") else "misc.dice.sum")
            embed.add_field(name=sum_label, value=f"**{result['sum']:,}**", inline=False)
            if result.get("adv_mode"):
                embed.add_field(
                    name=i18n.tr(lang, "misc.dice.mode"),
                    value=i18n.tr(lang, "misc.dice.advantage_each" if result["adv_mode"] == "a" else "misc.dice.disadvantage_each"),
                    inline=False)
            embed.set_footer(text=i18n.tr(lang, "misc.dice.rolled_by", name=ctx.user.display_name), icon_url=ctx.user.display_avatar.url)
            await ctx.response.send_message(embed=embed)
            return

        embed = Embed(title=f"🎲 {dice.strip()}", color=custom_hash(ctx.user.id))
        embed.add_field(name=i18n.tr(lang, "misc.dice.result"), value=f"**{result['total']:,}**", inline=False)

        detail_text = "\n".join(result["rolls_detail"])
        if len(detail_text) > 1000:
            detail_text = detail_text[:997] + "..."
        embed.add_field(name=i18n.tr(lang, "misc.dice.breakdown"), value=detail_text, inline=False)

        embed.set_footer(text=i18n.tr(lang, "misc.dice.rolled_by", name=ctx.user.display_name), icon_url=ctx.user.display_avatar.url)
        await ctx.response.send_message(embed=embed)

    @command(name="8ball", description="Query the oracle for answers to your mortal worries")
    @allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def magic_8ball(self, ctx: Interaction, question: str):
        lang = await i18n.get_user_language(ctx.user.id)
        doc = await parse(question)
        if not doc.text.strip():
            await ctx.response.send_message(random.choice(i18n.tr_list(lang, "misc.8ball.pipe_up")))
            return

        canonical_text = _get_canonical_text(doc)
        cache_key = (ctx.user.id, canonical_text)

        start = f"> -# {format_reply(question)}\n"

        if cache_key in retry_cache:
            retry_cache[cache_key] -= 1
            if retry_cache[cache_key] <= 0:
                del retry_cache[cache_key]
            else:
                await ctx.response.send_message(f"{start}🔮 {random.choice(i18n.tr_list(lang, "misc.8ball.non_response"))}")
                return

        if canonical_text not in _8ball_type_cache:
            _8ball_type_cache[canonical_text] = _classify_input(doc)
        q_type = _8ball_type_cache[canonical_text]

        if q_type != "statement" and cache_key not in retry_cache:
            if random.random() < 0.02:
                retry_cache[cache_key] = random.randint(1, 2)
                await ctx.response.send_message(f"{start}🔮 {random.choice(i18n.tr_list(lang, "misc.8ball.non_response"))}")
                return

        if q_type == "statement":
            response = random.choice(i18n.tr_list(lang, "misc.8ball.statement"))
        elif q_type == "rating":
            response = random.choice(i18n.tr_list(lang, "misc.8ball.rating"))
        elif q_type == "would_you_rather":
            response = _parse_wyr(doc, canonical_text, lang)
        elif q_type == "open_ended":
            response = random.choice(i18n.tr_list(lang, "misc.8ball.open_ended"))
        elif q_type == "yes":
            response = random.choice(i18n.tr_list(lang, "misc.8ball.yes"))
        else:
            response = random.choice(i18n.tr_list(lang, "misc.8ball.no"))

        await ctx.response.send_message(f"{start}🔮 {response}")

    @commands.Cog.listener()
    async def on_message(self, message: Message):
        if message.author.id == self.bot.user.id:
            return
        await handle_dice(message)


async def setup(bot: commands.Bot):
    await bot.add_cog(MiscCog(bot))
