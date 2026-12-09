"""Version 1 of the persisted route sample. Migration 0003 requires this algorithm unchanged."""

from math import asin, cos, radians, sin, sqrt


MIN_DISTANCE_M = 10
MAX_SEGMENT_GAP_M = 25
SAMPLE_COUNT = 33


def _distance(previous, current):
    lat1, lon1 = map(radians, previous)
    lat2, lon2 = map(radians, current)
    a = sin((lat2 - lat1) / 2) ** 2 + cos(lat1) * cos(lat2) * sin((lon2 - lon1) / 2) ** 2
    return 2 * 6_371_008.8 * asin(sqrt(min(1, a)))


def route_geometry(segments, quality_issues):
    """Sample by recorded distance while excluding unrecorded space between segments."""
    if "position_jump" in quality_issues or "invalid_position" in quality_issues:
        return []

    edges = []
    length = 0.0
    previous_end = None
    for segment in filter(None, segments):
        if previous_end is not None and _distance(previous_end, segment[0]) > MAX_SEGMENT_GAP_M:
            return []
        previous_end = segment[-1]
        for first, last in zip(segment, segment[1:]):
            distance = _distance(first, last)
            if distance > 0:
                edges.append((length, length + distance, first, last))
                length += distance

    if length < MIN_DISTANCE_M:
        return []

    samples = [edges[0][2]]
    step = length / (SAMPLE_COUNT - 1)
    edge_index = 0
    for sample_index in range(1, SAMPLE_COUNT - 1):
        target = sample_index * step
        while edges[edge_index][1] < target:
            edge_index += 1
        start, end, (first_lat, first_lon), (last_lat, last_lon) = edges[edge_index]
        ratio = (target - start) / (end - start)
        latitude = first_lat + ratio * (last_lat - first_lat)
        longitude_delta = (last_lon - first_lon + 180) % 360 - 180
        longitude = (first_lon + ratio * longitude_delta + 180) % 360 - 180
        samples.append([round(latitude, 6), round(longitude, 6)])
    samples.append(edges[-1][3])
    return samples
