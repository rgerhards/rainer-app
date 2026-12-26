from decimal import Decimal
from io import BytesIO

from django.test import SimpleTestCase
from PIL import Image, ImageDraw

from .ocr import read_meter
from .test_ocr import display


def _glare(digits, obscured=None):
    stream = BytesIO()
    with Image.open(BytesIO(display(digits))) as panel:
        draw = ImageDraw.Draw(panel)
        draw.line([(266, 45), (354, 45), (350, 95), (263, 95)], fill=15, width=5)
        # Wash out only the middle zero of the three-digit prefix.
        draw.rectangle((51, 42, 85, 98), fill=255)
        if obscured is not None:
            center, radius = obscured
            draw.rectangle((center - radius, 42, center + radius, 98), fill=255)
        panel.save(stream, "JPEG", quality=90)
    return stream.getvalue()


class GlareTests(SimpleTestCase):
    def test_reflection_on_middle_prefix_zero(self):
        for digits, expected in (("000032178", "32.178"), ("000045289", "45.289")):
            with self.subTest(digits=digits):
                self.assertEqual(read_meter(_glare(digits)), Decimal(expected))

    def test_obscured_integer_or_fractional_digit_is_not_guessed(self):
        for obscured in ((195, 17), (306, 12)):
            with self.subTest(obscured=obscured):
                self.assertIsNone(read_meter(_glare("000045289", obscured)))

    def test_visible_nonzero_prefix_is_not_truncated(self):
        for digits in ("002045289", "100045289"):
            with self.subTest(digits=digits):
                self.assertIsNone(read_meter(_glare(digits)))
