import gzip
import json
import math
import re
import zlib
from datetime import date, datetime, timezone
from urllib.parse import urlsplit

from django.conf import settings
from core.modules import module_active
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.validators import URLValidator
from django.db import transaction

from .flight_models import Flight


MAX_TRACE_BYTES = 16 * 1024 * 1024
_IATA = re.compile(r"[A-Z]{3}")
_CALLSIGN = re.compile(r"[A-Z0-9]{1,8}")
_ICAO = re.compile(r"[0-9a-f]{6}")
_HTTPS = URLValidator(schemes=["https"])


def trace_bytes(source):
    """readsb archives use gzip even when the filename ends in .json."""
    compressed = source.read(2) == b"\x1f\x8b"
    source.seek(0)
    if compressed:
        try:
            with gzip.GzipFile(fileobj=source) as stream:
                raw = stream.read(MAX_TRACE_BYTES + 1)
        except (OSError, EOFError, zlib.error):
            raise ValueError("Die komprimierte Flugspur ist beschädigt.") from None
    else:
        raw = source.read(MAX_TRACE_BYTES + 1)
    if len(raw) > MAX_TRACE_BYTES:
        raise ValueError("Die entpackte Flugspur überschreitet 16 MiB.")
    return raw


def _text(value, label, maximum, *, optional=False):
    if not isinstance(value, str):
        raise ValueError(f"{label} ist ungültig.")
    value = value.strip()
    if len(value) > maximum or (value and not value.isprintable()) or (not value and not optional):
        raise ValueError(f"{label} ist ungültig.")
    return value


def _number(value, label):
    if type(value) not in (int, float):
        raise ValueError(f"{label} ist ungültig.")
    try:
        numeric = float(value)
    except OverflowError as error:
        raise ValueError(f"{label} ist ungültig.") from error
    if not math.isfinite(numeric):
        raise ValueError(f"{label} ist ungültig.")
    return numeric


def _instant(seconds):
    try:
        return datetime.fromtimestamp(seconds, tz=timezone.utc)
    except (OSError, OverflowError, ValueError) as error:
        raise ValueError("Zeitpunkt eines Positionspunkts ist ungültig.") from error


def _callsign(value):
    value = _text(value, "Rufzeichen", 8).upper()
    if not _CALLSIGN.fullmatch(value):
        raise ValueError("Rufzeichen ist ungültig.")
    return value


def _source_url(value):
    value = _text(value, "Quell-URL", 1000)
    try:
        _HTTPS(value)
        parts = urlsplit(value)
    except (ValidationError, ValueError) as error:
        raise ValueError("Quell-URL muss eine gültige HTTPS-Adresse sein.") from error
    if parts.username is not None or parts.password is not None:
        raise ValueError("Quell-URL darf keine Zugangsdaten enthalten.")
    return value


def _normalized_samples(samples):
    by_timestamp = {}
    for row in samples:
        if not isinstance(row, (tuple, list)) or len(row) != 5:
            raise ValueError("Positionspunkt ist ungültig.")
        stamp = _number(row[0], "Zeitpunkt")
        latitude = _number(row[1], "Breitengrad")
        longitude = _number(row[2], "Längengrad")
        altitude, speed = row[3:]
        if altitude not in ("ground", None):
            altitude = _number(altitude, "Flughöhe")
        if speed is not None:
            speed = _number(speed, "Bodengeschwindigkeit")
        if not (-90 <= latitude <= 90 and -180 <= longitude <= 180) or (speed is not None and speed < 0):
            raise ValueError("Positionspunkt ist ungültig.")
        sample = [stamp, latitude, longitude, altitude, speed]
        if by_timestamp.setdefault(stamp, sample) != sample:
            raise ValueError("Widersprüchliche Positionspunkte zum selben Zeitpunkt.")
    if len(by_timestamp) < 2:
        raise ValueError("Mindestens zwei Positionspunkte mit unterschiedlichen Zeitpunkten sind erforderlich.")
    return [by_timestamp[stamp] for stamp in sorted(by_timestamp)]


def _matching_vacation(owner, day):
    if "vacations" not in settings.APP_MODULES or not module_active(owner, "vacations"):
        return None
    from vacations.models import Vacation

    matches = list(Vacation.objects.filter(
        source__owner=owner, status=Vacation.Status.CONFIRMED, start_date__lte=day, end_date__gte=day,
    ).order_by().values_list("pk", flat=True)[:2])
    return matches[0] if len(matches) == 1 else None


def import_flight(owner, *, day, origin, destination, number, callsign, registration, aircraft_type,
                  icao, provider, source_url, samples):
    """Persist a provider-neutral, already selected trace in the owner's archive."""
    origin = _text(origin, "Abflughafen", 3).upper()
    destination = _text(destination, "Zielflughafen", 3).upper()
    if not (_IATA.fullmatch(origin) and _IATA.fullmatch(destination)):
        raise ValueError("Abflug- und Zielflughafen brauchen dreistellige IATA-Codes.")
    if not isinstance(day, date) or isinstance(day, datetime):
        raise ValueError("Der Anzeigetag ist ungültig.")
    number = _text(number, "Flugnummer", 16).upper()
    if len(number) > 16:
        raise ValueError("Flugnummer ist ungültig.")
    callsign = _callsign(callsign)
    icao = _text(icao, "ICAO-Adresse", 6).lower()
    if not _ICAO.fullmatch(icao):
        raise ValueError("ICAO-Adresse muss aus sechs Hexadezimalzeichen bestehen.")
    if provider not in Flight.Provider.values:
        raise ValueError("Unbekannte Quelle für Flugspuren.")
    source_url = _source_url(source_url)
    registration = _text(registration, "Registrierung", 16, optional=True)
    aircraft_type = _text(aircraft_type, "Flugzeugtyp", 8, optional=True)
    samples = _normalized_samples(samples)
    started_at, ended_at = _instant(samples[0][0]), _instant(samples[-1][0])
    if started_at >= ended_at:
        raise ValueError("Die Positionspunkte müssen unterschiedliche Zeitpunkte haben.")
    with transaction.atomic():
        get_user_model()._default_manager.select_for_update().only("pk").get(pk=owner.pk)
        overlaps = list(Flight.objects.filter(
            owner=owner, icao=icao, started_at__lte=ended_at, ended_at__gte=started_at,
        )[:2])
        if overlaps:
            existing = overlaps[0]
            if len(overlaps) != 1 or (
                existing.day, existing.number, existing.callsign, existing.origin, existing.destination,
            ) != (
                day, number, callsign, origin, destination,
            ):
                raise ValueError("Das Zeitfenster überschneidet sich mit einem gespeicherten Flug mit anderen Angaben.")
            stored_samples = {sample[0]: sample for sample in existing.samples}
            if any(stored_samples.get(sample[0]) != sample for sample in samples):
                raise ValueError("Die überlappende Flugspur enthält neue oder abweichende Positionspunkte.")
            return existing, False
        return Flight.objects.create(
            vacation_id=_matching_vacation(owner, day),
            owner=owner, day=day, origin=origin, destination=destination, number=number, callsign=callsign,
            registration=registration, aircraft_type=aircraft_type, icao=icao, provider=provider,
            source_url=source_url, samples=samples, started_at=started_at, ended_at=ended_at,
        ), True


def _reject_json_constant(value):
    raise ValueError("Nicht endlicher Zahlenwert in der Flugspur.")


def _read_trace(raw):
    if not isinstance(raw, bytes) or not raw or len(raw) > MAX_TRACE_BYTES:
        raise ValueError("Die entpackte Flugspur ist leer oder überschreitet das Größenlimit.")
    try:
        payload = json.loads(raw, parse_constant=_reject_json_constant)
    except (ValueError, RecursionError) as error:
        raise ValueError("Die Datei enthält keine gültige readsb-Flugspur.") from error
    if not isinstance(payload, dict) or not isinstance(payload.get("trace"), list):
        raise ValueError("Eine readsb-Flugspur für ein einzelnes Flugzeug ist erforderlich.")
    return payload


def _selected_trace(payload, start, end, callsign):
    reference = _number(payload.get("timestamp"), "Zeitbasis der Flugspur")
    selected = []
    seen_callsigns = set()
    for row in payload["trace"]:
        if not isinstance(row, list) or not row:
            raise ValueError("Positionspunkt in der Flugspur ist ungültig.")
        offset = _number(row[0], "Zeitversatz des Positionspunkts")
        # readsb stores timestamps as offsets in fractional seconds.
        timestamp = round(reference + offset, 6)
        if not start <= timestamp <= end:
            continue
        if len(row) < 5:
            raise ValueError("Positionspunkt in der Flugspur ist unvollständig.")
        selected.append([timestamp, *row[1:5]])
        metadata = row[8] if len(row) > 8 else None
        if isinstance(metadata, dict) and isinstance(metadata.get("flight"), str) and metadata["flight"].strip():
            seen_callsigns.add(_callsign(metadata["flight"]))
    if seen_callsigns != {callsign}:
        raise ValueError("Das Rufzeichen ist im gewählten Abschnitt nicht eindeutig belegt.")
    return selected


def import_adsblol(owner, raw, *, day, start, end, origin, destination, number, callsign, source_url):
    """Import an inclusive time window from one decompressed readsb aircraft trace."""
    if any(not isinstance(value, datetime) or value.utcoffset() is None for value in (start, end)):
        raise ValueError("Für Beginn und Ende ist jeweils eine Zeitzone erforderlich.")
    start, end = start.timestamp(), end.timestamp()
    if start >= end:
        raise ValueError("Das Ende muss nach dem Beginn liegen.")
    callsign = _callsign(callsign)
    payload = _read_trace(raw)
    samples = _selected_trace(payload, start, end, callsign)
    return import_flight(
        owner, day=day, origin=origin, destination=destination, number=number, callsign=callsign,
        registration=payload.get("r") or "", aircraft_type=payload.get("t") or "", icao=payload.get("icao"),
        provider=Flight.Provider.ADSB_LOL, source_url=source_url, samples=samples,
    )
