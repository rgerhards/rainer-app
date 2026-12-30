from unittest import TestCase

from PIL import Image, ImageDraw

from .scan_processing import optimize


class DocumentTests(TestCase):
    def test_sloping_sides_and_full_height(self):
        image = Image.new("L", (768, 1020), 145)
        draw = ImageDraw.Draw(image)
        draw.polygon([(240, 0), (530, 0), (510, 1019), (220, 1019)], fill=220)
        for y in range(50, 1000, 40):
            draw.line((254, y, 493, y), fill=25, width=3)
        paper = optimize(image)
        self.assertEqual(paper.height, image.height)
        self.assertTrue(310 <= paper.width < 380)
        self.assertLess(paper.getpixel((paper.width // 2, 50)), 80)

    def test_all_four_edges_keep_margin(self):
        image = Image.new("L", (600, 800), 40)
        ImageDraw.Draw(image).rectangle((130, 110, 469, 689), fill=225)
        result = optimize(image)
        self.assertTrue(340 < result.width < 400)
        self.assertTrue(580 < result.height < 640)

    def test_no_crop_on_ambiguous_background_or_internal_rules(self):
        for background in (40, 211):
            image = Image.new("L", (600, 800), background)
            draw = ImageDraw.Draw(image)
            draw.rectangle((0, 0, 480, 799), fill=220)
            draw.line((122, 0, 122, 799), fill=0, width=2)
            self.assertEqual(optimize(image).size, image.size)

    def test_shadow_lift_keeps_text_dark(self):
        image = Image.new("L", (480, 640), 216)
        draw = ImageDraw.Draw(image)
        draw.rectangle((0, 320, 479, 639), fill=90)
        draw.line((80, 450, 380, 450), fill=15, width=2)
        result = optimize(image)
        self.assertEqual(result.size, image.size)
        self.assertGreater(result.getpixel((220, 400)), 190)
        self.assertLess(result.getpixel((220, 450)), 80)
