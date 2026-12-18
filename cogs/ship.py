from __future__ import annotations

import logging
import asyncio
import colorsys
import hashlib
import random
from io import BytesIO

from PIL import Image, ImageChops, ImageDraw, ImageFilter

from discord import AllowedMentions, Embed, File, Interaction, User, app_commands
from discord.app_commands import allowed_contexts, describe
from discord.ext import commands
from discord.utils import escape_markdown

from core import i18n
from core.avatars import avatar_bytes
from core.imaging import get_font
from core.ship_names import ship_name
from tools.ship_card.card import HEIGHT, WIDTH, load_card, rainbow, tier_of
from tools.ship_card.heart import GOLD

log = logging.getLogger(__name__)


_MAGIC = 549114

_HEARTS = ("💔", "🩶", "🩷", "💗", "💘", "💞", "💖")
_COLORS = (0x5A6285, 0xA85C88, 0xE2427A, 0xE0245E, 0xFF4D94, 0xFF5C9E, 0xFFC65C)
_VERDICTS = ("disaster", "unlikely", "maybe", "promising", "great", "destined", "perfect")

AVATAR = 196


def _avatar(raw: bytes | None, label: str, seed: int) -> Image.Image:
    im = None
    if raw:
        try:
            im = Image.open(BytesIO(raw))
            im.seek(0)
            im = im.convert("RGBA")
        except Exception:
            im = None

    if im is None:
        r, g, b = (int(c * 255) for c in colorsys.hsv_to_rgb((seed % 360) / 360, 0.45, 0.62))
        im = Image.new("RGBA", (256, 256), (r, g, b, 255))
        ImageDraw.Draw(im).text((128, 128), (label.strip()[:1] or "?").upper(), fill=(255, 255, 255, 235), font=get_font("bold", 130), anchor="mm")

    side = min(im.size)
    im = im.crop(((im.width - side) // 2, (im.height - side) // 2, (im.width + side) // 2, (im.height + side) // 2))
    return im.resize((AVATAR, AVATAR), Image.LANCZOS)


def _place_avatar(card: Image.Image, avatar: Image.Image, cx: int, cy: int, tier: int, shift: float) -> None:
    ring = 9
    size = AVATAR + ring * 2
    glow_alpha = (0, 0, 40, 70, 100, 150, 190)[tier]
    if glow_alpha:
        glow = Image.new("RGBA", card.size, (0, 0, 0, 0))
        tint = (255, 255, 255) if tier < 4 else GOLD
        ImageDraw.Draw(glow).ellipse([cx - size // 2 - 3, cy - size // 2 - 3, cx + size // 2 + 3, cy + size // 2 + 3], fill=tint + (glow_alpha,))
        card.alpha_composite(glow.filter(ImageFilter.GaussianBlur(16)))

    disc = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    if tier == 6:
        disc.paste(rainbow(size, size, shift), (0, 0))
    else:
        disc.paste(Image.new("RGBA", (size, size), (150, 158, 178, 255) if tier == 0 else (GOLD + (255,) if tier >= 5 else (255, 255, 255, 255))))

    outer = Image.new("L", (size * 3, size * 3), 0)
    ImageDraw.Draw(outer).ellipse([0, 0, size * 3 - 1, size * 3 - 1], fill=255)
    disc.putalpha(outer.resize((size, size), Image.LANCZOS))
    inner = Image.new("L", (size * 3, size * 3), 0)
    ImageDraw.Draw(inner).ellipse([ring * 3, ring * 3, (size - ring) * 3 - 1, (size - ring) * 3 - 1], fill=255)
    face = avatar.copy()
    face.putalpha(ImageChops.multiply(avatar.getchannel("A"), inner.resize((size, size), Image.LANCZOS).crop((ring, ring, ring + AVATAR, ring + AVATAR))))
    disc.alpha_composite(face, (ring, ring))
    card.alpha_composite(disc, (cx - size // 2, cy - size // 2))


def render_card(percent: int, seed: int, avatar_left: bytes | None = None, avatar_right: bytes | None = None, labels: tuple[str, str] = ("?", "?")) -> bytes:
    """Lay the two avatars over the pregenerated card for ``percent`` (see ``tools/ship_card``)."""
    tier = tier_of(percent)
    card = load_card(percent)
    cy = HEIGHT // 2
    _place_avatar(card, _avatar(avatar_left, labels[0], seed), 188, cy, tier, 0.0)
    _place_avatar(card, _avatar(avatar_right, labels[1], seed >> 8), WIDTH - 188, cy, tier, 0.5)

    buf = BytesIO()
    card.convert("RGB").save(buf, "PNG", optimize=False, compress_level=4)
    return buf.getvalue()


def _score(magic: int, a: int, b: int) -> int:
    low, high = sorted((a, b))
    digest = hashlib.sha256(f"contore/ship/{magic}:{low}:{high}".encode()).digest()
    return int.from_bytes(digest[:8], "big") % 101


def compatibility(a: int, b: int) -> int:
    return 100 if a == b else _score(_MAGIC, a, b)



def scene_seed(a: int, b: int) -> int:
    low, high = sorted((a, b))
    return int.from_bytes(hashlib.sha256(f"contore/ship/scene:{low}:{high}".encode()).digest()[:8], "big")


async def _fetch_avatar(user: User) -> bytes | None:
    return await avatar_bytes(user.display_avatar, 256)


def _sources(user: User) -> list[str | None]:
    return [user.display_name, user.global_name, user.name]


class ShipCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @app_commands.command(name="ship", description="See how well two people go together, and what their ship name would be")
    @allowed_contexts(guilds=True, dms=True, private_channels=True)
    @describe(
        user="Who to ship you with, or the first half of the pair if you name someone else too",
        other="The second half of the pair (leave out to ship the first person with yourself)"
    )
    async def ship(self, ctx: Interaction, user: User, other: User = None):
        first, second = (user, other) if other else (ctx.user, user)
        lang = await i18n.get_user_language(ctx.user.id)
        await ctx.response.defer()

        same = first.id == second.id
        percent = compatibility(first.id, second.id)
        level = tier_of(percent)
        name = ship_name(_sources(first), _sources(second), seeds=(first.id, second.id))
        heart = _HEARTS[level]

        verdicts = i18n.tr_list(lang, "ship.verdicts.self" if same else f"ship.verdicts.{_VERDICTS[level]}")
        embed = Embed(description=f"**{random.choice(verdicts)}**", color=_COLORS[level])
        content = "\n".join((
            i18n.tr(lang, "ship.name_line", heart=heart, name=escape_markdown(name)),
            i18n.tr(lang, "ship.percent_line", heart=heart, percent=percent)
        ))

        file = None
        try:
            avatars = await asyncio.gather(_fetch_avatar(first), _fetch_avatar(second))
            image = await asyncio.to_thread(
                render_card, percent, scene_seed(first.id, second.id), avatars[0], avatars[1],
                (first.display_name, second.display_name)
            )
            file = File(BytesIO(image), filename="ship.png")
            embed.set_image(url="attachment://ship.png")
        except Exception:
            log.exception("Ship card failed to render")
            embed.set_footer(text=i18n.tr(lang, "ship.failed"))

        kwargs = { "file": file } if file else {}
        await ctx.followup.send(content, embed=embed, allowed_mentions=AllowedMentions.none(), **kwargs)


async def setup(bot: commands.Bot):
    await bot.add_cog(ShipCog(bot))
