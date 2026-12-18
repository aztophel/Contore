from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageChops

from tools.ship_card.card import (
    HEIGHT, TIER_STARTS, WIDTH, card_path, card_seed, ensure_card, load_card, render_base_card, tier_of, write_card
)
from tools.ship_card.cli import main as cli_main


class TierTests(unittest.TestCase):
    def test_tier_boundaries(self):
        for tier, start in enumerate(TIER_STARTS):
            self.assertEqual(tier_of(start), tier)
            if start:
                self.assertEqual(tier_of(start - 1), tier - 1)
        self.assertEqual(tier_of(0), 0)
        self.assertEqual(tier_of(100), 6)

    def test_card_seeds_are_stable_and_distinct(self):
        self.assertEqual(card_seed(42), card_seed(42))
        self.assertEqual(len({card_seed(p) for p in range(101)}), 101)


class CardPathTests(unittest.TestCase):
    def test_paths_are_numbered_pngs(self):
        self.assertEqual(card_path(0, Path("x")), Path("x/0.png"))
        self.assertEqual(card_path(100, Path("x")), Path("x/100.png"))

    def test_out_of_range_percentages_are_rejected(self):
        for bad in (-1, 101, 5.5, "50", None, True):
            with self.assertRaises(ValueError, msg=repr(bad)):
                card_path(bad)


class RenderTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def test_base_card_is_an_opaque_rgb_image_of_the_expected_size(self):
        card = render_base_card(0)
        self.assertEqual((card.mode, card.size), ("RGB", (WIDTH, HEIGHT)))

    def test_rendering_is_deterministic(self):
        self.assertIsNone(ImageChops.difference(render_base_card(0), render_base_card(0)).getbbox())

    def test_the_percentage_changes_the_card(self):
        self.assertIsNotNone(ImageChops.difference(render_base_card(0), render_base_card(1)).getbbox())

    def test_write_card_is_atomic_and_round_trips(self):
        path = write_card(0, self.dir)
        self.assertEqual(path, self.dir / "0.png")
        self.assertEqual([p.name for p in self.dir.iterdir()], ["0.png"])
        self.assertIsNone(ImageChops.difference(Image.open(path).convert("RGB"), render_base_card(0)).getbbox())

    def test_ensure_card_renders_a_missing_card_once_then_reuses_it(self):
        path = ensure_card(0, self.dir)
        stamp = path.stat().st_mtime_ns
        self.assertEqual(ensure_card(0, self.dir), path)
        self.assertEqual(path.stat().st_mtime_ns, stamp)

    def test_load_card_gives_rgba_ready_for_compositing(self):
        card = load_card(0, self.dir)
        self.assertEqual((card.mode, card.size), ("RGBA", (WIDTH, HEIGHT)))

    def test_cli_builds_only_the_missing_cards(self):
        self.assertEqual(cli_main(["0", "--out", str(self.dir), "--jobs", "1"]), 0)
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), ["0.png"])
        stamp = (self.dir / "0.png").stat().st_mtime_ns
        self.assertEqual(cli_main(["0", "--out", str(self.dir)]), 0)
        self.assertEqual((self.dir / "0.png").stat().st_mtime_ns, stamp)


if __name__ == "__main__":
    unittest.main()
