from datetime import date
from decimal import Decimal

from django import forms
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.shortcuts import render
from django.views.decorators.http import require_safe

from .models import InflationObservation
from .sources import SERIES


class ObservationFilter(forms.Form):
    series = forms.ChoiceField(label="Reihe")
    von = forms.IntegerField(label="Von Jahr", min_value=1900, max_value=9999, required=False)
    bis = forms.IntegerField(label="Bis Jahr", min_value=1900, max_value=9999, required=False)

    def __init__(self, data):
        super().__init__(data)
        self.fields["series"].choices = [(key, series.label) for key, series in SERIES.items()]

    def clean(self):
        data = super().clean()
        start, end = data.get("von"), data.get("bis")
        if start is not None and end is not None and start > end:
            self.add_error("bis", "Das Endjahr muss im oder nach dem Startjahr liegen.")
        return data


def _chart(rows, attribute, *, percent=False, breaks=()):
    values = [
        (row.month, value)
        for row in rows
        if (value := getattr(row, attribute)) is not None
    ]
    if not values:
        return None

    first, last = rows[0].month, rows[-1].month
    start, end = first.year * 12 + first.month, last.year * 12 + last.month
    lower = min(value for _, value in values)
    upper = max(value for _, value in values)
    if percent:
        lower = min(lower, Decimal(0))
        upper = max(upper, Decimal(0))
    if upper == lower:
        half_step = min(Decimal("0.5"), upper / 2) if upper > 0 else Decimal("0.5")
        lower -= half_step
        upper += half_step

    def y_at(value):
        return f"{4 + 112 * (upper - value) / (upper - lower):.2f}"

    path = []
    previous_month = None
    for period, value in values:
        month = period.year * 12 + period.month
        x = f"{4 + 352 * (month - start) / max(end - start, 1):.2f}"
        y = y_at(value)
        if previous_month is not None and month == previous_month + 1 and period not in breaks:
            path.append(f"L{x} {y}")
        else:
            # A zero-length segment with round caps shows isolated observations.
            path.append(f"M{x} {y}h0")
        previous_month = month

    return {
        "first": first,
        "last": last,
        "lower": lower,
        "upper": upper,
        "zero_y": y_at(0) if percent and lower < 0 < upper else None,
        "path": " ".join(path),
    }


@login_required
@require_safe
def overview(request):
    params = request.GET.copy()
    params.setdefault("series", "euro_area")
    form = ObservationFilter(params)
    context = {"form": form}
    if form.is_valid():
        key = form.cleaned_data["series"]
        series = SERIES[key]
        rows = InflationObservation.objects.filter(series=key)
        if start := form.cleaned_data["von"]:
            rows = rows.filter(month__gte=date(start, 1, 1))
        if end := form.cleaned_data["bis"]:
            rows = rows.filter(month__lte=date(end, 12, 1))
        rows = list(rows.order_by("month"))
        context.update({
            "series": series,
            "latest": rows[-1] if rows else None,
            "index_chart": _chart(rows, "index_value", breaks=series.index_breaks),
            "index_precision": "-2" if key == "euro_area" else "1",
            "rate_chart": _chart(rows, "yoy_percent", percent=True),
            "page": Paginator(rows[::-1], 24).get_page(params.get("seite")),
            "show_flags": any(row.source_flag for row in rows),
        })
    return render(request, "inflation/overview.html", context)
