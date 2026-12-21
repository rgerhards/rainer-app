from decimal import Decimal

from django import template

register = template.Library()


def _german(number, places):
    return f"{number:,.{places}f}".translate(str.maketrans(",.", ".,"))


@register.filter
def euro(value):
    if value is None or value == "":
        return "—"
    return f"{_german(Decimal(value), 2)} €"


@register.filter
def signed_euro(value):
    if value is None:
        return "—"
    value = Decimal(value)
    sign = "+" if value > 0 else "−" if value < 0 else ""
    return f"{sign}{_german(abs(value), 2)} €"


@register.filter
def percent(value):
    if value is None:
        return "—"
    return f"{_german(Decimal(value), 1)} %"


@register.filter
def signed_percent(value):
    if value is None:
        return "—"
    value = Decimal(value)
    sign = "+" if value > 0 else "−" if value < 0 else ""
    return f"{sign}{_german(abs(value), 1)} %"


@register.filter
def quantity(value):
    if value is None:
        return ""
    return _german(Decimal(value), 6).rstrip("0").rstrip(",")


@register.filter
def gain_class(value):
    if value is None or value == 0:
        return ""
    return "gain-up" if value > 0 else "gain-down"


@register.filter
def short_amount(value):
    value = Decimal(value)
    if value >= 1_000_000:
        return f"{_german(value / 1_000_000, 1)} Mio."
    if value >= 10_000:
        return f"{_german(value / 1000, 0)} Tsd."
    return _german(value, 0)
