from dataclasses import dataclass
from decimal import Decimal
from itertools import groupby

from django.contrib.auth.decorators import login_required
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_safe

from .merchant_filter import current_merchant_filter, for_merchant, merchant_filter_context
from .models import Receipt, ReceiptLine
from .periods import numeric_id, period_url, read_period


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
    # Even when the contents are unknown, the price per purchased item before discounts is observable.
    # Label this separately so a change of package size cannot be mistaken for a unit-price trend.
    if lines and all(line.price_per_pack is not None and line.pack_size is None for line in lines):
        return Comparison("Verkaufseinheit", [line.price_per_pack for line in lines])
    return Comparison("", [])


def product_observations(owner, merchant_filter):
    lines = ReceiptLine.objects.filter(
        receipt__owner=owner, product__owner=owner, kind=ReceiptLine.Kind.PRODUCT,
        receipt__status=Receipt.Status.CONFIRMED, receipt__purchase_date__isnull=False,
    ).select_related("receipt").defer("receipt__pdf", "receipt__original_text", "source_text")
    return for_merchant(lines, merchant_filter, related=True)


@login_required
@require_safe
def index(request):
    merchant_filter = current_merchant_filter(request)
    period, _ = read_period(request.GET, timezone.localdate())
    page = numeric_id(request.GET.get("seite"))
    receipt_id = numeric_id(request.GET.get("beleg"))
    lines = product_observations(request.user, merchant_filter).select_related("product").order_by(
        "product_id", "receipt__purchase_date", "receipt_id", "position",
    )
    rows = []
    for _, items in groupby(lines.iterator(), key=lambda line: line.product_id):
        series = list(items)
        comparison = compare(series)
        merchants = sorted({
            line.receipt.get_merchant_display() for line in series if line.receipt.merchant
        })
        product = series[0].product
        rows.append({"product": product, "count": len(series), "unit": comparison.unit,
                     "first": series[0].receipt.purchase_date, "last": series[-1].receipt.purchase_date,
                     "change": comparison.change, "price": comparison.prices[-1] if comparison.prices else None,
                     "merchants": merchants,
                     "url": period_url("purchases:product", period, args=[product.pk], receipt_id=receipt_id, page=page)})
    rows.sort(key=lambda row: (row["change"] is None, -(row["change"] or 0), row["product"].name.casefold()))
    return render(request, "purchases/prices.html", {
        "rows": rows,
        "period": period,
        "receipt_page_number": page,
        "selected_id": receipt_id,
        "back_url": period_url("purchases:overview", period, receipt_id=receipt_id, page=page),
        **merchant_filter_context(merchant_filter),
    })
