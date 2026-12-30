"""Conservative document framing and local exposure correction for receipt scans."""
import numpy as np
from PIL import Image, ImageFilter


def _margin(rows):
    # Look for a sustained dark-to-light transition towards the middle.
    # Votes from multiple strips tolerate skew and a fold hiding part of an edge.
    edges = []
    for row in rows:
        candidates = np.flatnonzero(row[2:115] - row[:113] >= 32) + 1
        for x in reversed(candidates):
            if x < 6:
                continue
            # A printed rule can resemble a paper edge. Require a darker
            # background beyond the narrow transition as well.
            outside = np.median(row[:x - 2])
            if np.mean(row[x + 1:x + 6]) >= max(150, outside + 20, np.mean(row[x - 5:x]) + 25):
                edges.append(int(x))
                break
    if len(edges) < 11:
        return 0
    middle = np.median(edges)
    aligned = [edge for edge in edges if abs(edge - middle) <= 9]
    if len(aligned) < 11:
        return 0
    # Keep extra paper outside the observed envelope, including at the ends.
    return max(0, min(aligned) - 5)


def _trim(image, horizontal):
    sample = image if horizontal else image.transpose(Image.Transpose.TRANSPOSE)
    rows = np.asarray(sample.resize((256, 16), Image.Resampling.BOX), dtype=np.int16)
    left, right = _margin(rows), _margin(rows[:, ::-1])
    if not left or not right or left + right > 200:
        return image
    w, h = image.size
    if horizontal:
        return image.crop((w * left // 256, 0, w - w * right // 256, h))
    return image.crop((0, h * left // 256, w, h - h * right // 256))


def optimize(gray):
    if min(gray.size) < 256:
        return gray
    paper = _trim(_trim(gray, True), False)
    # A lookup table avoids multiple full-size floating point buffers per request.
    light = np.arange(256)[:, None]
    gain = np.minimum(2.4, 245 / (light + 10))
    table = np.clip(215 + (np.arange(256) - light) * gain, 0, 255).astype(np.uint8)
    background = paper.filter(ImageFilter.GaussianBlur(radius=9))
    return Image.fromarray(table[np.asarray(background), np.asarray(paper)])
