"""Geometry shared by the day map and GPX export. Never persist estimated points."""

from .models import Flight


def split_samples(samples):
    part = []
    for sample in samples:
        if part and sample[0] - part[-1][0] > 60:
            yield part
            part = []
        part.append(sample)
    if part:
        yield part


def aircraft_map(owner, day):
    segments, gaps, intervals = [], [], []
    count = 0
    flights = Flight.objects.filter(owner=owner, day=day).order_by("started_at", "pk")
    for samples in flights.values_list("samples", flat=True).iterator(chunk_size=1):
        previous = None
        for part in split_samples(samples):
            if count + len(part) > 50000:
                return segments, gaps, intervals, True
            coordinates = [point[1:3] for point in part]
            if previous and previous != coordinates[0]:
                gaps.append([previous, coordinates[0]])
            segments.append(coordinates)
            previous = coordinates[-1]
            count += len(part)
        if samples:
            intervals.append((samples[0][0], samples[-1][0]))
    return segments, gaps, intervals, False
