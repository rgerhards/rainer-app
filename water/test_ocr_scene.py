from decimal import Decimal
from io import BytesIO

import cv2 as cv
import numpy as np
from django.test import SimpleTestCase
from PIL import Image, ImageDraw

from .ocr import _recognize_full_meter, read_meter
from .test_ocr import display


def _meter_scene(digits):
    # The display takes up little of a full photo and its edges converge.
    scene = Image.new("L", (1800, 1200), 22)
    draw = ImageDraw.Draw(scene)
    draw.ellipse((360, 65, 1440, 1145), fill=130, outline=188, width=12)
    draw.rectangle((658, 652, 1174, 786), fill=70)
    draw.text((718, 712), "iPERL m3", fill=225)
    with Image.open(BytesIO(display(digits))) as panel:
        pixels = np.asarray(panel)
    width, height = 380, 140
    rectangle = np.float32(((0, 0), (width-1, 0), (width-1, height-1), (0, height-1)))
    lcd = np.float32(((745, 469), (1025, 489), (1006, 587), (754, 569)))
    mapping = cv.getPerspectiveTransform(rectangle, lcd)
    brightness = np.linspace(.90, 1.08, width)
    panel = np.uint8(pixels * brightness)
    warped = cv.warpPerspective(panel, mapping, scene.size, flags=cv.INTER_CUBIC)
    result = np.array(scene)
    mask = cv.fillConvexPoly(np.zeros(result.shape, dtype=np.uint8), lcd.astype(np.int32), 255)
    result[mask != 0] = warped[mask != 0]
    return result


class WholeMeterTests(SimpleTestCase):
    def test_perspective_correction_on_full_meter_photo(self):
        scene = _meter_scene("000123456")
        self.assertEqual(_recognize_full_meter(scene), Decimal("123.456"))

        encoded = BytesIO()
        Image.fromarray(scene).save(encoded, "JPEG", quality=90)
        self.assertEqual(read_meter(encoded.getvalue()), Decimal("123.456"))

    def test_empty_rectangular_panel_does_not_infer_a_reading(self):
        scene = np.full((800, 1200), 45, np.uint8)
        scene[340:440, 450:750] = 146
        encoded = BytesIO()
        Image.fromarray(scene).save(encoded, "JPEG", quality=90)
        self.assertIsNone(read_meter(encoded.getvalue()))
