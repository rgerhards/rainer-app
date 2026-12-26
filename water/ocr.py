"""Read a horizontal iPERL LCD with six large and three small seven-segment digits."""
from decimal import Decimal
from io import BytesIO
from math import hypot

from PIL import Image, ImageOps

# Top, upper right, lower right, bottom, lower left, upper left, middle.
PATTERNS = ("1111110", "0110000", "1101101", "1111001", "0110011",
            "1011011", "1011111", "1110000", "1111111", "1111011")


def _decode(strip, framed=False):
    import numpy as np

    # Coordinates in units of the rectified display (large digit height 54).
    digits = []
    for i, center in enumerate((30, 68, 106, 156, 195, 234, 278, 306, 334)):
        if framed and i < 3:
            continue
        small = i >= 6
        x, y = (9, 17) if small else (12, 23)
        regions = [(0, -y), (x, -y/2), (x, y/2), (0, y),
                   (-x, y/2), (-x, -y/2), (0, 0)]
        candidates = []
        radius = 2 if framed and small else 6
        for dx in range(-radius, radius+1, 2):
            for dy in range(-radius, radius+1, 2):
                samples = []
                for u, v in regions:
                    col, row = center + dx + u - round(v * .06), 42 + dy + round(v)
                    w, h = (3, 1) if not u else (1, 3)
                    samples.append(strip[row-h:row+h+1, col-w:col+w+1].mean() / 255)
                candidates.append((samples, (abs(dx) + abs(dy)) * (.09 if framed and small else .04)))
        samples, penalties = map(np.array, zip(*candidates))
        patterns = np.array([list(pattern) for pattern in PATTERNS], dtype=float)
        costs = np.abs(samples[:, None, :] - patterns).sum(axis=2) + penalties[:, None]
        scores = costs.min(axis=0)
        best, second = scores.argsort()[:2]
        if scores[best] > 1.25 or scores[second] - scores[best] < .1:
            return None
        digits.append(str(best))
    if not framed and digits[:3] != ["0"] * 3:
        return None
    return Decimal("".join(digits)).scaleb(-3)


def _zero_holes(gray, height, offset):
    import cv2 as cv
    import numpy as np

    mask = cv.adaptiveThreshold(gray, 255, cv.ADAPTIVE_THRESH_GAUSSIAN_C,
                                cv.THRESH_BINARY_INV, int(height * .72) | 1, offset)
    k = round(height * .13) | 1
    closed = cv.morphologyEx(mask, cv.MORPH_CLOSE, np.ones((k, k), np.uint8))
    # The holes of the leading zeroes establish scale, rotation and origin.
    boxes = cv.connectedComponentsWithStats(255 - closed)[2][1:]
    holes = [(x + w/2, y + h/2, h) for x, y, w, h, area in boxes
             if .57 * height < h < height and .30 * h < w < .78 * h and area > .55 * w * h]
    return mask, holes


def _recognize(gray):
    import cv2 as cv
    import numpy as np

    answers = set()
    attempts = 0
    for height in (24, 36, 54, 80, 120, 180, 270):
        if height * 5 > gray.shape[1]:
            break
        mask, holes = _zero_holes(gray, height, 12)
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


def _display_candidates(gray):
    """Find a small number of plausible LCD outlines in a downscaled image."""
    import cv2 as cv
    import numpy as np

    source_height, source_width = gray.shape
    scale = min(1.0, 1200 / max(gray.shape))
    size = (round(source_width * scale), round(source_height * scale))
    if min(size) < 14:
        return
    preview = cv.resize(gray, size, interpolation=cv.INTER_AREA)
    edges = cv.Canny(cv.GaussianBlur(preview, (5, 5), 0), 30, 90)
    edges = cv.morphologyEx(edges, cv.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    contours, _ = cv.findContours(edges, cv.RETR_LIST, cv.CHAIN_APPROX_SIMPLE)
    candidates = []
    for contour in contours:
        area = cv.contourArea(contour)
        if not 900 <= area <= .70 * preview.size:
            continue
        polygon = cv.approxPolyDP(contour, .025 * cv.arcLength(contour, True), True)
        if len(polygon) != 4 or not cv.isContourConvex(polygon):
            continue
        left_top, left_bottom, right_top, right_bottom = _ordered_corners(polygon.reshape(4, 2))
        corners = np.float32((left_top, right_top, right_bottom, left_bottom))
        top = np.linalg.norm(right_top - left_top)
        bottom = np.linalg.norm(right_bottom - left_bottom)
        left = np.linalg.norm(left_bottom - left_top)
        right = np.linalg.norm(right_bottom - right_top)
        width = (top + bottom) / 2
        height = (left + right) / 2
        if not (min(top, bottom) >= 55 and min(left, right) >= 14 and 1.8 <= width / height <= 8):
            continue
        if min(top, bottom) < .55 * max(top, bottom) or min(left, right) < .55 * max(left, right):
            continue
        candidates.append((area, corners, width / height))

    selected = []
    for _, corners, aspect in sorted(candidates, key=lambda row: row[0], reverse=True):
        # Canny often produces both an inner and an outer contour of the same bezel.
        if any(np.linalg.norm(corners - prior, axis=1).max() < 12 for prior in selected):
            continue
        selected.append(corners)
        source = corners * np.float32((source_width / preview.shape[1], source_height / preview.shape[0]))
        width, height = 760, round(760 / aspect)
        target = np.float32(((0, 0), (width - 1, 0), (width - 1, height - 1), (0, height - 1)))
        mapping = cv.getPerspectiveTransform(source, target)
        yield cv.warpPerspective(gray, mapping, (width, height), flags=cv.INTER_CUBIC)
        if len(selected) == 5:
            break


def _ordered_corners(points):
    left_top, left_bottom, right_top, right_bottom = sorted(points, key=lambda point: point[0])
    if left_top[1] > left_bottom[1]:
        left_top, left_bottom = left_bottom, left_top
    if right_top[1] > right_bottom[1]:
        right_top, right_bottom = right_bottom, right_top
    return left_top, left_bottom, right_top, right_bottom


def _recognize_full_meter(gray):
    import cv2 as cv

    contrast = cv.createCLAHE(clipLimit=2.0, tileGridSize=(8, 4))
    answers = set()
    for display in _display_candidates(gray):
        for candidate in (display, contrast.apply(display)):
            value = _recognize(candidate)
            if value is not None:
                answers.add(value)
            if len(answers) > 1:
                return None
    return next(iter(answers), None)


def _framed(gray, mask, x, y, dx, dy):
    """Refine the scale from the right-hand bracket around the litres."""
    import cv2 as cv
    import numpy as np

    matrix = np.array([[dx, -dy, x], [dy, dx, y]], dtype=float)
    matrix[:, 2] -= matrix[:, :2] @ [156, 42]
    flags = cv.INTER_LINEAR | cv.WARP_INVERSE_MAP
    wide = cv.warpAffine(mask, matrix, (390, 84), flags=flags)
    template = np.zeros((60, 92), np.uint8)
    cv.polylines(template, [np.int32([(2, 5), (89, 5), (83, 55), (0, 55)])], False, 255, 4)
    # Ignore the digits themselves when matching the frame.
    border = np.full_like(template, 255)
    border[9:52, :80] = 0
    scores = cv.matchTemplate(wide[:, 235:], template, cv.TM_CCORR_NORMED, mask=border)
    _, score, _, (u, v) = cv.minMaxLoc(np.nan_to_num(scores, posinf=0))
    if score < .75:
        return None
    scale = (235 + u + 86 - 156) / 197
    tilt = (v + 30 - 42) / 197
    matrix[:, :2] = matrix[:, :2] @ [[scale, -tilt], [tilt, scale]]
    matrix[:, 2] = [x, y] - matrix[:, :2] @ [156, 42]
    strip = cv.warpAffine(mask, matrix, (356, 84), flags=flags)
    # The meter supports a three-zero prefix. Require evidence on both
    # sides of a possible reflection and reject lit middle segments.
    for center in (30, 68, 106):
        if strip[38:46, center-7:center+7].mean() > 65:
            return None
        if center != 68 and strip[60:68, center-7:center+7].mean() < 75:
            return None
    if strip[60:68, 61:75].mean() < 75:
        # Only allow a missing baseline where the LCD really is washed out.
        light = cv.warpAffine(gray, matrix, (356, 84), flags=flags)
        if light[48:68, 55:81].mean() < 220:
            return None
    return _decode(strip, framed=True)


def _recover(gray):
    """Look for separated zeroes when glare breaks the usual three-zero anchor."""
    answers = set()
    attempts = 0
    for height in (36, 54, 80, 120, 180, 270):
        if height * 5 > gray.shape[1]:
            break
        mask, holes = _zero_holes(gray, height, 6 if height <= 54 else 9)
        if len(holes) > 60:
            continue
        for x, y, h in holes:
            for a, b, other in holes:
                if x <= a or abs(y-b) > (x-a)*.18 or abs(h-other) > .2*h:
                    continue
                for span in (126, 50):
                    dx, dy = (x-a)/span, (y-b)/span
                    if not h/47 < dx < h/35:
                        continue
                    attempts += 1
                    if attempts > 32:
                        return None
                    result = _framed(gray, mask, x, y, dx, dy)
                    if result is not None:
                        answers.add(result)
    return next(iter(answers)) if len(answers) == 1 else None


def read_meter(data):
    import numpy as np

    try:
        with Image.open(BytesIO(data), formats=["JPEG"]) as image:
            if image.width * image.height > 16_000_000 or min(image.size) < 24:
                return None
            source = ImageOps.exif_transpose(image).convert("L")
            preview = source.copy()
            preview.thumbnail((1600, 1600))
            value = _recognize(np.asarray(preview))
            if value is not None:
                return value
            value = _recognize_full_meter(np.asarray(source))
            if value is not None:
                return value
            preview.thumbnail((1200, 1600))
            return _recover(np.asarray(preview))
    except (OSError, ValueError, Image.DecompressionBombError):
        return None
