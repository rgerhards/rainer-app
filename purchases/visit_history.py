"""Present visits with and without a bill together, without changing source records."""
from datetime import date, time

from django.db.models import F
from django.urls import reverse

from .models import Receipt, RestaurantVisit


def visit_history(owner, *, day=None, vacation=None):
    if (day is None) == (vacation is None):
        raise ValueError("Select exactly one day or trip.")
    bills = Receipt.objects.filter(owner=owner)
    manual = RestaurantVisit.objects.filter(restaurant__owner=owner)
    if day is not None:
        bills = bills.filter(purchase_date=day, status=Receipt.Status.CONFIRMED).order_by("receipt_time", "pk")
        manual = manual.filter(day=day)
    else:
        bills = bills.filter(vacation=vacation).order_by(F("purchase_date").desc(nulls_last=True), "-pk")
        manual = manual.filter(vacation=vacation)

    visits = [{
        "name": item.restaurant.name, "day": item.day, "start": item.start_time,
        "end": item.end_time, "note": item.note, "receipt": None,
        "url": reverse("purchases:restaurant_edit", args=[item.restaurant_id]) + f"#visit-{item.pk}",
    } for item in manual.select_related("restaurant")]
    purchases = []
    for bill in bills.select_related("restaurant").only(
        "merchant", "receipt_number", "purchase_date", "receipt_time", "total", "is_warranty",
        "restaurant__name", "restaurant__owner_id", "owner_id",
    ):
        if not bill.is_restaurant:
            purchases.append(bill)
            continue
        linked = bill.restaurant_id and bill.restaurant.owner_id == owner.pk
        name = bill.restaurant.name if linked else bill.get_merchant_display()
        visits.append({
            "name": name, "day": bill.purchase_date, "start": bill.receipt_time, "receipt": bill,
            "url": reverse("purchases:detail", args=[bill.pk]) + "#beleg",
        })
    visits.sort(key=lambda row: (row["day"] or date.min, row["start"] or time.min), reverse=day is None)
    return {"restaurant_visits": visits, "receipts": purchases}
