from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP

from django.db.models import Q

from .models import Accommodation, InvoiceItem, LodgingInvoice


CENT = Decimal("0.01")


def _rate_series(rows):
    amounts = defaultdict(Decimal)
    quantities = defaultdict(int)
    for year, series, quantity, amount in rows:
        key = (year, series)
        amounts[key] += amount
        quantities[key] += quantity

    previous_rates = {}
    for year, series in sorted(amounts):
        quantity = quantities[year, series]
        rate = amounts[year, series] / quantity
        previous = previous_rates.get(series)
        change = None
        if previous:
            change = ((rate - previous) / previous * 100).quantize(CENT, rounding=ROUND_HALF_UP)
        previous_rates[series] = rate
        yield year, series, quantity, rate.quantize(CENT, rounding=ROUND_HALF_UP), change


def price_history(accommodation, apartment=""):
    invoices = LodgingInvoice.objects.filter(
        stay__accommodation=accommodation,
        stay__apartment=apartment,
        stay__vacation__source__owner_id=accommodation.owner_id,
        lodging_amount__isnull=False,
    ).order_by()
    rows = (
        (arrival.year, currency, (departure - arrival).days, amount)
        for arrival, departure, currency, amount in invoices.values_list(
            "arrival", "departure", "currency", "lodging_amount",
        )
    )
    return [
        {"year": year, "currency": currency, "nights": nights, "rate": rate, "change": change}
        for year, currency, nights, rate, change in _rate_series(rows)
    ]


def item_history(accommodation, apartment=""):
    scope = Q(invoice__stay__accommodation=accommodation, invoice__stay__apartment=apartment)
    scope |= Q(invoice__stay__accommodation=accommodation, category=InvoiceItem.Category.TAX)
    location = accommodation.location.strip().casefold()
    if location:
        places = Accommodation.objects.filter(owner_id=accommodation.owner_id).exclude(location="").order_by()
        same_location_ids = [
            place_id for place_id, name in places.values_list("pk", "location")
            if name.strip().casefold() == location
        ]
        scope |= Q(category=InvoiceItem.Category.TAX, invoice__stay__accommodation_id__in=same_location_ids)

    items = InvoiceItem.objects.filter(
        scope, invoice__stay__vacation__source__owner_id=accommodation.owner_id,
    ).exclude(category=InvoiceItem.Category.OTHER).order_by()
    rows = (
        (arrival.year, (currency, category, unit), quantity, amount)
        for arrival, currency, category, unit, quantity, amount in items.values_list(
            "invoice__arrival", "invoice__currency", "category", "unit", "quantity", "amount",
        )
    )
    return [
        {
            "year": year,
            "currency": currency,
            "category": InvoiceItem.Category(category).label,
            "unit": InvoiceItem.Unit(unit).label,
            "quantity": quantity,
            "rate": rate,
            "change": change,
        }
        for year, (currency, category, unit), quantity, rate, change in _rate_series(rows)
    ]
