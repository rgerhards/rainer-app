import json
from datetime import timedelta

from django.contrib.auth.decorators import login_required
from django.db.models import F
from django.http import HttpResponse, HttpResponseBadRequest
from django.utils import timezone
from django.views.decorators.http import require_POST

from .models import AppConfiguration, EsriTileUsage

MONTHLY_LIMIT = 2_000_000
BILLING_DAY = 23
HISTORY_DAYS = 30
MAX_REPORT_COUNT = 1_000


def usage_date():
    return timezone.localdate(timezone=timezone.get_default_timezone())


def usage_summary():
    today = usage_date()
    start = today.replace(day=BILLING_DAY)
    if today < start:
        previous_month = today.replace(day=1) - timedelta(days=1)
        start = previous_month.replace(day=BILLING_DAY)
    next_start = (start + timedelta(days=31)).replace(day=BILLING_DAY)
    end = next_start - timedelta(days=1)
    first_history_day = today - timedelta(days=HISTORY_DAYS - 1)

    counts = dict(EsriTileUsage.objects.filter(
        date__range=(min(start, first_history_day), today),
    ).values_list("date", "count"))
    total = sum(count for day, count in counts.items() if day >= start)
    percent = 100 * total / MONTHLY_LIMIT
    warning = 95 if percent >= 95 else 80 if percent >= 80 else 0

    days = []
    for offset in range(HISTORY_DAYS):
        day = first_history_day + timedelta(days=offset)
        days.append({"date": day, "count": counts.get(day, 0)})
    peak = max(day["count"] for day in days)
    for day in days:
        count = day["count"]
        day["height"] = max(1, count * 100 // peak) if count else 0

    return {
        "today": counts.get(today, 0),
        "total": total,
        "limit": MONTHLY_LIMIT,
        "percent": percent,
        # Never round up to a warning threshold that hasn't been reached.
        "percent_display": (total * 10_000 // MONTHLY_LIMIT) / 100,
        "progress": min(100, int(percent)),
        "warning": warning,
        "start": start,
        "end": end,
        "peak": peak,
        "days": days,
    }


@login_required
@require_POST
def esri_tile_usage(request):
    if request.content_type != "application/json":
        return HttpResponseBadRequest()
    try:
        payload = json.loads(request.body)
    except (ValueError, RecursionError):
        return HttpResponseBadRequest()
    if not isinstance(payload, dict) or payload.keys() != {"count"}:
        return HttpResponseBadRequest()
    count = payload["count"]
    if type(count) is not int or not 1 <= count <= MAX_REPORT_COUNT:
        return HttpResponseBadRequest()

    if AppConfiguration.current().esri_api_key:
        day = usage_date()
        _, created = EsriTileUsage.objects.get_or_create(date=day, defaults={"count": count})
        if not created:
            EsriTileUsage.objects.filter(pk=day).update(count=F("count") + count)
    return HttpResponse(status=204)
