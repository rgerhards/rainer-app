from datetime import datetime, time, timedelta

from django.utils import timezone

from .models import Measurement


def daily_totals(user, first, last):
    """Regen je Ortstag, einschließlich beider Grenzen. Fehlende Tage bleiben offen."""
    start = timezone.make_aware(datetime.combine(first + timedelta(days=1), time.min))
    stop = timezone.make_aware(datetime.combine(last + timedelta(days=2), time.min))
    rows = Measurement.objects.visible(user).filter(measured_at__gte=start, measured_at__lt=stop)
    totals = {}
    for row in rows.only("measured_at", "amount").order_by():
        day = row.rain_day
        totals[day] = totals.get(day, 0) + row.amount
    return totals


def weekly_chart(user):
    today = timezone.localdate()
    first = today - timedelta(days=7)
    totals = daily_totals(user, first, today - timedelta(days=1))
    peak = max(totals.values(), default=0)
    bars = []
    for offset in range(7):
        day = first + timedelta(days=offset)
        amount = totals.get(day)
        height = max(1, round(100 * amount / peak)) if amount else 0
        bars.append({"day": day, "amount": amount, "height": height})
    return bars
