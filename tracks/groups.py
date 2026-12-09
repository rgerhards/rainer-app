from collections import defaultdict
from itertools import product
from math import cos, floor, radians, sin

from .gpx import EARTH_RADIUS_M
from .route_geometry import MAX_MATCH_DISTANCE_M, similar_route


ADJACENT_CELLS = tuple(product((-1, 0, 1), repeat=3))


def _cell(point):
    # Cartesian coordinates keep nearby points in the same or adjacent cells,
    # also across the map's longitude seam and close to the poles.
    latitude, longitude = map(radians, point)
    horizontal = EARTH_RADIUS_M * cos(latitude)
    return tuple(
        floor(coordinate / MAX_MATCH_DISTANCE_M)
        for coordinate in (horizontal * cos(longitude), horizontal * sin(longitude),
                           EARTH_RADIUS_M * sin(latitude))
    )


def _nearby_groups(index, cell):
    x, y, z = cell
    matches = set()
    for dx, dy, dz in ADJACENT_CELLS:
        matches.update(index.get((x + dx, y + dy, z + dz), ()))
    return matches


def route_groups(tracks):
    """Group newest-first against each group's newest track, without transitive matches."""
    groups = []
    endpoints = defaultdict(set)
    identical = {}
    for track in tracks:
        geometry = track.geometry_sha256 if track.valid_point_count >= 2 else ""
        group = identical.get(geometry)
        if group is None and track.route_sample:
            first_cell, last_cell = _cell(track.route_sample[0]), _cell(track.route_sample[-1])
            candidates = _nearby_groups(endpoints, first_cell) & _nearby_groups(endpoints, last_cell)
            group = next(
                (
                    groups[candidate] for candidate in sorted(candidates)
                    if similar_route(
                        groups[candidate][0].route_sample, track.route_sample,
                        groups[candidate][0].distance_m, track.distance_m,
                    )
                ),
                None,
            )
        if group is None:
            if track.route_sample:
                endpoints[first_cell].add(len(groups))
                endpoints[last_cell].add(len(groups))
            group = []
            groups.append(group)
        group.append(track)
        if geometry:
            identical[geometry] = group
    return groups
