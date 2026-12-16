from __future__ import annotations

import asyncio
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace

import discord
from PIL import Image

from core.emoji import emoji_server_guild_ids
from tools.emoji_sync import discord_ops, images, rewrite
from tools.emoji_sync.bamq import BamqSprites
from tools.emoji_sync.detect import detect, find_literals
from tools.emoji_sync.plan import APP, Target, make_plan
from tools.emoji_sync.pokesprite import Pokesprite
from tools.emoji_sync.spec import EmojiSpec, Missing, Source


def png(size, color=(255, 0, 0, 255)) -> bytes:
    buf = BytesIO()
    Image.new("RGBA", size, color).save(buf, "PNG")
    return buf.getvalue()


class ImageTests(unittest.TestCase):
    def test_pixel_art_sizes(self):
        for size in [(32, 32), (68, 56), (40, 30), (128, 128), (200, 100)]:
            out = Image.open(BytesIO(images.pixel_art_to_emoji(png(size))))
            self.assertEqual(out.size, (128, 128), size)

    def test_32px_is_exact_4x_nearest(self):
        src = Image.new("RGBA", (32, 32), (0, 0, 0, 0))
        src.putpixel((0, 0), (255, 0, 0, 255))
        buf = BytesIO(); src.save(buf, "PNG")
        out = Image.open(BytesIO(images.pixel_art_to_emoji(buf.getvalue())))
        self.assertEqual(out.getpixel((3, 3)), (255, 0, 0, 255))
        self.assertEqual(out.getpixel((4, 4))[3], 0)

    def test_crop_fills_frame(self):
        src = Image.new("RGBA", (68, 56), (0, 0, 0, 0))
        src.paste((0, 255, 0, 255), (30, 20, 38, 28))
        buf = BytesIO(); src.save(buf, "PNG")
        out = Image.open(BytesIO(images.pixel_art_to_emoji(buf.getvalue(), crop=True)))
        self.assertEqual(out.getbbox(), (0, 0, 128, 128))

    def test_disk_passthrough_and_shrink(self):
        small = png((64, 64))
        self.assertEqual(images.disk_to_emoji(small), (small, False))
        data, animated = images.disk_to_emoji(png((300, 150)))
        self.assertEqual(Image.open(BytesIO(data)).size, (128, 64))
        with self.assertRaises(images.ImageError):
            images.disk_to_emoji(b"not an image")


class MegaDetectionTests(unittest.TestCase):
    def test_megas_and_named_stones_are_detected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "data").mkdir()
            (root / "data" / "pokedex.json").write_text(
                '[{"id": 3, "name": "Venusaur", "forms": [], "mega_forms": [{"slug": "venusaur-mega"}]}]', encoding="utf-8")
            (root / "items.py").write_text(
                'STONES = {"Delphoxite": {"emoji": "x", "emoji_name": "delphoxite", "price": 1}}\n', encoding="utf-8")
            det = detect(root)
        self.assertEqual(det.specs["venusaur_mega"].group, "mega")
        self.assertEqual(det.specs["s_venusaur_mega"].group, "shiny_mega")
        self.assertEqual(det.specs["venusaur_mega"].pokemon.form_slug, "venusaur-mega")
        self.assertEqual(det.specs["delphoxite"].group, "literal")


class Gen9Tests(unittest.TestCase):
    def test_lookup(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            for sub in ("regular", "shiny", "regular/female", "shiny/female"):
                (root / "pokemon" / sub).mkdir(parents=True)
            for rel in ("regular/sprigatito", "shiny/sprigatito", "regular/ogerpon-teal-mask", "regular/wo-chien", "regular/female/oinkologne", "regular/oinkologne"):
                (root / "pokemon" / f"{rel}.png").write_bytes(png((68, 56)))

            b = BamqSprites(root)
            self.assertEqual(b.pokemon("Sprigatito", None, True).name, "sprigatito.png")
            self.assertEqual(b.pokemon("Wo-Chien", None, False).name, "wo-chien.png")
            self.assertEqual(b.pokemon("Ogerpon", None, False).name, "ogerpon-teal-mask.png")
            self.assertEqual(b.pokemon("Oinkologne", "oinkologne-female", False).parent.name, "female")
            self.assertIsNone(b.pokemon("Sprigatito", "sprigatito-nope", False))
            self.assertIsNone(b.pokemon("Ogerpon", None, True))


class PokespriteItemTests(unittest.TestCase):
    def test_z_crystals_resolve_to_the_bag_sprite(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "pokemon-gen8" / "regular").mkdir(parents=True)
            (root / "pokemon-gen8" / "shiny").mkdir(parents=True)
            (root / "data").mkdir()
            (root / "data" / "pokemon.json").write_text("{}", encoding="utf-8")
            for rel in ("z-crystals/normalium-z--bag", "z-crystals/normalium-z--held", "key-item/dynamax-band", "key-item/z-power-ring"):
                path = root / "items-outline" / f"{rel}.png"
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(png((32, 32)))

            sprites = Pokesprite(root)
            self.assertEqual(sprites.named("normalium_z").name, "normalium-z--bag.png")
            self.assertEqual(sprites.named("dynamax_band").name, "dynamax-band.png")
            self.assertEqual(sprites.named("z_power_ring").name, "z-power-ring.png")
            self.assertIsNone(sprites.named("normalium_z_held"))
            self.assertIsNone(sprites.named("firium_z"))


class PlanTests(unittest.TestCase):
    def specs(self, n):
        return [EmojiSpec(f"mon{i:02d}", "species", order=i) for i in range(n)]

    def test_skips_present_missing_and_fills_app_before_servers(self):
        specs = self.specs(6)
        res = { "mon03": Missing("no file"), "mon04": Missing("fallback", optional=True) }
        plan = make_plan(specs, lambda s: res.get(s.name, Source("disk", "x")), { "mon00" }, [Target(APP, 2), Target(111, 2, label="g")])

        self.assertEqual([s.name for s in plan.present], ["mon00"])
        self.assertEqual([(s.name, t.key) for s, _, t in plan.uploads], [("mon01", APP), ("mon02", APP), ("mon05", 111)])
        self.assertEqual([s.name for s, _ in plan.unavailable], ["mon03"])
        self.assertEqual([s.name for s, _ in plan.optional], ["mon04"])
        self.assertEqual(make_plan(self.specs(120), lambda s: Source("d", "x"), set(), [Target(APP, 20)]).servers_needed(), 2)

    def test_animated_uses_separate_server_pool(self):
        spec = EmojiSpec("spin", "literal", animated=True)
        plan = make_plan([spec], lambda s: Source("d", "x"), set(), [Target(5, 50, 0)])
        self.assertEqual(len(plan.overflow), 1)


class FakeEmoji:
    def __init__(self, name, id_, animated=False):
        self.name, self.id, self.animated = name, id_, animated


class FakeGuild:
    emoji_limit = 50

    def __init__(self, id_, full_at=None, limited=None):
        self.id, self.name, self.emojis, self.full_at, self.limited = id_, f"g{id_}", [], full_at, limited

    async def create_custom_emoji(self, *, name, image, reason=None):
        if self.limited is not None:
            raise discord.RateLimited(self.limited)
        if self.full_at is not None and len(self.emojis) >= self.full_at:
            raise discord.HTTPException(SimpleNamespace(status=400, reason="x"), { "code": 30008, "message": "max" })
        e = FakeEmoji(name, 1000 + len(self.emojis))
        self.emojis.append(e)
        return e


class FakeClient:
    def __init__(self, app_cap):
        self.app, self.cap = [], app_cap

    async def create_application_emoji(self, *, name, image):
        if len(self.app) >= self.cap:
            raise discord.HTTPException(SimpleNamespace(status=400, reason="x"), { "code": 30008, "message": "Maximum number of emojis reached" })
        e = FakeEmoji(name, 1 + len(self.app))
        self.app.append(e)
        return e


class UploadTests(unittest.TestCase):
    def test_retargets_when_discord_says_full(self):
        client, guild = FakeClient(app_cap=2), FakeGuild(7, full_at=1)
        inv = discord_ops.Inventory([], [discord_ops.ServerInfo(guild, 0, 0)], [])
        specs = [EmojiSpec(f"m{i}", "species") for i in range(5)]

        plan = make_plan(specs, lambda s: Source("d", "x"), set(), inv.targets())
        res = asyncio.run(discord_ops.upload(client, inv, plan, lambda s: (b"x", False), log=lambda m: None))

        self.assertEqual(len(client.app), 2)
        self.assertEqual(len(guild.emojis), 1)
        self.assertEqual(len(res.uploaded), 3)
        self.assertEqual(res.stranded, ["m3", "m4"])

    def test_rate_limited_server_is_skipped_for_another(self):
        client, slow, fast = FakeClient(app_cap=0), FakeGuild(7, limited=1800.0), FakeGuild(8)
        inv = discord_ops.Inventory([], [discord_ops.ServerInfo(slow, 0, 0), discord_ops.ServerInfo(fast, 0, 0)], [])
        specs = [EmojiSpec(f"m{i}", "species") for i in range(3)]

        plan = make_plan(specs, lambda s: Source("d", "x"), set(), inv.targets())
        res = asyncio.run(discord_ops.upload(client, inv, plan, lambda s: (b"x", False), log=lambda m: None))

        self.assertEqual([n for n, *_ in res.uploaded], ["m0", "m1", "m2"])
        self.assertEqual((len(slow.emojis), len(fast.emojis)), (0, 3))
        self.assertEqual((res.stranded, res.retry_in), ([], None))

    def test_stops_and_reports_the_wait_when_every_server_is_rate_limited(self):
        client = FakeClient(app_cap=0)
        guilds = [FakeGuild(7, limited=1800.0), FakeGuild(8, limited=600.0)]
        inv = discord_ops.Inventory([], [discord_ops.ServerInfo(g, 0, 0) for g in guilds], [])
        specs = [EmojiSpec(f"m{i}", "species") for i in range(3)]

        plan = make_plan(specs, lambda s: Source("d", "x"), set(), inv.targets())
        res = asyncio.run(discord_ops.upload(client, inv, plan, lambda s: (b"x", False), log=lambda m: None))

        self.assertEqual(res.uploaded, [])
        self.assertEqual(res.stranded, ["m0", "m1", "m2"])
        self.assertAlmostEqual(res.retry_in, 600.0, delta=5)
        self.assertEqual([discord_ops.fmt_wait(s) for s in (45, 600, 3 * 3600 + 20 * 60)], ["45s", "10 min", "3h 20m"])

    def test_bad_image_is_skipped_not_fatal(self):
        client = FakeClient(app_cap=10)
        inv = discord_ops.Inventory([], [], [])
        specs = [EmojiSpec("bad", "literal"), EmojiSpec("good", "literal")]
        plan = make_plan(specs, lambda s: Source("d", s.name), set(), inv.targets())

        def load(src):
            if src.detail == "bad":
                raise images.ImageError("boom")
            return b"x", False
        res = asyncio.run(discord_ops.upload(client, inv, plan, load, log=lambda m: None))
        self.assertEqual([n for n, *_ in res.uploaded], ["good"])
        self.assertEqual(res.failed[0][0], "bad")


class InventoryTests(unittest.TestCase):
    def test_client_sees_emojis_of_fetched_guilds(self):
        client = discord_ops.make_client()
        guild = discord.Guild(state=client._connection, data={
            "id": "123456789012345678", "name": "Contore Emojis 1", "premium_tier": 0,
            "roles": [], "channels": [], "members": [],
            "emojis": [{
                "id": "111111111111111111",
                "name": "pikachu", "animated": False,
                "roles": [], "require_colons": True,
                "managed": False, "available": True
            }]
        })
        self.assertEqual([e.name for e in guild.emojis], ["pikachu"])

        inv = discord_ops.Inventory([], [discord_ops.ServerInfo(guild, 1, 0)], [])
        self.assertEqual(set(inv.by_name()), { "pikachu" })
        plan = make_plan([EmojiSpec("pikachu", "species")], lambda s: Source("d", "x"), set(inv.by_name()), inv.targets())
        self.assertEqual([s.name for s in plan.present], ["pikachu"])
        self.assertEqual(plan.uploads, [])


class RewriteTests(unittest.TestCase):
    SRC = '''from discord import PartialEmoji
A = "<:poke_ball:111111111111111111>"
B = { "potion": PartialEmoji(name="potion", id=222222222222222222), "é": "ü" }
EMOJI_IDS = { "wheel": 333333333333333333, "save": 444444444444444444 }
'''

    def test_finds_and_rewrites_all_three_forms(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            f = root / "m.py"
            f.write_bytes(self.SRC.replace("\n", "\r\n").encode())
            
            found = { l.name: l.id for l in find_literals(f) }
            self.assertEqual(found, { "poke_ball": 111111111111111111, "potion": 222222222222222222, "wheel": 333333333333333333, "save": 444444444444444444 })
            manifest = { "poke_ball": { "id": 9 }, "potion": { "id": 8 }, "wheel": { "id": 7 }}
            edits, unknown = rewrite.plan_edits(root, manifest)
            self.assertEqual(unknown, { "save" })
            rewrite.apply_edits(edits)
            
            out = f.read_bytes().decode()
            self.assertIn("<:poke_ball:9>", out)
            self.assertIn("id=8)", out)
            self.assertIn('"wheel": 7', out)
            self.assertIn("444444444444444444", out); self.assertIn("\r\n", out)
            self.assertEqual(rewrite.plan_edits(root, manifest)[0], [])


if __name__ == "__main__":
    unittest.main()
