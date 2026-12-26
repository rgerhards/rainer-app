"""Tagesverbrauch aus den Zählerständen."""
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal
from typing import NamedTuple

from django.utils import timezone

DEFAULT_DAYS = 180
LITRES = 1000


class DayUse(NamedTuple):
    litres: Decimal
    # Nach ausgelassenen Tagen ist der Wert ein Mittel über den ganzen Abstand.
    averaged: bool


def daily_use(readings):
    """Ordnet die Differenzen zur vorigen Ablesung den Kalendertagen zu.

    ``readings`` enthält Zeitpunkt, Zählerstand in m³ und Zähler-ID. Die
    Differenz zählt am Tag der Ablesung. Fehlen dazwischen Tage, verteilt sie sich
    gleichmäßig auf alle Tage seit der vorigen Ablesung. Fällt der Zählerstand
    (Zählerwechsel oder Korrektur), ist der Verbrauch dieser Tage unbekannt.
    """
    litres = defaultdict(Decimal)
    averaged, unknown = set(), set()
    for (start, before, old), (end, after, new) in zip(readings, readings[1:]):
        last = timezone.localdate(end)
        length = max((last - timezone.localdate(start)).days, 1)
        days = [last - timedelta(days=offset) for offset in range(length)]
        if old != new or after < before:
            unknown.update(days)
            continue
        for day in days:
            litres[day] += (after - before) * LITRES / length
        if length > 1:
            averaged.update(days)
    return {day: DayUse(value, day in averaged) for day, value in litres.items() if day not in unknown}


def default_period(last_day):
    return last_day - timedelta(days=DEFAULT_DAYS - 1), last_day
