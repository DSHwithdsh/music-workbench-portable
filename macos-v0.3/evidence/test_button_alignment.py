"""A native button with contrasting outer edges, independent of AppKit and Tk."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from mac_button_alignment import glyph_alignment


class ButtonImage:
    def __init__(self, scale, title_left):
        self.scale = scale
        self.title_left = title_left

    def width(self):
        return 120 * self.scale

    def height(self):
        return 32 * self.scale

    def get(self, x, y):
        x, y = x // self.scale, y // self.scale
        outside = x < 7 or x >= 113 or y < 5 or y >= 27
        glyph = 10 <= y < 22 and (19 <= x < 31 or self.title_left <= x < 42 or 96 <= x < 101)
        return (255, 255, 255) if outside or glyph else (185, 0, 20)


class ButtonAlignmentTests(unittest.TestCase):
    def measure(self, scale, title_left):
        image = ButtonImage(scale, title_left)
        return glyph_alignment(image, (0, 0, image.width(), image.height()), scale=scale,
                               label="开始", symbol="arrow", primary=True, button_class="NSButton")

    def test_bezel_is_not_part_of_the_symbol(self):
        for scale in (1, 2):
            with self.subTest(scale=scale):
                measurement = self.measure(scale, 36)
                self.assertEqual(measurement["icon_text_gap_pt"], 5)
                self.assertEqual(measurement["margins_ltrb_pt"], [19, 10, 19, 10])

    def test_red_bezel_crossing_a_bin_edge_does_not_split_the_body(self):
        class GradientButton(ButtonImage):
            def get(self, x, y):
                if super().get(x, y) == (255, 255, 255):
                    return (255, 255, 255)
                if y // self.scale == 15:
                    if 45 <= x // self.scale < 62:
                        return (255, 255, 255)
                    return (191 + x % 2, 38, 55)
                return (190, 38, 55)
        for scale in (1, 2):
            image = GradientButton(scale, 36)
            result = glyph_alignment(image, (0, 0, image.width(), image.height()), scale=scale,
                                     label="开始", symbol="arrow", primary=True, button_class="NSButton")
            self.assertEqual(result["icon_text_gap_pt"], 5)
            self.assertEqual(result["margins_ltrb_pt"], [19, 10, 19, 10])

    def test_overlapping_symbol_and_title_still_fail(self):
        with self.assertRaises(AssertionError):
            self.measure(1, 30)
