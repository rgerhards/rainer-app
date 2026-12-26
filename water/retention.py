"""One private copy per capture. Training examples are a selection, never an export."""
from collections import Counter, defaultdict
from datetime import timedelta
from statistics import median

from django.db import transaction
from django.utils import timezone

from .models import Reading, WaterMeter, WaterPhoto
from .stats import daily_use

EXPIRED = "Abgelaufen"


def _years_ago(day, years):
    try:
        return day.replace(year=day.year - years)
    except ValueError:  # February 29
        return day.replace(year=day.year - years, day=28)


def _unusual(rows):
    usage = daily_use(rows)
    for day, current in usage.items():
        history = [usage[d].litres for n in range(1, 31)
                   if (d := day - timedelta(days=n)) in usage]
        if len(history) >= 7:
            baseline = median(history)
            if current.litres >= max(3 * baseline, baseline + 500):
                yield day


def plan(owner_id, today):
    photos = list(WaterPhoto.objects.filter(owner_id=owner_id).order_by("-measured_at", "-pk")
                  .values_list("pk", "measured_at", "meter_id", "pinned", "reading_id", "detected_value"))
    if not photos:
        return {}
    rows = Reading.objects.filter(owner_id=owner_id).order_by("measured_at").values_list(
        "pk", "measured_at", "value", "meter_id")
    readings = {}
    series = defaultdict(list)
    for pk, at, value, meter in rows:
        readings[pk] = (timezone.localdate(at), value, meter)
        series[meter].append((at, value, meter))
    unusual = {meter: set(_unusual(items)) for meter, items in series.items()}
    changes = {(meter, timezone.localdate(at)) for meter, start, end in
               WaterMeter.objects.filter(owner_id=owner_id).values_list("pk", "installed_at", "removed_at")
               for at in (start, end) if at}
    months = set()
    examples = []
    counts = Counter()
    result = {}
    for pk, at, meter, pinned, reading, detected in photos:
        day = timezone.localdate(at)
        age = (today - day).days
        confirmed = reading in readings
        if confirmed:
            measured, value, meter = readings[reading]
            month = meter, measured.year, measured.month
            latest = month not in months
            months.add(month)
        if pinned:
            reason = "Beweisfoto"
        elif (meter, day) in changes and confirmed:
            reason = "Zählerwechsel"
        elif confirmed and day >= _years_ago(today, 5) and measured in unusual[meter]:
            reason = "Mehrverbrauch"
        elif confirmed and latest and day >= _years_ago(today, 5):
            reason = "Monatsbeleg"
        else:
            reason = "Standard" if age < (90 if confirmed else 30) else EXPIRED
            # Prefer verified corrections, then failed attempts, then controls.
            # Round-robin across days so a single session cannot fill the cache.
            if day >= _years_ago(today, 2):
                kind = 0 if confirmed and detected != value else 1 if detected is None else 2
                key = (day, meter, kind)
                examples.append((counts[key], kind, -at.timestamp(), pk))
                counts[key] += 1
        result[pk] = reason
    for *_, pk in sorted(examples)[:100]:
        result[pk] = "Trainingscache"
    return result


def cleanup(today, *, apply=False):
    totals = Counter()
    owners = WaterPhoto.objects.order_by().values_list("owner_id", flat=True).distinct()
    for owner in list(owners):
        with transaction.atomic():
            if apply:
                # Serialize with photo confirmation and manual protection.
                list(WaterPhoto.objects.select_for_update().filter(owner_id=owner)
                     .order_by("pk").values_list("pk", flat=True))
            reasons = plan(owner, today)
            totals.update(reasons.values())
            expired = [pk for pk, reason in reasons.items() if reason == EXPIRED]
            if apply and expired:
                WaterPhoto.objects.filter(owner_id=owner, pinned=False, pk__in=expired).delete()
    return totals
