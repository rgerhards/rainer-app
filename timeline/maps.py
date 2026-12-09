def map_segments(kind, points):
    """Keep source order and avoid joining points across recording gaps."""
    segments = []
    previous = None
    for point in points:
        continuous = (
            previous is not None
            and point.ordinal == previous.ordinal + 1
            and point.observed_at is not None
            and previous.observed_at is not None
            and point.observed_at >= previous.observed_at
        )
        if kind != "timelinePath" or not continuous:
            segments.append([])
        segments[-1].append([point.latitude, point.longitude])
        previous = point
    return segments
