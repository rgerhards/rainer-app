from .gpx import distance_between


MAX_MATCH_DISTANCE_M = 150
MAX_MEAN_DISTANCE_M = 75


def similar_route(first, second, first_distance_m, second_distance_m):
    shorter_distance = min(first_distance_m, second_distance_m)
    if shorter_distance * 1.2 < max(first_distance_m, second_distance_m):
        return False
    max_gap = min(MAX_MATCH_DISTANCE_M, max(8, shorter_distance * .12))
    max_mean = min(MAX_MEAN_DISTANCE_M, max(4, shorter_distance * .06))
    if _same_direction(first, second, max_gap, max_mean):
        return True
    return _same_direction(first, second[::-1], max_gap, max_mean)


def _same_direction(first, second, max_gap, max_mean):
    first_gap = distance_between(first[0], second[0])
    last_gap = distance_between(first[-1], second[-1])
    if max(first_gap, last_gap) > max_gap:
        return False
    total = first_gap + last_gap
    max_total = max_mean * len(first)
    for first_point, second_point in zip(first[1:-1], second[1:-1]):
        gap = distance_between(first_point, second_point)
        total += gap
        if gap > max_gap or total > max_total:
            return False
    return True
