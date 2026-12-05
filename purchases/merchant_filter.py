from django.db import models

from .models import Receipt


class MerchantFilter(models.TextChoices):
    ALL = "alle", "Alle Händler"
    NETTO = "netto", "Nur Netto"
    OTHER = "andere", "Andere Händler"


SESSION_KEY = "purchase_merchant_filter"


def current_merchant_filter(request):
    saved = request.session.get(SESSION_KEY, MerchantFilter.ALL)
    selected = request.GET.get("haendler")
    if selected in MerchantFilter.values:
        if selected != saved:
            request.session[SESSION_KEY] = selected
        return selected
    return saved if saved in MerchantFilter.values else MerchantFilter.ALL


def for_merchant(queryset, selected, *, related=False):
    field = "receipt__merchant" if related else "merchant"
    if selected == MerchantFilter.NETTO:
        return queryset.filter(**{field: Receipt.Merchant.NETTO})
    if selected == MerchantFilter.OTHER:
        return queryset.exclude(**{f"{field}__in": ("", Receipt.Merchant.NETTO)})
    return queryset


def merchant_filter_context(selected):
    return {"merchant_filter": selected, "merchant_filter_options": MerchantFilter.choices}
