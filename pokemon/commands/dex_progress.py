from __future__ import annotations

import asyncio
from io import BytesIO
from PIL import Image, ImageDraw

from discord import Embed, File, Interaction, User, app_commands
from discord.utils import MISSING


from cogs.achievements import calculate_total_points
from core import i18n
from core.imaging import draw_text, fetch_image_bytes, get_font, gradient_ring, gradient_rounded_border
from core.views import SimplePageView

from pokemon.commands import repository
from pokemon.commands.display import species_emoji
from pokemon.commands.groups import profile_group, top_level_command
from pokemon.commands.milestones import milestone_display_lines
from pokemon.dex.pokedex_builder import NATIONAL_DEX_MAX
from pokemon.dex.species import get_default_repository as get_species_repo
from pokemon.dex.sprites import sprite_url


def _build_pokedex_embeds(target_name: str, seen: set[int], lang: str = i18n.DEFAULT_LANGUAGE) -> list[Embed]:
    PAGE_SIZE = 21
    species_repo = get_species_repo()
    all_species = sorted(species_repo.all(), key=lambda s: s.id)
    pages = [all_species[i:i + PAGE_SIZE] for i in range(0, len(all_species), PAGE_SIZE)] or [[]]

    embeds = []
    for n, page in enumerate(pages):
        embed = Embed(color=0x2C2F33)
        if n == 0:
            embed.title = i18n.tr(lang, "pokemon.dex_progress.title", target_name=target_name)
            embed.description = (
                i18n.tr(lang, "pokemon.dex_progress.summary", seen=len(seen), total=len(all_species)) + "\n" + "\n".join(milestone_display_lines(seen)) + "\n\u200b")
        for sp in page:
            owned = sp.id in seen
            status = i18n.tr(lang, "pokemon.dex_progress.caught") if owned else i18n.tr(lang, "pokemon.dex_progress.not_caught")
            embed.add_field(name=f"{species_emoji(sp.id)} {sp.name} `#{sp.id}`", value=status, inline=True)
        start = n * PAGE_SIZE + 1
        end = min((n + 1) * PAGE_SIZE, len(all_species))
        embed.set_footer(text=i18n.tr(lang, "pokemon.dex_progress.showing", start=start, end=end, total=len(all_species)))
        embeds.append(embed)
    return embeds


@top_level_command(name="pokedex", description="View your Pokédex, including completion milestones")
async def pokedex(ctx: Interaction, user: User = None):
    target = user or ctx.user
    seen = await repository.get_pokedex_seen(target.id)
    embeds = _build_pokedex_embeds(target.display_name, seen, await i18n.get_user_language(ctx.user.id))
    await ctx.response.send_message(
        embed=embeds[0],
        view=SimplePageView(embeds, ctx.user.id) if len(embeds) > 1 else MISSING,
        ephemeral=user is None
    )


async def _generate_trainer_card(user: User, stats: dict, lang: str = i18n.DEFAULT_LANGUAGE) -> File:
    avatar_bytes = await fetch_image_bytes(str(user.display_avatar.with_size(256).url), timeout=5)
    team_sprite_bytes = await asyncio.gather(*(
        fetch_image_bytes(sprite_url(p["species_id"], bool(p["shiny"]), female=p.get("gender") == "female"), timeout=4)
        for p in stats["team"][:6]
    ))
    return await asyncio.to_thread(_render_trainer_card_sync, user.display_name, stats, avatar_bytes, team_sprite_bytes, lang)


def _render_trainer_card_sync(display_name: str, stats: dict, avatar_bytes: bytes | None,
                              team_sprite_bytes: list[bytes | None], lang: str = i18n.DEFAULT_LANGUAGE) -> File:
    W, H = 900, 500
    img = Image.new("RGBA", (W, H), (22, 23, 26, 255))
    accent = [(52, 152, 219), (231, 76, 60)]
    draw = ImageDraw.Draw(img, "RGBA")
    draw.rounded_rectangle([20, 20, W - 20, H - 20], radius=18, fill=(30, 31, 34, 230))
    gradient_rounded_border(img, 20, 20, W - 20, H - 20, accent, radius=18, width=2, alpha=220)

    f_title, f_head, f_body = get_font("bold", 30), get_font("bold", 18), get_font("reg", 15)

    AV = 110
    ax, ay = 45, 45
    if avatar_bytes:
        try:
            av = Image.open(BytesIO(avatar_bytes)).convert("RGBA").resize((AV, AV))
            mask = Image.new("L", (AV, AV), 0)
            ImageDraw.Draw(mask).ellipse([0, 0, AV, AV], fill=255)
            av.putalpha(mask)
            img.paste(av, (ax, ay), av)
        except Exception:
            draw.ellipse([ax, ay, ax + AV, ay + AV], fill=(43, 45, 49, 255))
    else:
        draw.ellipse([ax, ay, ax + AV, ay + AV], fill=(43, 45, 49, 255))
    gradient_ring(img, ax + AV // 2, ay + AV // 2, AV // 2 + 5, 4, accent)

    tx = ax + AV + 30
    draw_text(img, (tx, 50), display_name, f_title, (255, 255, 255), draw)
    draw_text(img, (tx, 90), i18n.tr(lang, "pokemon.dex_progress.trainer_since", joined=stats['joined']), f_body, (170, 170, 178), draw)

    stat_lines = [
        (i18n.tr(lang, "pokemon.dex_progress.pokedex"), f"{stats['dex_count']:,}/{stats['dex_total']:,} ({stats['dex_pct']:.1f}%)"),
        (i18n.tr(lang, "pokemon.dex_progress.owned"), f"{stats['owned']:,}"),
        (i18n.tr(lang, "pokemon.dex_progress.shinies"), f"{stats['shinies']:,}"),
        (i18n.tr(lang, "pokemon.dex_progress.money"), f"₽{stats['money']:,}"),
        (i18n.tr(lang, "pokemon.dex_progress.duel_record"), f"{stats['wins']:,}W — {stats['losses']:,}L ({stats['winrate']:.0f}%)"),
        (i18n.tr(lang, "pokemon.dex_progress.achievements"), i18n.tr(lang, "pokemon.dex_progress.points", points=stats['ach_points'])),
    ]
    col_x = [45, 470]
    for i, (label, value) in enumerate(stat_lines):
        cx, cy = col_x[i % 2], 190 + (i // 2) * 70
        draw_text(img, (cx, cy), label.upper(), f_body, (140, 148, 158), draw)
        draw_text(img, (cx, cy + 20), value, f_head, (230, 233, 239), draw)

    if stats["team"]:
        draw_text(img, (45, 400), i18n.tr(lang, "pokemon.dex_progress.active_team"), f_body, (140, 148, 158), draw)
        tsize = 60
        for i, sp_bytes in enumerate(team_sprite_bytes):
            if not sp_bytes:
                continue
            try:
                sprite = Image.open(BytesIO(sp_bytes)).convert("RGBA").resize((tsize, tsize))
                img.alpha_composite(sprite, (45 + i * (tsize + 10), 420))
            except Exception:
                pass

    buf = BytesIO()
    img.convert("RGB").save(buf, "PNG")
    buf.seek(0)
    return File(buf, filename="trainercard.png")


@profile_group.command(name="trainer", description="View your (or someone else's) trainer card")
async def pokemon_trainer_card(ctx: Interaction, user: User = None):
    lang = await i18n.get_user_language(ctx.user.id)
    target = user or ctx.user
    await ctx.response.defer()

    dex = await repository.get_pokedex_seen(target.id)
    owned = await repository.get_user_pokemon(target.id)
    money = await repository.get_pokedollars(target.id)
    wins, losses = await repository.get_duel_record(target.id)
    team_ids = await repository.get_team_slots(target.id)
    team = [p for pid in team_ids if (p := await repository.get_pokemon(pid))]
    ach_points = await _achievement_points(ctx.guild_id, target.id) if ctx.guild_id else 0
    member = ctx.guild.get_member(target.id) if ctx.guild else None
    total_species = len(get_species_repo().all()) or NATIONAL_DEX_MAX

    stats = {
        "dex_count": len(dex), "dex_total": total_species,
        "dex_pct": (len(dex) / max(1, total_species)) * 100,
        "owned": len(owned), "shinies": sum(1 for p in owned if p["shiny"]), "money": money,
        "wins": wins, "losses": losses, "winrate": (wins / max(1, wins + losses)) * 100,
        "ach_points": ach_points, "team": team,
        "joined": member.joined_at.strftime("%b %Y") if member and member.joined_at else "—"
    }
    try:
        await ctx.followup.send(file=await _generate_trainer_card(target, stats, lang))
    except Exception as e:
        print(f"[TrainerCard] {e}")
        await ctx.followup.send(i18n.tr(lang, "pokemon.dex_progress.card_failed"))


async def _achievement_points(guild_id: int, user_id: int) -> int:
    return await calculate_total_points(guild_id, user_id)


async def setup(bot) -> None:
    pass
