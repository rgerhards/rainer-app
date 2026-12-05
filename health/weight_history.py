from collections import deque
from datetime import timedelta
from decimal import Decimal
from statistics import median

from django.utils import timezone
from django.views.decorators.debug import sensitive_variables


@sensitive_variables()
def is_excursion(candidates, references, max_span, minimum_fraction):
    timestamps = [point.measured_at for point in candidates + references]
    if max(timestamps) - min(timestamps) > max_span:
        return False
    if len({point.measured_at for point in references}) < len(references):
        return False

    weights = [point.kilograms for point in references]
    baseline = median(weights)
    if max(weights) - min(weights) > max(Decimal("2"), baseline * Decimal("0.03")):
        return False

    minimum_change = max(Decimal("10"), baseline * minimum_fraction)
    changes = [point.kilograms - baseline for point in candidates]
    return all(change >= minimum_change for change in changes) or all(
        change <= -minimum_change for change in changes
    )


@sensitive_variables()
def find_outliers(points):
    """Find brief extremes against a stable local baseline in chronological measurements."""
    excluded = set()
    for size in (1, 2):
        for start in range(2, len(points) - size - 1):
            end = start + size
            candidates = points[start:end]
            references = points[start - 2:start] + points[end:end + 2]
            if is_excursion(candidates, references, timedelta(days=14), Decimal("0.20")):
                excluded.update(point.source_key for point in candidates)

    # At the ends of the series, leave room for a genuine change until there
    # is evidence from both sides. Flag only a single extreme edge value.
    if len(points) >= 4:
        for candidate, references in ((points[:1], points[1:4]), (points[-1:], points[-4:-1])):
            if is_excursion(candidate, references, timedelta(days=7), Decimal("0.50")):
                excluded.add(candidate[0].source_key)
    return excluded


@sensitive_variables()
def describe_weights(observations):
    """Describe a non-empty history ordered from newest to oldest."""
    outliers = find_outliers([measurement for measurement, _ in reversed(observations)])
    included = [(measurement, missing) for measurement, missing in observations if measurement.source_key not in outliers]
    today = timezone.localdate()
    start = today - timedelta(days=27)
    window = deque(maxlen=7)
    series = []
    recent = []

    for measurement, missing_once in reversed(included):
        measured_at = timezone.localtime(measurement.measured_at)
        date = measured_at.date()
        window.append(measurement.kilograms)
        series.append({
            "date": date.isoformat(),
            "time": measured_at.strftime("%H:%M"),
            "weight": float(measurement.kilograms),
            "average": float(sum(window) / len(window)) if len(window) == window.maxlen else None,
            "missing": missing_once,
        })
        if start <= date <= today:
            recent.append(measurement)

    first = recent[0] if recent else None
    last = recent[-1] if recent else None
    latest, latest_missing = included[0]
    return {
        "latest": latest,
        "latest_missing": latest_missing,
        "latest_older_than_four_weeks": timezone.localtime(latest.measured_at).date() < start,
        "start": start,
        "today": today,
        "recent_count": len(recent),
        "first": first,
        "last": last,
        "change": last.kilograms - first.kilograms if len(recent) > 1 else None,
        "has_missing": any(point["missing"] for point in series),
        "outliers": outliers,
        "series": series,
    }
