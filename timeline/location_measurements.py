from datetime import datetime, time, timedelta
from decimal import Decimal

from django.apps import apps
from django.core.paginator import Paginator
from django.db.models import Avg, Count, Q
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables


PAGE_SIZE = 50
RESULT_LABELS = {
    "first_fix": "Erster Fix",
    "fix": "Fix",
    "timeout": "Zeitlimit erreicht",
    "unavailable": "Standort nicht verfügbar",
    "cancelled": "Abgebrochen",
}
LIVE_DURATION_LABELS = {
    "first_fix": "Zeit bis zum ersten Fix",
    "fix": "Seit letzter Live-Messung",
    "cancelled": "Restzeit bis zum Ende",
}


def _owned_measurements(owner):
    if not apps.is_installed("lunch"):
        return None
    return apps.get_model("lunch", "LocationMeasurement").objects.filter(account__user=owner)


def latest_measurement_day(owner):
    owned = _owned_measurements(owner)
    if owned is None:
        return None
    recorded_at = owned.order_by("-recorded_at").values_list("recorded_at", flat=True).first()
    return timezone.localdate(recorded_at) if recorded_at else None


@sensitive_variables()
def day_measurements(owner, day, page_number):
    owned = _owned_measurements(owner)
    if owned is None:
        return None

    zone = timezone.get_current_timezone()
    start = datetime.combine(day, time.min, tzinfo=zone)
    end = datetime.combine(day + timedelta(days=1), time.min, tzinfo=zone)
    rows = owned.filter(recorded_at__gte=start, recorded_at__lt=end)

    periodic = Q(mode="periodic")
    live = Q(mode="live")
    periodic_timeout = periodic & Q(result="timeout")
    timeout_with_point = periodic_timeout & Q(point_id__isnull=False)
    summary = rows.aggregate(
        count=Count("pk"),
        periodic_count=Count("pk", filter=periodic),
        periodic_average_ms=Avg("duration_ms", filter=periodic),
        periodic_timeouts=Count("pk", filter=periodic_timeout),
        periodic_timeouts_with_point=Count("pk", filter=timeout_with_point),
        periodic_timeouts_without_point=Count("pk", filter=periodic_timeout & Q(point_id__isnull=True)),
        periodic_timeout_accuracy=Avg("accuracy", filter=timeout_with_point),
        live_count=Count("pk", filter=live),
        live_first_fixes=Count("pk", filter=live & Q(result="first_fix")),
        live_fix_intervals=Count("pk", filter=live & Q(result="fix")),
        live_ends=Count("pk", filter=live & Q(result="cancelled")),
        plugged_count=Count("pk", filter=Q(plugged=True)),
        unplugged_count=Count("pk", filter=Q(plugged=False)),
    )
    if not summary["count"]:
        return {"summary": summary}

    average = summary.pop("periodic_average_ms")
    summary["periodic_average_s"] = average / 1000 if average is not None else None
    battery_readings = rows.filter(battery__isnull=False).order_by("recorded_at", "pk").values_list("battery", flat=True)
    summary["first_battery"] = battery_readings.first()
    summary["last_battery"] = battery_readings.last()

    page = Paginator(rows.order_by("recorded_at", "pk"), PAGE_SIZE).get_page(page_number)
    for row in page:
        row.duration_s = Decimal(row.duration_ms) / 1000
        row.result_label = RESULT_LABELS.get(row.result, row.result)
        if row.result == "timeout":
            row.result_label = "Zeitlimit · Punkt gespeichert" if row.point_id else "Zeitlimit · ohne Position"
        row.duration_label = LIVE_DURATION_LABELS.get(row.result, "Dauer") if row.mode == "live" else "Messdauer"
    return {"summary": summary, "page": page}
