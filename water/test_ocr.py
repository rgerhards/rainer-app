from decimal import Decimal
from io import BytesIO

from django.test import SimpleTestCase
from PIL import Image, ImageDraw

from .ocr import read_meter


def display(digits):
    image = Image.new("L", (380, 140), 180)
    draw = ImageDraw.Draw(image)
    segments = ("abcdef", "bc", "abdeg", "abcdg", "bcfg", "acdfg",
                "acdefg", "abc", "abcdefg", "abcdfg")
    for i, center in enumerate((30, 68, 106, 156, 195, 234, 278, 306, 334)):
        x, y = (9, 17) if i >= 6 else (12, 23)
        positions = [(0, -y), (x, -y//2), (x, y//2), (0, y), (-x, y//2), (-x, -y//2), (0, 0)]
        for letter, (dx, dy) in zip("abcdefg", positions):
            if letter in segments[int(digits[i])]:
                w, h = (x - 2, 2) if not dx else (2, y//2 - 2)
                a, b = center + dx, 70 + dy
                draw.rectangle((a-w, b-h, a+w, b+h), fill=15)
    stream = BytesIO()
    image.save(stream, "JPEG", quality=90)
    return stream.getvalue()


class DisplayTests(SimpleTestCase):
    def test_digits_and_decimal_position(self):
        for digits in ("000123456", "000052789", "000000000", "000037140"):
            with self.subTest(digits=digits):
                self.assertEqual(read_meter(display(digits)), Decimal(digits).scaleb(-3))

    def test_unreadable(self):
        self.assertIsNone(read_meter(b"invalid"))
