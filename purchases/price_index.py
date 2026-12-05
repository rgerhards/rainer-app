from dataclasses import dataclass
from decimal import Decimal
from itertools import groupby

from django.contrib.auth.decorators import login_required
from django.shortcuts import render
from django.views.decorators.http import require_safe

from .models import Receipt, ReceiptLine


@dataclass
class Comparison:
    unit: str
    prices: list[Decimal]

    @property
    def change(self):
        if len(self.prices) < 2 or self.prices[0] <= 0:
            return None
        return (self.prices[-1] / self.prices[0] - 1) * 100


def compare(lines):
    units = {line.normalized_unit for line in lines}
    if lines and len(units) == 1 and all(line.normalized_unit_price is not None for line in lines):
        return Comparison(lines[0].normalized_unit, [line.normalized_unit_price for line in lines])
    # Even when the contents are unknown, the cash price of one purchased item is observable.
    # Label this separately so a change of package size cannot be mistaken for a unit-price trend.
    if lines and all(line.price_per_pack is not None and line.pack_size is None for line in lines):
        return Comparison("Verkaufseinheit", [line.price_per_pack for line in lines])
    return Comparison("", [])


@login_required
@require_safe
def index(request):
    lines = ReceiptLine.objects.filter(
        receipt__owner=request.user, product__owner=request.user, kind=ReceiptLine.Kind.PRODUCT,
        receipt__status=Receipt.Status.CONFIRMED, receipt__purchase_date__isnull=False,
    ).select_related("product", "receipt").defer("receipt__pdf", "receipt__original_text", "source_text").order_by(
        "product_id", "receipt__purchase_date", "receipt_id", "position",
    )
    rows = []
    for _, items in groupby(lines.iterator(), key=lambda line: line.product_id):
        series = list(items)
        comparison = compare(series)
        rows.append({"product": series[0].product, "count": len(series), "unit": comparison.unit,
                     "first": series[0].receipt.purchase_date, "last": series[-1].receipt.purchase_date,
                     "change": comparison.change, "price": comparison.prices[-1] if comparison.prices else None})
    rows.sort(key=lambda row: (row["change"] is None, -(row["change"] or 0), row["product"].name.casefold()))
    return render(request, "purchases/prices.html", {"rows": rows})
