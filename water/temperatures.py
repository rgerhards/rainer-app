"""Tagesmitteltemperaturen aus der öffentlichen Wetter-API der eigenen Station."""
import json
from datetime import UTC, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from django.utils import timezone

from .models import DailyTemperature

API_URL = "https://www.rainer-gerhards.de/wetter-grossrinderfeld/api/series"
API_TIMEOUT = 20
MAX_RESPONSE_BYTES = 2 * 1024 * 1024
# Die API erlaubt bis zu 1098 Tage je Abruf.
CHUNK = timedelta(days=1000)


class TemperatureError(Exception):
    """Fehler mit einer Meldung, die ins Protokoll darf."""


def to_mean(value):
    """Prüft und rundet ein Tagesmittel. Löst bei ungültigen Werten ValueError aus."""
    try:
        mean = Decimal(str(value)).quantize(Decimal("0.01"), ROUND_HALF_UP)
    except InvalidOperation:
        raise ValueError from None
    if not mean.is_finite() or not -60 <= mean <= 60:
        raise ValueError
    return mean


def is_plausible(value):
    try:
        to_mean(value)
    except ValueError:
        return False
    return True


def store(means):
    DailyTemperature.objects.bulk_create(
        [DailyTemperature(date=day, mean=mean) for day, mean in sorted(means.items())],
        update_conflicts=True, unique_fields=["date"], update_fields=["mean"], batch_size=1000,
    )


def fetch(start, end):
    query = urlencode({"metric": "temp", "agg": "day", "from": start.isoformat(), "to": end.isoformat()})
    request = Request(f"{API_URL}?{query}", headers={"Accept": "application/json"})
    try:
        with urlopen(request, timeout=API_TIMEOUT) as response:
            return response.read(MAX_RESPONSE_BYTES + 1)
    except HTTPError as error:
        error.close()
        raise TemperatureError(f"Die Wetter-API lieferte HTTP {error.code}.") from None
    except (OSError, HTTPException):
        raise TemperatureError("Die Wetter-API ist nicht erreichbar.") from None


def _local_day(value):
    """Der Beginn des Tages steht in UTC, im Winter also um 23 Uhr des Vortags."""
    if isinstance(value, str):
        at = datetime.fromisoformat(value)
        at = at if at.tzinfo else at.replace(tzinfo=UTC)
    elif type(value) in (int, float):
        # Unix-Zeit in Sekunden oder Millisekunden.
        at = datetime.fromtimestamp(value / 1000 if value > 1e11 else value, UTC)
    else:
        raise ValueError
    return timezone.localdate(at)


def parse(content):
    if len(content) > MAX_RESPONSE_BYTES:
        raise TemperatureError("Die Antwort der Wetter-API ist zu groß.")
    try:
        means = {}
        for point in json.loads(content)["points"]:
            day = _local_day(point["t"])
            # Ein Ausreißer des Sensors darf die übrigen Tage nicht aufhalten.
            if point["v"] is not None and is_plausible(point["v"]):
                means[day] = to_mean(point["v"])
        return means
    except (KeyError, TypeError, ValueError, OverflowError, OSError, RecursionError):
        raise TemperatureError("Die Antwort der Wetter-API hat einen unerwarteten Aufbau.") from None


def sync(start, today):
    """Speichert die abgeschlossenen Tage ab ``start`` und gibt ihre Anzahl zurück."""
    count = 0
    # Für den laufenden Tag kennt die API nur das Mittel der bisherigen Stunden.
    yesterday = today - timedelta(days=1)
    while start <= yesterday:
        end = min(start + CHUNK - timedelta(days=1), yesterday)
        means = {day: mean for day, mean in parse(fetch(start, end)).items() if start <= day <= end}
        store(means)
        count += len(means)
        start = end + timedelta(days=1)
    return count
