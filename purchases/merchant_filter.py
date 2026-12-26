from django.db import models

from .models import Receipt


class MerchantFilter(models.TextChoices):
    ALL = "alle", "Alle Händler"
    NETTO = "netto", "Nur Netto"
    ALDI_SUED = "aldi_sued", "Nur ALDI SÜD"
    MPREIS = "mpreis", "Nur MPREIS"
    COLOSSEO = "colosseo", "Nur Ristorante Colosseo"
    SPORT_WOELL = "sport_woell", "Nur Sport Wöll"
    OTHER = "andere", "Andere Händler"


SESSION_KEY = "purchase_merchant_filter"


def current_merchant_filter(request):
    saved = request.session.get(SESSION_KEY)
    selected = request.GET.get("haendler")
    if selected in MerchantFilter.values:
        if selected != saved:
            request.session[SESSION_KEY] = selected
        return selected
    return saved if saved in MerchantFilter.values else MerchantFilter.NETTO


def for_merchant(queryset, selected, *, related=False):
    field = "receipt__merchant" if related else "merchant"
    if selected in (MerchantFilter.NETTO, MerchantFilter.ALDI_SUED, MerchantFilter.MPREIS, MerchantFilter.COLOSSEO,
                    MerchantFilter.SPORT_WOELL):
        return queryset.filter(**{field: selected})
    if selected == MerchantFilter.OTHER:
        return queryset.exclude(**{f"{field}__in": ("", Receipt.Merchant.NETTO)})
    return queryset


def merchant_filter_context(selected):
    return {"merchant_filter": selected, "merchant_filter_options": MerchantFilter.choices}
