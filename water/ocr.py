"""Read a horizontal iPERL LCD with six large and three small seven-segment digits."""
from decimal import Decimal
from io import BytesIO
from math import hypot

from PIL import Image, ImageOps

# Top, upper right, lower right, bottom, lower left, upper left, middle.
PATTERNS = ("1111110", "0110000", "1101101", "1111001", "0110011",
            "1011011", "1011111", "1110000", "1111111", "1111011")


def _decode(strip):
    import numpy as np

    # Coordinates in units of the rectified display (large digit height 54).
    digits = []
    for i, center in enumerate((30, 68, 106, 156, 195, 234, 278, 306, 334)):
        small = i >= 6
        x, y = (9, 17) if small else (12, 23)
        regions = [(0, -y), (x, -y/2), (x, y/2), (0, y),
                   (-x, y/2), (-x, -y/2), (0, 0)]
        candidates = []
        for dx in range(-6, 7, 2):
            for dy in range(-6, 7, 2):
                samples = []
                for u, v in regions:
                    col, row = center + dx + u - round(v * .06), 42 + dy + round(v)
                    w, h = (3, 1) if not u else (1, 3)
                    samples.append(strip[row-h:row+h+1, col-w:col+w+1].mean() / 255)
                candidates.append((samples, (abs(dx) + abs(dy)) * .04))
        samples, penalties = map(np.array, zip(*candidates))
        patterns = np.array([list(pattern) for pattern in PATTERNS], dtype=float)
        costs = np.abs(samples[:, None, :] - patterns).sum(axis=2) + penalties[:, None]
        scores = costs.min(axis=0)
        best, second = scores.argsort()[:2]
        if scores[best] > 1.25 or scores[second] - scores[best] < .1:
            return None
        digits.append(str(best))
    if digits[:3] != ["0"] * 3:
        return None
    return Decimal("".join(digits)).scaleb(-3)


def _recognize(gray):
    import cv2 as cv
    import numpy as np

    answers = set()
    attempts = 0
    for height in (24, 36, 54, 80, 120, 180, 270):
        if height * 5 > gray.shape[1]:
            break
        mask = cv.adaptiveThreshold(gray, 255, cv.ADAPTIVE_THRESH_GAUSSIAN_C,
                                    cv.THRESH_BINARY_INV, int(height * .72) | 1, 12)
        k = round(height * .13) | 1
        closed = cv.morphologyEx(mask, cv.MORPH_CLOSE, np.ones((k, k), np.uint8))
        # The holes of the leading zeroes establish scale, rotation and origin.
        boxes = cv.connectedComponentsWithStats(255 - closed)[2][1:]
        holes = [(x + w/2, y + h/2, h) for x, y, w, h, area in boxes
                 if .57 * height < h < height and .30 * h < w < .78 * h and area > .55 * w * h]
        if len(holes) > 60:
            continue
        for x, y, h in holes:
            for right, bottom, other in holes:
                dx, dy = right - x, bottom - y
                if not (.82*h < dx < 1.07*h and abs(dy) < dx*.18 and abs(h-other) < h*.18):
                    continue
                if not any(hypot(a-x+dx, b-y+dy) < .16*h for a, b, _ in holes):
                    continue
                # Centre of the second zero maps to (68,42).
                left, top, _ = min(holes, key=lambda p: hypot(p[0]-x+dx, p[1]-y+dy))
                dx, dy = (right-left)/2, (bottom-top)/2
                matrix = np.array([[dx, -dy, 0], [dy, dx, 0]], dtype=float) / 38
                matrix[:, 2] = [x, y] - matrix[:, :2] @ [68, 42]
                strip = cv.warpAffine(mask, matrix, (356, 84), flags=cv.INTER_LINEAR | cv.WARP_INVERSE_MAP)
                attempts += 1
                if attempts > 16:
                    return None
                result = _decode(strip)
                if result is not None:
                    answers.add(result)
    return answers.pop() if len(answers) == 1 else None


def read_meter(data):
    import numpy as np

    try:
        with Image.open(BytesIO(data), formats=["JPEG"]) as image:
            if image.width * image.height > 16_000_000:
                return None
            image = ImageOps.exif_transpose(image).convert("L")
            image.thumbnail((1600, 1600))
            return _recognize(np.asarray(image))
    except (OSError, ValueError, Image.DecompressionBombError):
        return None
